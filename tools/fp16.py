#!/usr/bin/env python3
"""IEEE-754 half precision (binary16) for the CALC-8 floating-point unit.

Format: s eeeee ffffffffff (sign, 5-bit exponent with bias 15, 10-bit fraction).
A normal number is (-1)^s x 1.f x 2^(e-15), i.e. m11 x 2^(e-25) with m11 = 1024 + f.

The CALC-8 FPU keeps the IEEE format and rounding, with these simplifications:
  * e = 0 is zero: subnormal inputs read as zero, and a result below 2^-14 becomes +0
    (flush to zero, decided after rounding),
  * e = 31 (inf or NaN) as an input gives NaN 0x7E00 and the exception flag,
  * every zero result is +0,
  * one rounding mode: to nearest, ties to even,
  * overflow gives +-inf with the exception flag; x / 0 (x != 0) gives +-inf with the
    exception flag; 0 / 0 gives NaN with the exception flag.

Two independent models are in this file:
  * the reference (add, mul, div, cmp, itof, to_dec): exact rational arithmetic with
    fractions.Fraction, then one rounding. sim.py and every test take expected values from it.
  * hw_*: the algorithms of the circuit (tools/gen_fpu.py: FADDSUB, FMUL, FDIV, FROUND,
    FCMP, ITOF, FTOI, BCD5) on integers, step by step, with guard/round/sticky bits.
    tests/test_fp16.py checks them against the reference.
"""
from fractions import Fraction

NAN = 0x7E00
INF = 0x7C00
ONE = 0x3C00
TEN = 0x4900


# ---------------------------------------------------------------------------- reference
def fields(h):
    return h >> 15 & 1, h >> 10 & 31, h & 0x3FF


def is_zero(h):
    return (h >> 10 & 31) == 0


def is_special(h):
    return (h >> 10 & 31) == 31


def value(h):
    """Exact value of a finite half (Fraction); e = 0 reads as 0."""
    s, e, f = fields(h)
    if e == 0:
        return Fraction(0)
    v = Fraction(1024 + f) * Fraction(2) ** (e - 25)
    return -v if s else v


def rne_int(x):
    """Nearest integer to x >= 0, ties to even."""
    n = x.numerator // x.denominator
    r = x - n
    half = Fraction(1, 2)
    if r > half or (r == half and n & 1):
        n += 1
    return n


def round16(x):
    """Round an exact value to half precision: returns (bits, exception flag)."""
    if x == 0:
        return 0, 0
    s = 1 if x < 0 else 0
    x = abs(x)
    e = x.numerator.bit_length() - x.denominator.bit_length()
    if Fraction(2) ** e > x:
        e -= 1                                   # now 2^e <= x < 2^(e+1)
    m = rne_int(x / Fraction(2) ** (e - 10))     # 11 significant bits
    if m == 2048:
        m, e = 1024, e + 1
    if e > 15:
        return (s << 15) | INF, 1                # overflow
    if e < -14:
        return 0, 0                              # flush to zero
    return (s << 15) | (e + 15) << 10 | (m - 1024), 0


def add(a, b, sub=0):
    if is_special(a) or is_special(b):
        return NAN, 1
    vb = value(b)
    return round16(value(a) - vb if sub else value(a) + vb)


def mul(a, b):
    if is_special(a) or is_special(b):
        return NAN, 1
    return round16(value(a) * value(b))


def div(a, b):
    if is_special(a) or is_special(b) or (is_zero(a) and is_zero(b)):
        return NAN, 1
    if is_zero(b):
        return ((a ^ b) & 0x8000) | INF, 1
    return round16(value(a) / value(b))


def cmp(a, b):
    """(equal, less, greater); all 0 when an operand is inf/NaN (unordered)."""
    if is_special(a) or is_special(b):
        return 0, 0, 0
    va, vb = value(a), value(b)
    return int(va == vb), int(va < vb), int(va > vb)


def itof(n):
    """Unsigned 8-bit integer -> half (always exact)."""
    return round16(Fraction(n & 0xFF))[0]


def to_dec(h, k=0):
    """The integer the display shows for h with k digits after the point:
    round(|h| x 10^k) (nearest, ties to even) modulo 2^16, for k = 0..4.
    0 when h is zero, inf or NaN, when k > 4, or when e + k > 31 (far too big)."""
    e = h >> 10 & 31
    if e in (0, 31) or k > 4 or e + k > 31:
        return 0
    return rne_int(abs(value(h)) * 10 ** k) & 0xFFFF


def digits(n):
    """Decimal digits of 0..65535, least significant first (5 digits)."""
    return [n // 10 ** j % 10 for j in range(5)]


def from_float(x):
    """Nearest half to a Python float (for constants and tests)."""
    return round16(Fraction(x))[0]


def to_float(h):
    if is_special(h):
        return float("nan") if h & 0x3FF else (float("-inf") if h >> 15 else float("inf"))
    return float(value(h))


# ---------------------------------------------------------------------------- the FPU
FOP_NAMES = ["FADD", "FSUB", "FMUL", "FDIV", "FCMP", "ITOF", "FMOV"]


def fop(op, fa, fb):
    """One FOP instruction: returns (FA, FB, Z, C, G) after it.
    0 FADD 1 FSUB 2 FMUL 3 FDIV: FA <- FA op FB, Z = (FA = 0), C = exception
    4 FCMP: flags only, Z = equal, C = less, G = greater
    5 ITOF: FB <- float(FB.lo)        6 FMOV: FB <- FA        7: nothing (flags 0)"""
    if op <= 3:
        r, exc = (add(fa, fb) if op == 0 else add(fa, fb, 1) if op == 1 else
                  mul(fa, fb) if op == 2 else div(fa, fb))
        return r, fb, int(r == 0), exc, 0
    if op == 4:
        eq, lt, gt = cmp(fa, fb)
        return fa, fb, eq, lt, gt
    if op == 5:
        return fa, itof(fb & 0xFF), 0, 0, 0
    if op == 6:
        return fa, fa, 0, 0, 0
    return fa, fb, 0, 0, 0


def frd(x, fa, fb=0):
    """FRD Rd, x: 0 FA low byte, 1 FA high byte, 2..6 decimal digit 0..4 of
    round(|FA| x 10^k), k = FB bits 2..0 (the display scale, see to_dec)."""
    if x == 0:
        return fa & 0xFF
    if x == 1:
        return fa >> 8
    if 2 <= x <= 6:
        return digits(to_dec(fa, fb & 7))[x - 2]
    return 0


# ---------------------------------------------------------------------------- the circuit
def signed8(v):
    v &= 0xFF
    return v - 256 if v & 0x80 else v


def rshift_sticky(v, amt, width, stages=5):
    """Barrel shift right by amt; every bit shifted out is ORed into bit 0 (sticky).
    Stage k shifts by 2^k: new bit 0 = OR(bits 0..2^k), bit i = bit i+2^k."""
    mask = (1 << width) - 1
    v &= mask
    for k in range(stages):
        if amt >> k & 1:
            s = 1 << k
            v = ((v >> s) & ~1 & mask) | int(v & ((2 << s) - 1) != 0)
    return v


def hw_round(s, eb, m, g, r, st, zr=0, nan=0, inf=0):
    """FROUND: round to nearest even and pack. eb = biased exponent before rounding (8-bit
    signed), m = 11-bit significand with its leading 1, g/r/st = guard, round, sticky."""
    rnd = g & (r | st | (m & 1))
    m2 = m + rnd                        # 12 bits: carry out when m was 2047
    mc = m2 >> 11
    e2 = signed8(eb + mc)
    uf = e2 <= 0
    ovf = e2 >= 31
    if nan:
        return NAN, 1
    if inf:
        return (s << 15) | INF, 1
    if zr or uf:
        return 0, 0
    if ovf:
        return (s << 15) | INF, 1
    return (s << 15) | (e2 & 31) << 10 | (m2 & 0x3FF), 0


def lead_pos(v):
    """Priority encoder with input 0 tied to 1 and inputs 1..15 = bits 0..14 of v:
    returns (index of the highest set bit) + 1, or 0 when v = 0."""
    return v.bit_length()


def hw_addsub(a, b, sub=0, trace=None):
    bs = (b >> 15 & 1) ^ sub
    b2 = (b & 0x7FFF) | bs << 15
    swap = int((a & 0x7FFF) < (b & 0x7FFF))          # compare |A| and |B| as (e, f)
    x, y = (b2, a) if swap else (a, b2)
    xs, xe, xf = fields(x)
    ys, ye, yf = fields(y)
    mx = (1024 | xf) if xe else 0                    # a zero operand (e = 0) has m = 0
    my = (1024 | yf) if ye else 0
    d = (xe - ye) & 31
    xal = mx << 3                                    # 11 bits + guard, round, sticky
    yal = rshift_sticky(my << 3, d, 14)
    eff = xs ^ ys
    total = ((xal - yal) if eff else (xal + yal)) & 0x7FFF
    zr = int(total == 0)
    pe = lead_pos(total)
    left = (~pe) & 15
    sh = (total << left) & 0x7FFF
    m, g, r, st = sh >> 4, sh >> 3 & 1, sh >> 2 & 1, int(sh & 3 != 0)
    eb = signed8(signed8(xe - 14) + pe)
    nan = int(is_special(a) or is_special(b))
    if trace is not None:
        trace.update(swap=swap, x=x, y=y, mx=mx, my=my, d=d, xal=xal, yal=yal, eff=eff,
                     total=total, pe=pe, left=left, sh=sh, m=m, g=g, r=r, st=st, eb=eb)
    return hw_round(xs, eb, m, g, r, st, zr, nan)


def hw_mul(a, b, trace=None):
    sa, ae, af = fields(a)
    sb, be, bf = fields(b)
    ma = 1024 | af        # a zero operand's significand does not matter: ZR gives +0
    mb = 1024 | bf
    p = ma * mb                                      # 22 bits (Booth multiplier)
    p21 = p >> 21 & 1
    if p21:
        m, g, r, st = p >> 11, p >> 10 & 1, p >> 9 & 1, int(p & 0x1FF != 0)
    else:
        m, g, r, st = p >> 10 & 0x7FF, p >> 9 & 1, p >> 8 & 1, int(p & 0xFF != 0)
    eb = signed8(ae + be + (-14 if p21 else -15))
    zr = int(ae == 0 or be == 0)
    nan = int(is_special(a) or is_special(b))
    if trace is not None:
        trace.update(ma=ma, mb=mb, p=p, p21=p21, m=m, g=g, r=r, st=st, eb=eb)
    return hw_round(sa ^ sb, eb, m, g, r, st, zr, nan)


def hw_div(a, b, trace=None):
    sa, ae, af = fields(a)
    sb, be, bf = fields(b)
    ma = 1024 | af        # A = 0 gives +0 (ZR), B = 0 gives inf or NaN: not used then
    mb = 1024 | bf
    rem, q, rows = ma, 0, []
    for i in range(14):                              # 14 restoring rows
        rr = rem if i == 0 else (rem << 1) & 0xFFF
        bit = int(rr >= mb)
        rem = (rr - mb if bit else rr) & 0x7FF
        q = q << 1 | bit
        rows.append((rr, bit, rem))
    q13 = q >> 13 & 1
    rnz = int(rem != 0)
    if q13:
        m, g, r, st = q >> 3, q >> 2 & 1, q >> 1 & 1, (q & 1) | rnz
    else:
        m, g, r, st = q >> 2 & 0x7FF, q >> 1 & 1, q & 1, rnz
    eb = signed8(signed8(ae - be) + (15 if q13 else 14))
    nan = int(is_special(a) or is_special(b) or (ae == 0 and be == 0))
    if trace is not None:
        trace.update(ma=ma, mb=mb, rows=rows, q=q, rem=rem, m=m, g=g, r=r, st=st, eb=eb)
    return hw_round(sa ^ sb, eb, m, g, r, st, zr=int(ae == 0), nan=nan, inf=int(be == 0))


def hw_cmp(a, b):
    sa, sb = a >> 15, b >> 15
    unord = is_special(a) or is_special(b)
    bothz = is_zero(a) and is_zero(b)
    ma, mb = a & 0x7FFF, b & 0x7FFF
    mgt, meq, mlt = ma > mb, ma == mb, ma < mb
    eq = not unord and (bothz or (sa == sb and meq))
    gt = not unord and not bothz and ((not sa and not sb and mgt) or (sa and sb and mlt)
                                      or (not sa and sb))
    lt = not unord and not bothz and ((not sa and not sb and mlt) or (sa and sb and mgt)
                                      or (sa and not sb))
    return int(eq), int(lt), int(gt)


def hw_itof(n):
    n &= 0xFF
    nz = n == 0
    inputs = (n & 0xFE) | int(n & 1 or nz)           # input 0 also set when n = 0
    pos = inputs.bit_length() - 1
    ns = (n << (7 - pos)) & 0xFF
    e = pos + 15
    return 0 if nz else e << 10 | (ns & 0x7F) << 3


def hw_ftoi(h, k=0):
    """FTOI: round(|h| x 10^k). |h| x 10^k = m11 x 5^k x 2^(e+k-25): the significand times
    5^k (shift-and-add x5 stages) is exact; placed 8 bits up (29 bits) and shifted right
    by 31 - (e + k) with a sticky bit, bits 17..2 are the integer, bit 1 the guard."""
    k &= 7
    e = h >> 10 & 31
    m = 1024 | (h & 0x3FF)
    p = [m, 5 * m, 25 * m, 125 * m, 625 * m, 0, 0, 0][k]   # at most 21 bits
    t = e + k                                        # 6 bits
    xs = rshift_sticky(p << 8, ~t & 31, 29)
    whole = xs >> 2 & 0xFFFF
    g, st = xs >> 1 & 1, xs & 1
    n = (whole + (g & (st | (whole & 1)))) & 0xFFFF
    return 0 if e == 0 or e == 31 or t > 31 else n


def hw_bcd(n):
    """Double dabble (shift and add 3), the BCD5 circuit: 16-bit binary -> 5 BCD digits."""
    bcd = 0
    for i in range(15, -1, -1):
        for j in range(5):
            if (bcd >> 4 * j & 15) >= 5:
                bcd += 3 << 4 * j
        bcd = (bcd << 1 | (n >> i & 1)) & 0xFFFFF
    return [bcd >> 4 * j & 15 for j in range(5)]


if __name__ == "__main__":
    import sys
    for tok in sys.argv[1:]:
        h = int(tok, 16) if tok.startswith("0x") else from_float(float(tok))
        print(f"{tok}: 0x{h:04x} = {to_float(h)!r}  fields s={h >> 15} e={h >> 10 & 31} "
              f"f=0x{h & 0x3FF:03x}")
