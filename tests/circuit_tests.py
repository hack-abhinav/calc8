#!/usr/bin/env python3
"""Headless tests of calc8.circ in Logisim-evolution.

  python3 tests/circuit_tests.py blocks     block test vectors (exhaustive where cheap)
  python3 tests/circuit_tests.py sp         sequential test of the SP up/down counter
  python3 tests/circuit_tests.py official   cross-check: Logisim's own -w test-vector runner
  python3 tests/circuit_tests.py all        everything above

Every expected value comes from an independent Python reference (sim.py, qm.py,
control_ref.py), never from the circuit.
"""
import os
import random
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
import control_ref  # noqa: E402
import fp16  # noqa: E402
import gen_fpu  # noqa: E402
import qm  # noqa: E402
import sim  # noqa: E402

JAR = os.environ.get("LOGISIM_JAR",
                     "/Applications/Logisim-evolution.app/Contents/app/logisim-evolution-5.1.0-all.jar")
APP = os.environ.get("LOGISIM_APP",
                     "/Applications/Logisim-evolution.app/Contents/MacOS/Logisim-evolution")
CIRC = os.path.join(ROOT, "calc8.circ")
VEC = os.path.join(ROOT, "build", "vectors")


def harness(args, timeout=3600):
    cp = JAR + os.pathsep + os.path.join(ROOT, "build")
    r = subprocess.run(["java", "-Djava.awt.headless=true", "-cp", cp, "LogiHarness"] + args, capture_output=True, text=True,
                       timeout=timeout)
    return r.returncode, r.stdout + r.stderr


def write_vectors(name, header, rows):
    os.makedirs(VEC, exist_ok=True)
    path = os.path.join(VEC, f"{name}.txt")
    with open(path, "w") as f:
        f.write(" ".join(header) + "\n")
        for row in rows:
            f.write(" ".join(row) + "\n")
    return path


def h(v):
    return f"0x{v:x}"


def b1(v):
    return "1" if v else "0"


# ------------------------------------------------------------------------- vector sets
def vec_cla4():
    rows = []
    for a in range(16):
        for b in range(16):
            for c in range(2):
                s = a + b + c
                p = a ^ b
                g = a & b
                pg = int(p == 15)
                # group generate: carry out of the group when carry-in is 0
                gg = int(a + b > 15)
                rows.append([h(a), h(b), b1(c), h(s & 15), b1(pg), b1(gg)])
    return "CLA4", ["A", "B", "CIN", "S", "PG", "GG"], rows


def vec_cla8():
    rows = []
    for a in range(256):
        for b in range(256):
            rows.append([h(a), h(b), "0", h((a + b) & 255), b1((a + b) > 255)])
            # SUB=1: A + ~B + 1, carry out = 1 when no borrow
            rows.append([h(a), h(b), "1", h((a - b) & 255), b1(a >= b)])
    return "CLA8", ["A", "B", "SUB", "S", "COUT"], rows


def vec_add16():
    rnd = random.Random(16)
    pairs = [(0, 0), (0xFFFF, 1), (0xFFFF, 0xFFFF), (0x8000, 0x8000), (0x0FFF, 1), (0x00FF, 1),
             (0x0F0F, 0xF0F1)] + [(rnd.randrange(65536), rnd.randrange(65536)) for _ in range(4000)]
    rows = [[h(a), h(b), h((a + b) & 0xFFFF)] for a, b in pairs]
    return "ADD16", ["A", "B", "S"], rows


def vec_cmp4():
    rows = []
    for a in range(16):
        for b in range(16):
            for gti, eqi, lti in ((0, 1, 0), (1, 0, 0), (0, 0, 1), (0, 0, 0)):
                eq = a == b
                rows.append([h(a), h(b), b1(gti), b1(eqi), b1(lti), b1(a > b or (eq and gti)),
                             b1(eq and eqi), b1(a < b or (eq and lti))])
    return "CMP4", ["A", "B", "GTI", "EQI", "LTI", "GT", "EQ", "LT"], rows


def vec_cmp8():
    rows = [[h(a), h(b), b1(a > b), b1(a == b), b1(a < b)] for a in range(256) for b in range(256)]
    return "CMP8", ["A", "B", "GT", "EQ", "LT"], rows


def vec_seg7():
    rows = []
    for pv in range(256):
        d, bl = pv & 15, pv >> 7
        if bl:
            segs = ["0"] * 7
        elif d < 10:
            segs = [b1(s in qm.DIGIT_SEGS[d]) for s in "abcdefg"]
        else:
            segs = ["x"] * 7      # don't care codes
        rows.append([h(pv)] + segs)
    return "SEG7DEC", ["PV"] + list("abcdefg"), rows


def vec_brec():
    rows = []
    for yh in range(2):
        for ym in range(2):
            for yl in range(2):
                digit = -2 * yh + ym + yl
                rows.append([b1(yh), b1(ym), b1(yl), b1(abs(digit) == 1), b1(abs(digit) == 2),
                             b1(yh)])
    return "BREC", ["YH", "YM", "YL", "ONE", "TWO", "NEG"], rows


def pprow_rows(n):
    rows = []
    mask = (1 << (n + 2)) - 1
    for x in range(1 << n):
        for one, two, neg in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)):
            mag = x if one else (2 * x if two else 0)
            v = (mag ^ (mask if neg else 0)) & mask
            rows.append([h(x), b1(one), b1(two), b1(neg), h(v)])
    return rows


def vec_pprow():
    return "PPROW", ["X", "ONE", "TWO", "NEG", "V"], pprow_rows(8)


def vec_pprow11():
    return "PPROW11", ["X", "ONE", "TWO", "NEG", "V"], pprow_rows(11)


def vec_booth8():
    rows = [[h(x), h(y), h(x * y), b1(x * y > 255)] for x in range(256) for y in range(256)]
    return "BOOTH8", ["X", "Y", "P", "OVF"], rows


def alu_ref(op, f, a, b):
    """Returns (Y, ZF, CF, GF) as the ALU block produces them (Y = 0 for non-ALU opcodes)."""
    z = c = g = 0
    y = 0
    if op == 4:
        y, c = (a + b) & 255, int(a + b > 255)
    elif op == 5:
        y, c = (a - b) & 255, int(a < b)
    elif op == 6:
        y = a & b
    elif op == 7:
        y = a | b
    elif op == 8:
        y = a ^ b
    elif op == 9:
        y, c = [(~a & 255, 0), ((a << 1) & 255, a >> 7), (a >> 1, a & 1), (a, 0)][f]
    elif op == 10:
        y, c = (a * b) & 255, int(a * b > 255)
    if op == 11:
        return 0, int(a == b), int(a < b), int(a > b)
    z = int(y == 0)
    return y, z, c, g


def vec_alu():
    rnd = random.Random(8)
    edge = [0, 1, 2, 7, 8, 15, 16, 100, 127, 128, 200, 254, 255]
    pairs = [(a, b) for a in edge for b in edge] + [(rnd.randrange(256), rnd.randrange(256))
                                                     for _ in range(600)]
    rows = []
    for op in range(16):
        for f in range(4):
            if op != 9 and f:
                continue
            for a, b in pairs:
                y, z, c, g = alu_ref(op, f, a, b)
                rows.append([h(a), h(b), h(op), h(f), h(y), b1(z), b1(c), b1(g)])
    return "ALU", ["A", "B", "OP", "F", "Y", "ZF", "CF", "GF"], rows


def vec_control():
    rows = []
    header = ["IR", "FZ", "FC", "FG"] + control_ref.SIGNALS
    for ir in range(65536):
        flagsets = [(0, 0, 0)]
        if ir >> 12 == 0xD:
            flagsets = [(z, c, g) for z in (0, 1) for c in (0, 1) for g in (0, 1)]
        for fz, fc, fg in flagsets:
            s = control_ref.control(ir, fz, fc, fg)
            rows.append([h(ir), b1(fz), b1(fc), b1(fg)] + [h(s[k]) for k in control_ref.SIGNALS])
    return "CONTROL", header, rows


def vec_mcontrol():
    """The microprogrammed unit must give exactly the hardwired reference's control lines:
    every instruction word, all 8 flag values for branches, and for every other word a flag
    value that changes with the word (flags must not leak into non-branch control lines)."""
    rows = []
    header = ["IR", "FZ", "FC", "FG"] + control_ref.SIGNALS
    for ir in range(65536):
        if ir >> 12 == 0xD:
            flagsets = [(z, c, g) for z in (0, 1) for c in (0, 1) for g in (0, 1)]
        else:
            f = (ir * 5 + (ir >> 8)) & 7
            flagsets = [(f & 1, f >> 1 & 1, f >> 2 & 1)]
        for fz, fc, fg in flagsets:
            s = control_ref.control(ir, fz, fc, fg)
            rows.append([h(ir), b1(fz), b1(fc), b1(fg)] + [h(s[k]) for k in control_ref.SIGNALS])
    return "MCONTROL", header, rows


def vec_keypad():
    n = 17                     # keys 0..15 and 16 = '.'
    rows = []
    for k in range(n):
        bits = ["0"] * n
        bits[k] = "1"
        rows.append(bits + [h(k), "1"])
    rows.append(["0"] * n + ["x", "0"])
    # two keys at once: the higher code wins (priority encoder)
    for a, b in ((3, 9), (0, 16), (15, 16)):
        bits = ["0"] * n
        bits[a] = bits[b] = "1"
        rows.append(bits + [h(b), "1"])
    return "KEYPAD", [f"K{i}" for i in range(n)] + ["KEY", "KSTB"], rows


# ------------------------------------------------------------------------- FPU blocks
HALF_EDGE = [0x0000, 0x8000, 0x0001, 0x03FF, 0x8200, 0x0400, 0x8400, 0x0401, 0x07FF, 0x0800,
             0x3BFF, 0x3C00, 0xBC00, 0x3C01, 0x3555, 0x3800, 0x4000, 0x4200, 0x4900, 0xC900,
             0x5640, 0x63D0, 0x70E2, 0x7800, 0x7BFE, 0x7BFF, 0xFBFF, 0x7C00, 0xFC00, 0x7E00,
             0x7C01, 0xFFFF, 0x2E66, 0x3266, 0x34CC, 0x1400, 0x0C00, 0x6800, 0x6BFF, 0x5BFF]


def half_pairs(n, seed):
    """Edge pairs, random pairs, and pairs close in value (cancellation, near ties)."""
    rnd = random.Random(seed)
    pairs = [(a, b) for a in HALF_EDGE for b in HALF_EDGE]
    pairs += [(rnd.randrange(65536), rnd.randrange(65536)) for _ in range(n)]
    for _ in range(n // 2):
        a = rnd.randrange(65536)
        pairs.append((a, a ^ rnd.randrange(1 << rnd.randrange(1, 12)) ^ rnd.randrange(2) << 15))
    for _ in range(n // 4):                # results near 1 (exponents 10..20)
        pairs.append((rnd.randrange(10, 21) << 10 | rnd.randrange(1024) | rnd.randrange(2) << 15,
                      rnd.randrange(10, 21) << 10 | rnd.randrange(1024) | rnd.randrange(2) << 15))
    return pairs


def vec_add24():
    rnd = random.Random(24)
    m = (1 << 24) - 1
    pairs = [(0, 0), (m, 1), (m, m), (0x800000, 0x800000), (0x0FFFFF, 1), (0x00FFFF, 0x000001)]
    pairs += [(rnd.randrange(1 << 24), rnd.randrange(1 << 24)) for _ in range(6000)]
    return "ADD24", ["A", "B", "S"], [[h(a), h(b), h((a + b) & m)] for a, b in pairs]


def addsub_rows(n, seed):
    rnd = random.Random(seed)
    m = (1 << n) - 1
    vals = [0, 1, m, m - 1, 1 << (n - 1), (1 << (n - 1)) - 1]
    pairs = [(a, b) for a in vals for b in vals] + [(rnd.randrange(m + 1), rnd.randrange(m + 1))
                                                    for _ in range(5000)]
    rows = []
    for a, b in pairs:
        rows.append([h(a), h(b), "0", h((a + b) & m), b1(a + b > m)])
        rows.append([h(a), h(b), "1", h((a - b) & m), b1(a >= b)])
    return rows


def vec_as16():
    return "AS16", ["A", "B", "SUB", "S", "COUT"], addsub_rows(16, 16)


def vec_as12():
    return "AS12", ["A", "B", "SUB", "S", "COUT"], addsub_rows(12, 12)


def vec_cmp16():
    rnd = random.Random(17)
    pairs = [(a, b) for a in (0, 1, 0x7FFF, 0x8000, 0xFFFF, 0x00FF, 0x0F00)
             for b in (0, 1, 0x7FFF, 0x8000, 0xFFFF, 0x00FF, 0x0F00)]
    for _ in range(6000):
        a = rnd.randrange(65536)
        pairs.append((a, rnd.choice([a, a ^ (1 << rnd.randrange(16)), rnd.randrange(65536)])))
    rows = [[h(a), h(b), b1(a > b), b1(a == b), b1(a < b)] for a, b in pairs]
    return "CMP16", ["A", "B", "GT", "EQ", "LT"], rows


def vec_booth11():
    rnd = random.Random(11)
    edge = [0, 1, 2, 3, 1023, 1024, 1025, 1365, 1366, 2046, 2047]
    pairs = [(x, y) for x in edge for y in edge]
    pairs += [(rnd.randrange(2048), rnd.randrange(2048)) for _ in range(12000)]
    pairs += [(x, 2047) for x in range(2048)]
    return "BOOTH11", ["X", "Y", "P"], [[h(x), h(y), h(x * y)] for x, y in pairs]


def vec_divrow():
    rnd = random.Random(14)
    rows = []
    for _ in range(10000):
        d = rnd.randrange(1024, 2048)                 # divisor: a significand (leading 1)
        r = rnd.randrange(2 * d)                      # partial remainder < 2 D
        rows.append((r, d))
    rows += [(0, 1024), (1024, 1024), (1023, 1024), (2047, 2047), (4094, 2047), (2046, 1024)]
    out = []
    for r, d in rows:
        q = int(r >= d)
        out.append([h(r), h(d), b1(q), h((r - d if q else r) & 0x7FF)])
    return "DIVROW", ["R", "D", "Q", "RO"], out


def vec_fround():
    rnd = random.Random(15)
    rows = []
    cases = []
    for _ in range(12000):
        e = rnd.choice([rnd.randrange(256), rnd.randrange(-20, 50) & 0xFF,
                        rnd.choice([0, 1, 30, 31, 32, 0xFF, 0x80, 0x7F])])
        m = rnd.choice([rnd.randrange(1024, 2048), 2047, 1024, rnd.randrange(2048)])
        flags = rnd.randrange(8) if rnd.random() < 0.1 else 0
        cases.append((rnd.randrange(2), e, m, rnd.randrange(2), rnd.randrange(2),
                      rnd.randrange(2), flags & 1, flags >> 1 & 1, flags >> 2 & 1))
    for s_, e, m, g, r, st, zr, nan, inf in cases:
        y, exc = fp16.hw_round(s_, fp16.signed8(e), m, g, r, st, zr, nan, inf)
        rows.append([b1(s_), h(e), h(m), b1(g), b1(r), b1(st), b1(zr), b1(nan), b1(inf),
                     h(y), b1(exc)])
    return "FROUND", ["S", "E", "M", "G", "R", "ST", "ZR", "NAN", "INF", "Y", "EXC"], rows


def vec_faddsub():
    rows = []
    for a, b in half_pairs(12000, 21):
        for sub in (0, 1):
            y, exc = fp16.add(a, b, sub)
            rows.append([h(a), h(b), b1(sub), h(y), b1(exc)])
    return "FADDSUB", ["A", "B", "SUB", "Y", "EXC"], rows


def vec_fmul():
    rows = [[h(a), h(b)] + [h(v) for v in fp16.mul(a, b)] for a, b in half_pairs(16000, 22)]
    return "FMUL", ["A", "B", "Y", "EXC"], rows


def vec_fdiv():
    # the 14-row array divider is the slowest block to simulate (about 20 ms per vector);
    # a one-off run with half_pairs(16000, 23) (29600 vectors) also passed
    rows = [[h(a), h(b)] + [h(v) for v in fp16.div(a, b)] for a, b in half_pairs(5000, 23)]
    return "FDIV", ["A", "B", "Y", "EXC"], rows


def vec_fcmp():
    rows = []
    for a, b in half_pairs(12000, 25) + [(a, a) for a in range(0, 65536, 97)]:
        eq, lt, gt = fp16.cmp(a, b)
        rows.append([h(a), h(b), b1(gt), b1(eq), b1(lt)])
    return "FCMP", ["A", "B", "GT", "EQ", "LT"], rows


def vec_itof():
    return "ITOF", ["N", "Y"], [[h(n), h(fp16.itof(n))] for n in range(256)]


def vec_ftoi():
    """Every half with k = 0..4 (the display scales), a sample with k = 5..7."""
    rnd = random.Random(26)
    rows = [[h(a), h(k), h(fp16.to_dec(a, k))] for k in range(5) for a in range(65536)]
    rows += [[h(a), h(k), h(fp16.to_dec(a, k))] for k in (5, 6, 7)
             for a in (rnd.randrange(65536) for _ in range(2000))]
    return "FTOI", ["A", "K", "N"], rows


def vec_add3():
    rows = [[h(d), h(gen_fpu.ADD3_TABLE[d])] for d in range(10)]
    rows += [[h(d), "x"] for d in range(10, 16)]          # never reached: don't care
    return "ADD3", ["D", "Q"], rows


def vec_bcd5():
    rows = [[h(n)] + [h(d) for d in fp16.digits(n)] for n in range(65536)]
    return "BCD5", ["N", "D0", "D1", "D2", "D3", "D4"], rows


def vec_lzblank():
    """Leading-zero blanking: expected digits from sim.result_digits (the display model)."""
    rnd = random.Random(27)
    rows = []
    pool = [0x00, 0x01, 0x05, 0x09, 0x80, 0x87, 0x10, 0x20, 0x40]
    for _ in range(6000):
        vals = [rnd.choice(pool + [rnd.randrange(256)]) for _ in range(5)]     # V4..V0
        dpc = rnd.choice([0, rnd.randrange(16), 8 | rnd.randrange(8), rnd.randrange(256)])
        ports = [0] * 10
        for p, v in zip(sim.RESULT_PORTS, vals):
            ports[p] = v
        ports[sim.DP_PORT] = dpc
        shown = sim.result_digits(ports)
        q = [v | (0x80 if ch == " " else 0) for v, (ch, dp) in zip(vals, shown)]
        rows.append([h(v) for v in vals] + [h(dpc)] + [h(v) for v in q] +
                    [b1(dp) for _, dp in shown])
    hdr = ([f"V{j}" for j in range(4, -1, -1)] + ["DPC"] + [f"Q{j}" for j in range(4, -1, -1)] +
           [f"DP{j}" for j in range(4, -1, -1)])
    return "LZBLANK", hdr, rows


def vec_fpu():
    """The FPU with its registers, clocked by the vector rows (CLK 0 then 1 for each
    instruction): FLD writes, FOP operations, FRD reads, checked against fp16.fop / frd."""
    rnd = random.Random(28)
    fa = fb = 0
    rows = []
    hdr = ["D", "SEL", "FLDW", "FOPW", "CLK", "FA", "FB", "FRB", "ZF", "CF", "GF"]
    for step in range(4000):
        r = rnd.random()
        d, sel, fldw, fopw = 0, rnd.randrange(8), 0, 0
        if r < 0.45:
            fldw, sel = 1, rnd.randrange(4)
            d = rnd.choice([rnd.randrange(256), rnd.choice(HALF_EDGE) >> 8 * (sel & 1) & 0xFF])
        elif r < 0.85:
            fopw = 1
        d = d if fldw else rnd.randrange(256)          # D is ignored unless FLDW
        flags = ["x", "x", "x"]
        nfa, nfb = fa, fb
        if fopw:
            nfa, nfb, z, c, g = fp16.fop(sel, fa, fb)
            flags = [b1(z), b1(c), b1(g)]
        elif fldw:
            v = [fa & 0xFF, fa >> 8, fb & 0xFF, fb >> 8]
            v[sel] = d
            nfa, nfb = v[0] | v[1] << 8, v[2] | v[3] << 8
        rows.append([h(d), h(sel), b1(fldw), b1(fopw), "0", h(fa), h(fb),
                     h(fp16.frd(sel, fa, fb))] + flags)
        fa, fb = nfa, nfb
        rows.append([h(d), h(sel), b1(fldw), b1(fopw), "1", h(fa), h(fb),
                     h(fp16.frd(sel, fa, fb)), "x", "x", "x"])
    return "FPU", hdr, rows


BLOCKS = [("CLA4", vec_cla4), ("CLA8", vec_cla8), ("ADD16", vec_add16), ("CMP4", vec_cmp4),
          ("CMP8", vec_cmp8), ("SEG7DEC", vec_seg7), ("BREC", vec_brec), ("PPROW", vec_pprow),
          ("BOOTH8", vec_booth8), ("ALU", vec_alu), ("CONTROL", vec_control),
          ("MCONTROL", vec_mcontrol), ("KEYPAD", vec_keypad),
          ("ADD24", vec_add24), ("AS16", vec_as16), ("AS12", vec_as12), ("CMP16", vec_cmp16),
          ("PPROW11", vec_pprow11), ("BOOTH11", vec_booth11), ("DIVROW", vec_divrow),
          ("FROUND", vec_fround), ("FADDSUB", vec_faddsub), ("FMUL", vec_fmul),
          ("FDIV", vec_fdiv), ("FCMP", vec_fcmp), ("ITOF", vec_itof), ("FTOI", vec_ftoi),
          ("ADD3", vec_add3), ("BCD5", vec_bcd5), ("LZBLANK", vec_lzblank), ("FPU", vec_fpu)]
WORKERS = max(1, min(6, (os.cpu_count() or 2) // 2))


def run_blocks(only=None):
    """Writes each block's vectors, then runs the harness on them; up to WORKERS Logisim
    processes run at the same time. Results are printed in BLOCKS order."""
    import concurrent.futures as cf

    def run(name, path):
        t = time.time()
        rc, out = harness(["vec", CIRC, name, path])
        return rc, out, time.time() - t

    jobs = []
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for name, fn in BLOCKS:
            if only and name not in only:
                continue
            bname, header, rows = fn()
            assert bname == name, (bname, name)
            jobs.append((name, ex.submit(run, name, write_vectors(name, header, rows))))
        ok = True
        for name, job in jobs:
            rc, out, dt = job.result()
            last = out.strip().splitlines()[-1] if out.strip() else "(no output)"
            print(f"{last:<60} {dt:6.1f}s", flush=True)
            if rc != 0:
                ok = False
                print("\n".join(out.strip().splitlines()[:12]))
    return ok


# ------------------------------------------------------------------------- SP counter
def sp_model(stim):
    """Python model of SPCOUNTER: returns (SP, SPN) after each cycle."""
    sp = 0xFF
    out = []
    for en, push in stim:
        nxt = sp
        if en:
            nxt = (sp - 1) & 255 if push else (sp + 1) & 255
        sp = nxt
        # after the edge, the stimulus for the next cycle drives SPN; computed by caller
        out.append(sp)
    return out


def run_sp():
    rnd = random.Random(5)
    # cycle n of TB_SP sees STIM[n+1] (counter increments on the rising edge)
    stim = [(1, 1)] * 20 + [(1, 0)] * 25 + [(0, 1)] * 5 + [(rnd.randrange(2), rnd.randrange(2))
                                                           for _ in range(200)]
    image = [0] + [en | push << 1 for en, push in stim]
    os.makedirs(VEC, exist_ok=True)
    img = os.path.join(VEC, "sp_stim.txt")
    with open(img, "w") as f:
        f.write("v2.0 raw\n" + " ".join(f"{v:x}" for v in image) + "\n")
    rc, out = harness(["run", CIRC, "TB_SP", "-l", img, "STIM", "-n", str(len(stim)),
                       "-p", "SPV,SPNV"])
    lines = [ln.split() for ln in out.splitlines() if ln and ln[0].isdigit()]

    def step(v, en, push):
        return ((v - 1) & 255 if push else (v + 1) & 255) if en else v
    sp = 0xFF
    bad = 0
    for i, (cyc, spv, spnv) in enumerate(lines):
        en, push = stim[i]
        sp = step(sp, en, push)        # falling edge of cycle i applies stimulus i
        spn = step(sp, en, push)       # sampled while stimulus i is still applied
        if int(spv, 16) != sp or int(spnv, 16) != spn:
            bad += 1
            if bad < 5:
                print(f"  cycle {cyc}: SP={spv} SPN={spnv}, want {sp:02x} {spn:02x}")
    print(f"TB_SP: {len(lines)} cycles, {bad} mismatches")
    return bad == 0 and len(lines) == len(stim)


# ------------------------------------------------------------------------- official runner
def run_official():
    """Logisim's own test-vector runner (-w) on a few blocks, as a cross-check of the harness."""
    ok = True
    for fn, limit in ((vec_seg7, None), (vec_cmp4, None), (vec_brec, None), (vec_cla4, None)):
        name, header, rows = fn()
        # Logisim's format: header with [width], values in binary (x = don't care)
        widths = {"CLA4": {"A": 4, "B": 4, "S": 4}, "CMP4": {"A": 4, "B": 4},
                  "SEG7DEC": {"PV": 8}}.get(name, {})
        hdr = [f"{c}[{widths[c]}]" if c in widths else c for c in header]

        def conv(v, c):
            if v == "x":
                return "x" * widths.get(c, 1) if widths.get(c, 1) > 1 else "x"
            if v.startswith("0x"):
                return format(int(v, 16), f"0{widths.get(c, 1)}b")
            return v
        path = os.path.join(VEC, f"official_{name}.txt")
        with open(path, "w") as f:
            f.write(" ".join(hdr) + "\n")
            for r in rows:
                f.write(" ".join(conv(v, c) for v, c in zip(r, header)) + "\n")
        r = subprocess.run([APP, "-w", name, path, CIRC], capture_output=True, text=True,
                           timeout=600)
        tail = (r.stdout + r.stderr).strip().splitlines()
        summary = [ln for ln in tail if "pass" in ln.lower() or "fail" in ln.lower()]
        print(f"official -w {name}: exit {r.returncode}; " + (summary[-1] if summary else tail[-1] if tail else ""))
        ok &= r.returncode == 0
    return ok


def main(argv):
    import gen_circ  # noqa: E402  (compiles the Java harness into build/ if needed)
    gen_circ.ensure_harness()
    what = argv[1] if len(argv) > 1 else "all"
    only = argv[2:] or None
    ok = True
    if what in ("blocks", "all"):
        ok &= run_blocks(only)
    if what in ("sp", "all"):
        ok &= run_sp()
    if what in ("official", "all"):
        ok &= run_official()
    print("CIRCUIT BLOCK TESTS:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
