"""gen_fpu: the floating-point unit of calc8.circ (IEEE-754 half precision), for gen_circ.py.

One function per subcircuit, as in gen_circ.py. The algorithms are the hw_* functions of
tools/fp16.py, which tests/test_fp16.py checks against exact arithmetic:

  ADDN, ADDSUB   n-bit carry-look-ahead adders from CLA4 groups (ADD24, AS16, AS12)
  CMP16          16-bit magnitude comparator, four cascaded CMP4
  PPROW11, BOOTH11  11 x 11 radix-4 Booth multiplier (the BOOTH8 design, wider)
  DIVROW         one row of the restoring array divider (trial subtraction + restore mux)
  FROUND         round to nearest even, pack, overflow / underflow / NaN / inf
  FADDSUB        swap, align (sticky barrel shifter), add/subtract, normalise (leading-1
                 priority encoder + barrel shifter), FROUND
  FMUL, FDIV     significand product / quotient, exponent add / subtract, FROUND
  FCMP           sign-magnitude comparison
  ITOF           8-bit unsigned integer -> half
  FTOI           half -> round(|x| x 10^k), k = 0..4, as a 16-bit integer (exact x 5^k,
                 sticky barrel shifter): the number the display shows
  ADD3, BCD5     binary -> BCD, double dabble ("shift and add 3"), 16 bits -> 5 digits
  FPU            FA / FB registers, operation decoder, result and flag multiplexers
  LZBLANK        the result display's leading-zero (ripple) blanking and decimal point
"""
import qm
from circlib import Circuit, GenError

ADD3_TABLE = [v + 3 if v >= 5 else v for v in range(10)]


# ============================================================================ helpers
def incrementer(c, bits, cin, prefix, col, need=None, cout=False):
    """Ripple incrementer of half adders: sum = bits + cin. need = the sum bits to build
    (default all); cout = also build the carry out of the top bit (net prefix + 'CO').
    Returns the sum nets (prefix + 'S' + i), None where a bit is not built."""
    n = len(bits)
    need = set(range(n)) if need is None else set(need)
    carry = cin
    outs = []
    for i, a in enumerate(bits):
        if i in need:
            c.gate("XOR", [a, carry], f"{prefix}S{i}", col=col)
            outs.append(f"{prefix}S{i}")
        else:
            outs.append(None)
        last = i == n - 1
        if (cout if last else cout or any(j in need for j in range(i + 1, n))):
            nc = f"{prefix}CO" if last else f"{prefix}C{i + 1}"
            c.gate("AND", [a, carry], nc, col=col)
            carry = nc
    return outs


def rshift_sticky(c, src, dst, amt, width, tag, col):
    """dst = src shifted right by amt (1-bit nets, LSB first), one multiplexer stage per
    amount bit. Bit 0 is a sticky bit: every bit shifted out is ORed into it."""
    cur = src
    for k, a in enumerate(amt):
        s = 1 << k
        nxt = dst if k == len(amt) - 1 else f"{tag}S{k}"
        b = c.bits(cur, f"{tag}B{k}_", width, col=col)
        c.gate("OR", b[:min(s + 1, width)], f"{tag}T{k}", col=col + 1)
        c.merge(f"{tag}H{k}", [f"{tag}T{k}"] + [b[i + s] if i + s < width else 0
                                                for i in range(1, width)], col=col + 1)
        c.add("Multiplexer", {"in0": cur, "in1": f"{tag}H{k}", "sel": a, "out": nxt},
              col=col + 2, select=1, width=width)
        cur = nxt
        col += 3
    return col


def lshift(c, src, dst, amt, width, tag, col):
    """dst = src shifted left by amt (1-bit nets, LSB first), zeros shifted in."""
    cur = src
    for k, a in enumerate(amt):
        s = 1 << k
        nxt = dst if k == len(amt) - 1 else f"{tag}S{k}"
        if s < width:
            c.split(cur, [(f"{tag}K{k}", width - s), (None, s)], col=col)
            c.split(f"{tag}H{k}", [(0, s), (f"{tag}K{k}", width - s)], col=col + 1)
            shifted = f"{tag}H{k}"
        else:
            shifted = 0
        c.add("Multiplexer", {"in0": cur, "in1": shifted, "sel": a, "out": nxt},
              col=col + 2, select=1, width=width)
        cur = nxt
        col += 3
    return col


def unpack(c, op, col=0, frac=True, sign=True, zero=True, special=True):
    """Split a half-precision bus into <op>F, <op>E, <op>S; build <op>Z (e = 0: zero) and
    <op>SP (e = 31: inf/NaN) when asked for."""
    c.split(op, [(f"{op}F" if frac else None, 10), (f"{op}E", 5),
                 (f"{op}S" if sign else None, 1)], col=col)
    if zero or special:
        e = c.bits(f"{op}E", f"{op}E", 5, col=col + 1)
        if zero:
            c.gate("NOR", e, f"{op}Z", col=col + 2)
        if special:
            c.gate("AND", e, f"{op}SP", col=col + 2)


# ============================================================================ adders etc.
def ADDN(cla4, n, name):
    """n-bit adder (carry in 0) from CLA4 groups; group carries C(g+1) = GG + PG.C(g)."""
    c = Circuit(name)
    c.inp("A", n)
    c.inp("B", n)
    c.out("S", n)
    g = n // 4
    c.split("A", [(f"A{i}", 4) for i in range(g)])
    c.split("B", [(f"B{i}", 4) for i in range(g)])
    carry = 0
    for i in range(g):
        conns = {"A": f"A{i}", "B": f"B{i}", "CIN": carry, "S": f"S{i}"}
        if i < g - 1:
            conns["GG"] = f"GG{i}"
            if carry != 0:
                conns["PG"] = f"PG{i}"
        c.sub(cla4, conns, col=1 + 2 * i)
        if i < g - 1:
            if carry == 0:
                carry = f"GG{i}"
            else:
                c.sop(f"C{i + 1}", [[f"GG{i}"], [f"PG{i}", carry]], col=2 + 2 * i)
                carry = f"C{i + 1}"
    c.split("S", [(f"S{i}", 4) for i in range(g)], col=2 * g + 2)
    return c


def ADDSUB(cla4, n, name):
    """n-bit adder/subtractor from CLA4 groups: SUB = 1 gives A - B (B inverted, carry in 1);
    COUT = carry out (for SUB = 1: no borrow, A >= B)."""
    c = Circuit(name)
    c.inp("A", n)
    c.inp("B", n)
    c.inp("SUB")
    c.out("S", n)
    c.out("COUT")
    g = n // 4
    c.split("A", [(f"A{i}", 4) for i in range(g)])
    c.bits("B", "B", n)
    for i in range(n):
        c.gate("XOR", [f"B{i}", "SUB"], f"BX{i}", col=1)
    for i in range(g):
        c.merge(f"BX{i}G", [f"BX{4 * i + k}" for k in range(4)], col=2)
    carry = "SUB"
    for i in range(g):
        c.sub(cla4, {"A": f"A{i}", "B": f"BX{i}G", "CIN": carry, "S": f"S{i}",
                     "PG": f"PG{i}", "GG": f"GG{i}"}, col=3 + 2 * i)
        nc = "COUT" if i == g - 1 else f"C{i + 1}"
        c.sop(nc, [[f"GG{i}"], [f"PG{i}", carry]], col=4 + 2 * i)
        carry = nc
    c.split("S", [(f"S{i}", 4) for i in range(g)], col=2 * g + 4)
    return c


def CMP16(cmp4):
    """16-bit magnitude comparator: four CMP4 in cascade, least significant first."""
    c = Circuit("CMP16")
    c.inp("A", 16)
    c.inp("B", 16)
    c.out("GT")
    c.out("EQ")
    c.out("LT")
    c.split("A", [(f"AG{i}", 4) for i in range(4)])
    c.split("B", [(f"BG{i}", 4) for i in range(4)])
    casc = (0, 1, 0)
    for i in range(4):
        outs = ("GT", "EQ", "LT") if i == 3 else (f"GT{i}", f"EQ{i}", f"LT{i}")
        c.sub(cmp4, {"A": f"AG{i}", "B": f"BG{i}", "GTI": casc[0], "EQI": casc[1],
                     "LTI": casc[2], "GT": outs[0], "EQ": outs[1], "LT": outs[2]}, col=1 + i)
        casc = outs
    return c


def BOOTH11(brec, pprow, add24):
    """11 x 11 unsigned multiplier for the significands: radix-4 Booth recoding (6 partial
    products, the BOOTH8 scheme), five 24-bit CLA adders. P = X x Y (22 bits)."""
    c = Circuit("BOOTH11")
    c.inp("X", 11)
    c.inp("Y", 11)
    c.out("P", 22)
    c.bits("Y", "Y", 11)
    trip = [("Y1", "Y0", 0), ("Y3", "Y2", "Y1"), ("Y5", "Y4", "Y3"), ("Y7", "Y6", "Y5"),
            ("Y9", "Y8", "Y7"), (0, "Y10", "Y9")]    # unsigned: y11 = y12 = 0, y(-1) = 0
    for i, (hi, mid, lo) in enumerate(trip):
        c.sub(brec, {"YH": hi, "YM": mid, "YL": lo, "ONE": f"ONE{i}", "TWO": f"TWO{i}",
                     "NEG": f"NEG{i}"}, col=1)
        c.sub(pprow, {"X": "X", "ONE": f"ONE{i}", "TWO": f"TWO{i}", "NEG": f"NEG{i}",
                      "V": f"V{i}"}, col=2)
        c.bits(f"V{i}", f"V{i}_", 13, col=3)
    # row i occupies bits 2i..2i+12, sign-extended to bit 23; the +1 of row i-1's
    # negation sits at bit 2i-2 (a hole in row i)
    for i in range(6):
        bits = []
        for p in range(24):
            if p < 2 * i:
                bits.append(f"NEG{i - 1}" if p == 2 * i - 2 else 0)
            elif p <= 2 * i + 12:
                bits.append(f"V{i}_{p - 2 * i}")
            else:
                bits.append(f"V{i}_12")
        c.merge(f"OP{i}", bits, col=4)
    prev = "OP0"
    for i in range(1, 6):
        out = "S5" if i == 5 else f"S{i}"
        c.sub(add24, {"A": prev, "B": f"OP{i}", "S": out}, col=4 + i)
        prev = out
    c.split("S5", [("P", 22), (None, 2)], col=11)
    return c


def DIVROW(as12):
    """One restoring-division row: Q = (R >= D); RO = Q ? R - D : R (11 bits)."""
    c = Circuit("DIVROW")
    c.inp("R", 12)
    c.inp("D", 11)
    c.out("Q", net="QB")
    c.out("RO", 11)
    c.split("D12", [("D", 11), (0, 1)], col=0)
    c.sub(as12, {"A": "R", "B": "D12", "SUB": 1, "S": "DF", "COUT": "QB"}, col=1)
    c.split("DF", [("DFL", 11), (None, 1)], col=2)
    c.split("R", [("RL", 11), (None, 1)], col=2)
    c.add("Multiplexer", {"in0": "RL", "in1": "DFL", "sel": "QB", "out": "RO"}, col=3,
          select=1, width=11)
    return c


# ============================================================================ rounding
def FROUND():
    """Round to nearest even and pack. E = biased exponent before rounding (8-bit two's
    complement), M = 11-bit significand with its leading 1, G/R/ST = guard, round, sticky.
    ZR: the exact result is 0. NAN / INF: give NaN / +-inf (exception). E <= 0 after
    rounding gives +0 (flush to zero); E >= 31 gives +-inf (overflow, exception)."""
    c = Circuit("FROUND")
    for name, w in (("S", 1), ("E", 8), ("M", 11), ("G", 1), ("R", 1), ("ST", 1),
                    ("ZR", 1), ("NAN", 1), ("INF", 1)):
        c.inp(name, w)
    c.out("Y", 16)
    c.out("EXC")
    m = c.bits("M", "M", 11, col=0)
    c.gate("OR", ["R", "ST", "M0"], "RS", col=1)
    c.gate("AND", ["G", "RS"], "RND", col=2)            # round up: G and (R or ST or lsb)
    ms = incrementer(c, m, "RND", "MI", col=3, need=range(10), cout=True)
    e = c.bits("E", "E", 8, col=4)
    es = incrementer(c, e, "MICO", "EI", col=5)          # significand overflow: E + 1
    c.gate("NOR", es, "EZ", col=6)
    c.gate("OR", ["EIS7", "EZ"], "UF", col=7)            # E <= 0
    c.gate("AND", es[:5], "E31", col=6)
    c.gate("OR", ["EIS6", "EIS5", "E31"], "EBIG", col=7)
    npos = c.inv("EIS7", col=7)
    c.gate("AND", [npos, "EBIG"], "OVF", col=8)          # E >= 31
    c.merge("NORM", ms[:10] + es[:5] + ["S"], col=8)
    c.merge("INFV", [0] * 10 + [1] * 5 + ["S"], col=8)
    c.add("Multiplexer", {"in0": "NORM", "in1": "INFV", "sel": "OVF", "out": "Y1"}, col=9,
          select=1, width=16)
    c.gate("OR", ["ZR", "UF"], "ZU", col=9)
    c.add("Multiplexer", {"in0": "Y1", "in1": 0, "sel": "ZU", "out": "Y2"}, col=10,
          select=1, width=16)
    c.add("Multiplexer", {"in0": "Y2", "in1": "INFV", "sel": "INF", "out": "Y3"}, col=11,
          select=1, width=16)
    c.add("Multiplexer", {"in0": "Y3", "in1": 0x7E00, "sel": "NAN", "out": "Y"}, col=12,
          select=1, width=16)
    nzu = c.inv("ZU", col=10)
    c.gate("AND", ["OVF", nzu], "OVX", col=11)
    c.gate("OR", ["NAN", "INF", "OVX"], "EXC", col=12)
    return c


# ============================================================================ operations
def FADDSUB(b):
    """Y = A + B (SUB = 0) or A - B (SUB = 1)."""
    c = Circuit("FADDSUB")
    c.inp("A", 16)
    c.inp("B", 16)
    c.inp("SUB")
    c.out("Y", 16)
    c.out("EXC")
    unpack(c, "A", col=0, sign=False, zero=False)
    unpack(c, "B", col=0, zero=False)
    c.gate("XOR", ["BS", "SUB"], "BSX", col=3)
    c.split("B2", [("BF", 10), ("BE", 5), ("BSX", 1)], col=4)     # B with the sign flipped
    c.gate("OR", ["ASP", "BSP"], "NAN", col=3)
    # swap so that |X| >= |Y|: compare (e, f) as 15-bit numbers
    c.split("AM", [("AF", 10), ("AE", 5), (0, 1)], col=4)
    c.split("BM", [("BF", 10), ("BE", 5), (0, 1)], col=4)
    c.sub(b["CMP16"], {"A": "AM", "B": "BM", "LT": "SWP"}, col=5)
    c.add("Multiplexer", {"in0": "A", "in1": "B2", "sel": "SWP", "out": "XO"}, col=6,
          select=1, width=16)
    c.add("Multiplexer", {"in0": "B2", "in1": "A", "sel": "SWP", "out": "YO"}, col=6,
          select=1, width=16)
    unpack(c, "XO", col=7, special=False)
    unpack(c, "YO", col=7, special=False)
    # significands 1.f (0 for a zero operand)
    c.split("MXR", [("XOF", 10), (1, 1)], col=10)
    c.split("MYR", [("YOF", 10), (1, 1)], col=10)
    c.add("Multiplexer", {"in0": "MXR", "in1": 0, "sel": "XOZ", "out": "MX"}, col=11,
          select=1, width=11)
    c.add("Multiplexer", {"in0": "MYR", "in1": 0, "sel": "YOZ", "out": "MY"}, col=11,
          select=1, width=11)
    # exponent difference d = XE - YE (never negative)
    c.split("XE8", [("XOE", 5), (0, 3)], col=10)
    c.split("YE8", [("YOE", 5), (0, 3)], col=10)
    c.sub(b["CLA8"], {"A": "XE8", "B": "YE8", "SUB": 1, "S": "DD"}, col=11)
    c.split("DD", [(f"D{i}", 1) for i in range(5)] + [(None, 3)], col=12)
    # align Y: 11 bits + guard, round, sticky, shifted right by d
    c.split("YA0", [(0, 3), ("MY", 11)], col=12)
    col = rshift_sticky(c, "YA0", "YAL", [f"D{i}" for i in range(5)], 14, "AL", 13)
    c.split("XAL", [(0, 3), ("MX", 11)], col=col)
    # add, or subtract when the signs differ (|X| >= |Y|: never negative)
    c.gate("XOR", ["XOS", "YOS"], "EFF", col=col)
    c.split("XA16", [("XAL", 14), (0, 2)], col=col + 1)
    c.split("YA16", [("YAL", 14), (0, 2)], col=col + 1)
    c.sub(b["AS16"], {"A": "XA16", "B": "YA16", "SUB": "EFF", "S": "SUM"}, col=col + 2)
    c.split("SUM", [("TOT", 15), (None, 1)], col=col + 3)
    t = c.bits("TOT", "T", 15, col=col + 4)
    c.gate("NOR", t, "ZR", col=col + 5)
    # normalise: the priority encoder finds the leading 1 (input 0 is tied to 1, so PE =
    # position + 1, or 0 when the sum is 0); a left shift by 15 - PE brings it to bit 14
    pe = {"in0": 1, "ein": 1, "out": "PE"}
    pe.update({f"in{i + 1}": t[i] for i in range(15)})
    c.add("Priority Encoder", pe, col=col + 5, select=4)
    c.gate("NOT", "PE", "LS", col=col + 6, width=4)
    ls = c.bits("LS", "L", 4, col=col + 6)
    col = lshift(c, "TOT", "SH", ls, 15, "NL", col + 7)
    c.split("SH", [("SH0", 1), ("SH1", 1), ("RB", 1), ("GB", 1), ("M", 11)], col=col)
    c.gate("OR", ["SH0", "SH1"], "ST", col=col + 1)
    # exponent: XE - 14 + PE
    c.sub(b["CLA8"], {"A": "XE8", "B": 14, "SUB": 1, "S": "EM"}, col=col)
    c.split("PE8", [("PE", 4), (0, 4)], col=col)
    c.sub(b["CLA8"], {"A": "EM", "B": "PE8", "SUB": 0, "S": "EB"}, col=col + 1)
    c.sub(b["FROUND"], {"S": "XOS", "E": "EB", "M": "M", "G": "GB", "R": "RB", "ST": "ST",
                        "ZR": "ZR", "NAN": "NAN", "INF": 0, "Y": "Y", "EXC": "EXC"},
          col=col + 2)
    return c


def FMUL(b):
    """Y = A x B."""
    c = Circuit("FMUL")
    c.inp("A", 16)
    c.inp("B", 16)
    c.out("Y", 16)
    c.out("EXC")
    unpack(c, "A", col=0)
    unpack(c, "B", col=0)
    c.gate("OR", ["ASP", "BSP"], "NAN", col=3)
    c.gate("OR", ["AZ", "BZ"], "ZR", col=3)
    c.gate("XOR", ["AS", "BS"], "S", col=3)
    c.split("MA", [("AF", 10), (1, 1)], col=3)
    c.split("MB", [("BF", 10), (1, 1)], col=3)
    c.sub(b["BOOTH11"], {"X": "MA", "Y": "MB", "P": "P"}, col=4)
    # P is in [2^20, 2^22): take 11 bits from bit 21 or bit 20
    c.split("P", [("PLO", 21), ("P21", 1)], col=5)
    c.split("P", [("P0", 1), ("PHI", 21)], col=5)
    c.add("Multiplexer", {"in0": "PLO", "in1": "PHI", "sel": "P21", "out": "V"}, col=6,
          select=1, width=21)
    c.split("V", [("VL", 8), ("RB", 1), ("GB", 1), ("M", 11)], col=7)
    vl = c.bits("VL", "V", 8, col=8)
    c.gate("AND", ["P0", "P21"], "P0S", col=8)
    c.gate("OR", vl + ["P0S"], "ST", col=9)
    # exponent: AE + BE - 15 (+1 when P21)
    c.split("AE8", [("AE", 5), (0, 3)], col=3)
    c.split("BE8", [("BE", 5), (0, 3)], col=3)
    c.sub(b["CLA8"], {"A": "AE8", "B": "BE8", "SUB": 0, "S": "ES"}, col=4)
    c.add("Multiplexer", {"in0": 0xF1, "in1": 0xF2, "sel": "P21", "out": "EK"}, col=7,
          select=1, width=8)
    c.sub(b["CLA8"], {"A": "ES", "B": "EK", "SUB": 0, "S": "EB"}, col=8)
    c.sub(b["FROUND"], {"S": "S", "E": "EB", "M": "M", "G": "GB", "R": "RB", "ST": "ST",
                        "ZR": "ZR", "NAN": "NAN", "INF": 0, "Y": "Y", "EXC": "EXC"}, col=10)
    return c


def FDIV(b):
    """Y = A / B: 14-row restoring array divider for the significands."""
    c = Circuit("FDIV")
    c.inp("A", 16)
    c.inp("B", 16)
    c.out("Y", 16)
    c.out("EXC")
    unpack(c, "A", col=0)
    unpack(c, "B", col=0)
    c.gate("AND", ["AZ", "BZ"], "ZZ", col=3)
    c.gate("OR", ["ASP", "BSP", "ZZ"], "NAN", col=4)      # inf/NaN operand, or 0/0
    c.gate("XOR", ["AS", "BS"], "S", col=3)
    c.split("MA", [("AF", 10), (1, 1)], col=3)
    c.split("MB", [("BF", 10), (1, 1)], col=3)
    # Q = floor(MA x 2^13 / MB): row 0 compares MA itself, each later row shifts the
    # remainder left (the dividend bits that follow are 0)
    c.split("R0", [("MA", 11), (0, 1)], col=4)
    for i in range(14):
        if i:
            c.split(f"R{i}", [(0, 1), (f"RO{i - 1}", 11)], col=4 + i)
        c.sub(b["DIVROW"], {"R": f"R{i}", "D": "MB", "Q": f"Q{13 - i}", "RO": f"RO{i}"},
              col=5 + i)
    rr = c.bits("RO13", "RR", 11, col=20)
    c.gate("OR", rr, "RNZ", col=21)                        # remainder != 0: sticky
    c.merge("QH", [f"Q{k}" for k in range(3, 14)], col=20)
    c.merge("QL", [f"Q{k}" for k in range(2, 13)], col=20)
    c.add("Multiplexer", {"in0": "QL", "in1": "QH", "sel": "Q13", "out": "M"}, col=21,
          select=1, width=11)
    c.add("Multiplexer", {"in0": "Q1", "in1": "Q2", "sel": "Q13", "out": "GB"}, col=21,
          select=1, width=1)
    c.add("Multiplexer", {"in0": "Q0", "in1": "Q1", "sel": "Q13", "out": "RB"}, col=21,
          select=1, width=1)
    c.gate("OR", ["Q0", "RNZ"], "ST1", col=21)
    c.add("Multiplexer", {"in0": "RNZ", "in1": "ST1", "sel": "Q13", "out": "ST"}, col=22,
          select=1, width=1)
    # exponent: AE - BE + 14 (+1 when Q13)
    c.split("AE8", [("AE", 5), (0, 3)], col=3)
    c.split("BE8", [("BE", 5), (0, 3)], col=3)
    c.sub(b["CLA8"], {"A": "AE8", "B": "BE8", "SUB": 1, "S": "ED"}, col=4)
    c.add("Multiplexer", {"in0": 14, "in1": 15, "sel": "Q13", "out": "EK"}, col=21,
          select=1, width=8)
    c.sub(b["CLA8"], {"A": "ED", "B": "EK", "SUB": 0, "S": "EB"}, col=22)
    c.sub(b["FROUND"], {"S": "S", "E": "EB", "M": "M", "G": "GB", "R": "RB", "ST": "ST",
                        "ZR": "AZ", "NAN": "NAN", "INF": "BZ", "Y": "Y", "EXC": "EXC"},
          col=23)
    return c


def FCMP(b):
    """A vs B: GT, EQ, LT (all 0 when an operand is inf/NaN). +0 = -0."""
    c = Circuit("FCMP")
    c.inp("A", 16)
    c.inp("B", 16)
    c.out("GT")
    c.out("EQ")
    c.out("LT")
    unpack(c, "A", col=0, frac=False)
    unpack(c, "B", col=0, frac=False)
    c.gate("OR", ["ASP", "BSP"], "UN", col=3)
    c.gate("AND", ["AZ", "BZ"], "BZZ", col=3)
    c.split("A", [("AMG", 15), (None, 1)], col=0)
    c.split("B", [("BMG", 15), (None, 1)], col=0)
    c.split("AM", [("AMG", 15), (0, 1)], col=1)
    c.split("BM", [("BMG", 15), (0, 1)], col=1)
    c.sub(b["CMP16"], {"A": "AM", "B": "BM", "GT": "MGT", "EQ": "MEQ", "LT": "MLT"}, col=2)
    c.gate("XNOR", ["AS", "BS"], "SAME", col=3)
    c.gate("AND", ["SAME", "MEQ"], "EQM", col=4)
    c.gate("OR", ["BZZ", "EQM"], "EQR", col=5)
    nun = c.inv("UN", col=4)
    c.gate("AND", [nun, "EQR"], "EQ", col=6)
    c.sop("GTR", [["!AS", "!BS", "MGT"], ["AS", "BS", "MLT"], ["!AS", "BS"]], col=4)
    c.sop("LTR", [["!AS", "!BS", "MLT"], ["AS", "BS", "MGT"], ["AS", "!BS"]], col=4)
    c.gate("NOR", ["UN", "BZZ"], "OK", col=5)
    c.gate("AND", ["OK", "GTR"], "GT", col=7)
    c.gate("AND", ["OK", "LTR"], "LT", col=7)
    return c


def ITOF(b):
    """Y = the 8-bit unsigned integer N as a half (exact)."""
    c = Circuit("ITOF")
    c.inp("N", 8)
    c.out("Y", 16)
    n = c.bits("N", "N", 8, col=0)
    c.gate("NOR", n, "NZ", col=1)
    c.gate("OR", ["N0", "NZ"], "I0", col=1)              # defined output when N = 0
    pe = {"in0": "I0", "ein": 1, "out": "POS"}
    pe.update({f"in{i}": f"N{i}" for i in range(1, 8)})
    c.add("Priority Encoder", pe, col=2, select=3)
    c.gate("NOT", "POS", "LS", col=3, width=3)           # shift left by 7 - POS
    ls = c.bits("LS", "L", 3, col=3)
    col = lshift(c, "N", "NS", ls, 8, "SH", 4)
    c.split("NS", [("NSF", 7), (None, 1)], col=col)
    c.split("POS4", [("POS", 3), (0, 1)], col=3)
    c.sub(b["CLA4"], {"A": "POS4", "B": 15, "CIN": 0, "S": "ES", "GG": "EG"}, col=4)
    c.split("Y0", [(0, 3), ("NSF", 7), ("ES", 4), ("EG", 1), (0, 1)], col=col + 1)
    c.add("Multiplexer", {"in0": "Y0", "in1": 0, "sel": "NZ", "out": "Y"}, col=col + 2,
          select=1, width=16)
    return c


def FTOI(b):
    """N = round(|A| x 10^K) (nearest, ties to even) modulo 2^16, K = 0..4: the number the
    display shows, K digits after the point. |A| x 10^K = m11 x 5^K x 2^(e+K-25): the
    significand times 5^K is exact (x5 = x4 + x1, four shift-and-add stages); placed 8 bits up
    in a 29-bit word and shifted right by 31 - (e + K) with a sticky bit, bits 17..2 are the
    integer and bit 1 the guard. N = 0 for zero, inf/NaN, K > 4 or e + K > 31."""
    c = Circuit("FTOI")
    c.inp("A", 16)
    c.inp("K", 3)
    c.out("N", 16)
    c.split("A", [("AF", 10), ("AE", 5), (None, 1)], col=0)
    ae = c.bits("AE", "AE", 5, col=1)
    c.gate("AND", ae, "SP", col=2)
    c.gate("NOR", ae, "ZE", col=2)
    # P(j) = m11 x 5^j, P(j+1) = 4 P(j) + P(j)  (P4 < 2^21)
    c.split("P0", [("AF", 10), (1, 1), (0, 13)], col=1)
    for j in range(4):
        c.split(f"P{j}", [(f"PL{j}", 22), (None, 2)], col=2 + 2 * j)
        c.split(f"Q{j}", [(0, 2), (f"PL{j}", 22)], col=2 + 2 * j)
        c.sub(b["ADD24"], {"A": f"Q{j}", "B": f"P{j}", "S": f"P{j + 1}"}, col=3 + 2 * j)
    c.add("Multiplexer", {**{f"in{j}": f"P{j}" for j in range(5)}, "in5": 0, "in6": 0,
                          "in7": 0, "sel": "K", "out": "PK"}, col=10, select=3, width=24)
    # shift amount 31 - (e + K); e + K >= 32 gives 0
    c.split("AE8", [("AE", 5), (0, 3)], col=1)
    c.split("K8", [("K", 3), (0, 5)], col=1)
    c.sub(b["CLA8"], {"A": "AE8", "B": "K8", "SUB": 0, "S": "T"}, col=2)
    c.split("T", [("TL", 5), ("T5", 1), (None, 2)], col=3)
    c.gate("NOT", "TL", "RS", col=4, width=5)
    rs = c.bits("RS", "RS", 5, col=5)
    c.split("PK", [("PKL", 21), (None, 3)], col=11)
    c.split("X", [(0, 8), ("PKL", 21)], col=11)
    col = rshift_sticky(c, "X", "XS", rs, 29, "SR", 12)
    c.split("XS", [("STB", 1), ("GB", 1), ("W", 16), (None, 11)], col=col)
    w = c.bits("W", "W", 16, col=col + 1)
    c.gate("OR", ["STB", "W0"], "SW", col=col + 1)
    c.gate("AND", ["GB", "SW"], "INC", col=col + 2)
    ni = incrementer(c, w, "INC", "NI", col=col + 3)
    c.merge("NI", ni, col=col + 4)
    c.gate("OR", ["SP", "ZE", "T5"], "NZ", col=col + 4)
    c.add("Multiplexer", {"in0": "NI", "in1": 0, "sel": "NZ", "out": "N"}, col=col + 5,
          select=1, width=16)
    return c


def ADD3():
    """Double-dabble cell: Q = D + 3 if D >= 5, else D (D = 0..9; 10..15 don't care).
    The SOP equations come from the Quine-McCluskey minimiser (tools/qm.py)."""
    c = Circuit("ADD3")
    c.inp("D", 4)
    c.out("Q", 4)
    c.split("D", [("Z", 1), ("Y", 1), ("X", 1), ("W", 1)], col=0)
    names = ["W", "X", "Y", "Z"]
    for k in range(4):
        ones = [v for v in range(10) if ADD3_TABLE[v] >> k & 1]
        cover = qm.minimum_cover(4, ones, range(10, 16))
        terms = [[("!" if neg else "") + v for v, neg in qm.term_literals(t, names)]
                 for t in cover]
        c.sop(f"Q{k}", terms, col=1)
    c.merge("Q", [f"Q{k}" for k in range(4)], col=5)
    return c


_BCD_CELLS = None


def bcd_cells():
    """Where the double-dabble array needs an ADD3 cell: for each of the 16 steps, the
    digits that can be >= 5 for some input (found by running the algorithm on every prefix
    of the input). The block test checks the array on all 65536 inputs."""
    global _BCD_CELLS
    if _BCD_CELLS is None:
        states = {0}
        need = []
        for _ in range(16):
            cells, nxt = set(), set()
            for s in states:
                t = s
                for j in range(5):
                    if (t >> 4 * j & 15) >= 5:
                        cells.add(j)
                        t += 3 << 4 * j
                nxt.add((t << 1) & 0xFFFFF)
                nxt.add((t << 1 | 1) & 0xFFFFF)
            need.append(sorted(cells))
            states = nxt
        _BCD_CELLS = need
    return _BCD_CELLS


def BCD5(add3):
    """16-bit binary N -> five BCD digits D0 (ones) .. D4 (ten-thousands): shift and add 3.
    Before each of the 16 shifts every digit that may be >= 5 passes an ADD3 cell."""
    c = Circuit("BCD5")
    c.inp("N", 16)
    for j in range(5):
        c.out(f"D{j}", 4)
    c.bits("N", "N", 16, col=0)
    reg = [0] * 20                    # the BCD shift register, LSB first (0 = constant)
    for i, cells in enumerate(bcd_cells()):
        for j in cells:
            c.merge(f"I{i}_{j}", reg[4 * j:4 * j + 4], col=1 + 2 * i)
            c.sub(add3, {"D": f"I{i}_{j}", "Q": f"O{i}_{j}"}, col=2 + 2 * i)
            reg[4 * j:4 * j + 4] = c.bits(f"O{i}_{j}", f"O{i}_{j}_", 4, col=2 + 2 * i)
        if isinstance(reg[19], str):
            raise GenError("BCD5: a live bit would be shifted out")
        reg = [f"N{15 - i}"] + reg[:19]
    for j in range(5):
        c.merge(f"D{j}", reg[4 * j:4 * j + 4], col=40)
    return c


# ============================================================================ the unit
def FPU(b):
    """FA, FB registers (written a byte at a time by FLD, or by FOP), the operation units
    and the result / flag / read multiplexers. SEL = IR[2:0]: the FLD byte, the FOP
    operation or the FRD select. FRD 2..6 read the decimal digits of round(|FA| x 10^k),
    k = FB bits 2..0."""
    c = Circuit("FPU")
    c.inp("D", 8)
    c.inp("SEL", 3)
    c.inp("FLDW")
    c.inp("FOPW")
    c.inp("CLK")
    c.out("FA", 16)
    c.out("FB", 16)
    c.out("FRB", 8)
    c.out("ZF")
    c.out("CF")
    c.out("GF")
    c.split("SEL", [("SEL2", 2), (None, 1)], col=0)
    c.split("SEL", [("SL0", 1), (None, 2)], col=0)
    dop = {"sel": "SEL", "en": "FOPW"}
    dop.update({f"o{i}": f"OP{i}" for i in range(7)})
    c.add("Decoder", dop, col=1, select=3, label="FOPDEC")
    c.add("Decoder", {"sel": "SEL2", "en": "FLDW", "o0": "W0", "o1": "W1", "o2": "W2",
                      "o3": "W3"}, col=1, select=2, label="FLDDEC")
    c.gate("OR", ["OP0", "OP1", "OP2", "OP3"], "ARITH", col=2)   # FA <- FA op FB
    c.gate("OR", ["OP5", "OP6"], "FBOP", col=2)                  # ITOF, FMOV write FB
    for reg, d_op, en_parts in (("FAL", "RESL", ["W0", "ARITH"]), ("FAH", "RESH", ["W1", "ARITH"]),
                                ("FBL", "FBNL", ["W2", "FBOP"]), ("FBH", "FBNH", ["W3", "FBOP"])):
        c.gate("OR", en_parts, f"E{reg}", col=3)
        c.add("Multiplexer", {"in0": "D", "in1": d_op, "sel": "FOPW", "out": f"D{reg}"},
              col=3, select=1, width=8)
        c.add("Register", {"D": f"D{reg}", "CLK": "CLK", "EN": f"E{reg}", "CLR": 0, "Q": reg},
              col=4, width=8, label={"FAL": "FA_LO", "FAH": "FA_HI", "FBL": "FB_LO",
                                     "FBH": "FB_HI"}[reg])
    c.split("FA", [("FAL", 8), ("FAH", 8)], col=5)
    c.split("FB", [("FBL", 8), ("FBH", 8)], col=5)
    c.sub(b["FADDSUB"], {"A": "FA", "B": "FB", "SUB": "OP1", "Y": "RADD", "EXC": "XADD"},
          col=6)
    c.sub(b["FMUL"], {"A": "FA", "B": "FB", "Y": "RMUL", "EXC": "XMUL"}, col=6)
    c.sub(b["FDIV"], {"A": "FA", "B": "FB", "Y": "RDIV", "EXC": "XDIV"}, col=6)
    c.sub(b["FCMP"], {"A": "FA", "B": "FB", "GT": "CGT", "EQ": "CEQ", "LT": "CLT"}, col=6)
    c.sub(b["ITOF"], {"N": "FBL", "Y": "RITOF"}, col=6)
    c.split("FBL", [("FBK", 3), (None, 5)], col=5)                # display scale k
    c.sub(b["FTOI"], {"A": "FA", "K": "FBK", "N": "NI"}, col=6)
    c.sub(b["BCD5"], {"N": "NI", **{f"D{j}": f"DG{j}" for j in range(5)}}, col=7)
    c.add("Multiplexer", {"in0": "RADD", "in1": "RADD", "in2": "RMUL", "in3": "RDIV",
                          "sel": "SEL2", "out": "RES"}, col=8, select=2, width=16)
    c.split("RES", [("RESL", 8), ("RESH", 8)], col=9)
    c.add("Multiplexer", {"in0": "FA", "in1": "RITOF", "sel": "SL0", "out": "FBN"}, col=8,
          select=1, width=16)
    c.split("FBN", [("FBNL", 8), ("FBNH", 8)], col=9)
    rb = c.bits("RES", "RZB", 16, col=9)
    c.gate("NOR", rb, "RZ", col=10)
    c.add("Multiplexer", {"in0": "XADD", "in1": "XADD", "in2": "XMUL", "in3": "XDIV",
                          "sel": "SEL2", "out": "EXC"}, col=8, select=2, width=1)
    c.add("Multiplexer", {"in0": "RZ", "in1": "RZ", "in2": "RZ", "in3": "RZ", "in4": "CEQ",
                          "in5": 0, "in6": 0, "in7": 0, "sel": "SEL", "out": "ZF"}, col=11,
          select=3, width=1)
    c.add("Multiplexer", {"in0": "EXC", "in1": "EXC", "in2": "EXC", "in3": "EXC",
                          "in4": "CLT", "in5": 0, "in6": 0, "in7": 0, "sel": "SEL",
                          "out": "CF"}, col=11, select=3, width=1)
    c.gate("AND", ["OP4", "CGT"], "GF", col=11)
    for j in range(5):
        c.split(f"DG{j}X", [(f"DG{j}", 4), (0, 4)], col=8)
    c.add("Multiplexer", {"in0": "FAL", "in1": "FAH", **{f"in{j + 2}": f"DG{j}X"
                                                         for j in range(5)},
                          "in7": 0, "sel": "SEL", "out": "FRB"}, col=11, select=3, width=8,
          label="FRDMUX")
    return c


def LZBLANK():
    """Result display: decimal point and leading-zero (ripple) blanking, like the RBI/RBO
    chain of 7447 decoders. V4..V0 = port values of the five digits (V4 most significant);
    DPC = port 9 (bit 3 on, bits 2..0 the digit with the point). A zero digit is blanked
    (bit 7 set in Q) while every digit to its left is blanked, except the digit with the
    decimal point and digit 0."""
    c = Circuit("LZBLANK")
    for j in range(4, -1, -1):
        c.inp(f"V{j}", 8)
    c.inp("DPC", 8)
    for j in range(4, -1, -1):
        c.out(f"Q{j}", 8, net="V0" if j == 0 else None)
    for j in range(4, -1, -1):
        c.out(f"DP{j}")
    c.split("DPC", [("DPK", 3), ("DPE", 1), (None, 4)], col=0)
    c.add("Decoder", {"sel": "DPK", "en": "DPE", **{f"o{j}": f"DP{j}" for j in range(5)}},
          col=1, select=3, label="DPDEC")
    rbi = None
    for j in range(4, 0, -1):
        c.split(f"V{j}", [(f"V{j}N", 4), (None, 4)], col=0)
        c.split(f"V{j}", [(f"V{j}L", 7), (f"V{j}B", 1)], col=0)
        nb = c.bits(f"V{j}N", f"V{j}N_", 4, col=1)
        c.gate("NOR", nb, f"Z{j}", col=2)
        ndp = c.inv(f"DP{j}", col=2)
        c.gate("AND", [f"Z{j}", ndp] + ([rbi] if rbi else []), f"BL{j}", col=3)
        c.gate("OR", [f"V{j}B", f"BL{j}"], f"Q{j}B", col=4)
        c.split(f"Q{j}", [(f"V{j}L", 7), (f"Q{j}B", 1)], col=5)
        rbi = f"BL{j}"
    return c
