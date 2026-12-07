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
import qm  # noqa: E402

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


def vec_pprow():
    rows = []
    for x in range(256):
        for one, two, neg in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (0, 1, 1)):
            mag = x if one else (2 * x if two else 0)
            v = (mag ^ (0x3FF if neg else 0)) & 0x3FF
            rows.append([h(x), b1(one), b1(two), b1(neg), h(v)])
    return "PPROW", ["X", "ONE", "TWO", "NEG", "V"], rows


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
    rows = []
    for k in range(16):
        bits = ["0"] * 16
        bits[k] = "1"
        rows.append(bits + [h(k), "1"])
    rows.append(["0"] * 16 + ["x", "0"])
    # two keys at once: the higher code wins (priority encoder)
    bits = ["0"] * 16
    bits[3] = bits[9] = "1"
    rows.append(bits + [h(9), "1"])
    return "KEYPAD", [f"K{i}" for i in range(16)] + ["KEY", "KSTB"], rows


BLOCKS = [vec_cla4, vec_cla8, vec_add16, vec_cmp4, vec_cmp8, vec_seg7, vec_brec, vec_pprow,
          vec_booth8, vec_alu, vec_control, vec_mcontrol, vec_keypad]


def run_blocks(only=None):
    ok = True
    for fn in BLOCKS:
        name, header, rows = fn()
        if only and name not in only:
            continue
        path = write_vectors(name, header, rows)
        t = time.time()
        rc, out = harness(["vec", CIRC, name, path])
        last = out.strip().splitlines()[-1] if out.strip() else "(no output)"
        print(f"{last:<60} {time.time() - t:6.1f}s")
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
