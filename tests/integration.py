#!/usr/bin/env python3
"""CPU and whole-system integration test.

1. TESTBENCH: the CPU in calc8.circ runs headless in Logisim-evolution with a program ROM and
   scripted key strobes. Its trace is compared with the Python reference model tools/sim.py
   on every cycle and in every column:

       PC IR R0..R7 FZ FC FG SP IE SLEEP KR P0..P9 BUSY HALTED FA FB

2. main: the user-facing circuit runs exactly as in the GUI. The POLL and FP pins select the
   program ROM, and the keypad Buttons are pressed (held for 20 cycles). The same 31 columns
   must equal the model on every cycle. On every cycle, every 7-segment display (segments and
   decimal point, after the display's own leading-zero blanking), status lamp, BUSY/PC/FA/FB
   hex digit and mode lamp must also show what its port or signal holds. At the end the
   decoded displays must read the demo's expected answer.

    python3 tests/integration.py                 everything
    python3 tests/integration.py phase1 phase2 fpu   the instruction test programs only
    python3 tests/integration.py int:mul_12x9    one demo of one build ("int", "poll", "p1"
                                                 or "fp")
    python3 tests/integration.py main            all demos on the main circuit
    python3 tests/integration.py main --hold 390 the same, each key held 390 cycles (a slow
                                                 click): a held key must still count once
    python3 tests/integration.py --micro         everything, with the CPU running on the
                                                 microprogrammed control unit (MCONTROL)
    python3 tests/integration.py --flip-micro    everything, with the control unit switched
                                                 (MICRO / UCODE flipped) in the middle of every
                                                 cycle, while the control word is in use

A mismatch is reported with the first differing cycle and columns. It is a bug to fix in
the circuit or the model, never a reason to relax the comparison.
"""
import concurrent.futures as cf
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, HERE)
import asm  # noqa: E402
import sim  # noqa: E402
from demos import DEMOS, FIRST_KEY, FP_DEMOS, KEY_SPACING, PHASE1_DEMOS  # noqa: E402
from qm import DIGIT_SEGS, SEGMENTS  # noqa: E402

JAR = os.environ.get("LOGISIM_JAR",
                     "/Applications/Logisim-evolution.app/Contents/app/logisim-evolution-5.1.0-all.jar")
CIRC = os.environ.get("CALC8_CIRC", os.path.join(ROOT, "calc8.circ"))
OUT = os.path.join(ROOT, "build", "integ")
HOLD = 20   # cycles a keypad Button stays pressed on main (--hold)
MICRO = 0   # 1: the CPU uses the microprogrammed control unit (--micro)
FLIP = 0    # k > 0: flip MICRO / UCODE mid-cycle every k cycles (--flip-micro sets 1)
PROBES =(["CPU/PC", "CPU/IR"] + [f"REGFILE/R{i}" for i in range(8)] +
          ["CPU/" + n for n in sim.TRACE_COLUMNS[10:]])
assert len(PROBES) == len(sim.TRACE_COLUMNS)
# main circuit: displays (7-segment inputs a..g,dp packed LSB first), lamps, hex digits
RES = ["RES4", "RES3", "RES2", "RES1", "RES0"]
REM = ["REM2", "REM1", "REM0"]
DISPLAYS = (RES + REM + ["MINUS", "ERROR", "LESS", "EQUAL", "GREATER", "BUSY3", "BUSY2",
                         "BUSY1", "BUSY0", "PCHI", "PCLO", "INT_ENABLED_LAMP", "WAITING_LAMP",
                         "HALT_LAMP"] + [f"F{r}{i}" for r in "AB" for i in range(3, -1, -1)])
SEG_BITS = [sum(1 << SEGMENTS.index(s) for s in segs) for segs in DIGIT_SEGS]
SEG_CHAR = {bits: str(d) for d, bits in enumerate(SEG_BITS)}
SEG_CHAR[0] = " "
EXPECTED = {name: (res, rem, lamps) for name, keys, res, rem, lamps in DEMOS}
EXPECTED["entry_limit"] = ("   25", "   ", [])   # '=' after A enters compare mode; 25 stays shown
EXPECTED.update({name: (res, rem, lamps) for name, keys, res, rem, lamps in PHASE1_DEMOS})
EXPECTED.update({name: (res, rem, lamps) for name, keys, res, rem, lamps in FP_DEMOS})
BUILD_DEMOS = {"int": DEMOS, "poll": DEMOS, "p1": PHASE1_DEMOS, "fp": FP_DEMOS}


def circ_rom(label):
    """Words stored in calc8.circ for the ROM with this label (contents attribute)."""
    import xml.etree.ElementTree as ET
    for comp in ET.parse(CIRC).getroot().iter("comp"):
        attrs = {a.get("name"): (a.get("val") if a.get("val") is not None else a.text)
                 for a in comp.findall("a")}
        if comp.get("name") == "ROM" and attrs.get("label") == label:
            lines = attrs["contents"].strip().splitlines()
            addr_bits = int(lines[0].split()[1])
            words = []
            for tok in " ".join(lines[1:]).split():
                n, _, v = tok.rpartition("*")
                words += [int(v, 16)] * (int(n) if n else 1)
            return words + [0] * ((1 << addr_bits) - len(words))
    raise KeyError(label)


def segments_for(v):
    """Segment pattern a port value must light: bit 7 blanks, else the BCD digit."""
    if v & 0x80:
        return 0
    if (v & 0xF) > 9:
        return None   # never produced by the programs; checked separately
    return SEG_BITS[v & 0xF]


def expected_display_values(vals):
    """vals: dict column -> int (model columns). Returns dict display -> expected int
    (7-segment displays: segments a..g in bits 0..6, the decimal point in bit 7)."""
    out = {}
    ports = [vals[f"P{i}"] for i in range(sim.NPORTS)]
    for lab, port, (ch, dp) in zip(RES, sim.RESULT_PORTS, sim.result_digits(ports)):
        segs = 0 if ch == " " else segments_for(ports[port])
        out[lab] = None if segs is None else segs | dp << 7
    for lab, port in zip(REM, ("P6", "P3", "P4")):
        out[lab] = segments_for(vals[port])
    for bit, lab in enumerate(("MINUS", "ERROR", "LESS", "EQUAL", "GREATER")):
        out[lab] = vals["P5"] >> bit & 1
    for i in range(4):
        out[f"BUSY{i}"] = vals["BUSY"] >> (4 * i) & 0xF
    out["PCHI"], out["PCLO"] = vals["PC"] >> 4, vals["PC"] & 0xF
    out["INT_ENABLED_LAMP"], out["WAITING_LAMP"] = vals["IE"], vals["SLEEP"]
    out["HALT_LAMP"] = vals["HALTED"]
    for r in "AB":
        for i in range(4):
            out[f"F{r}{i}"] = vals[f"F{r}"] >> (4 * i) & 0xF
    return out


def cases():
    """(name, program file, key schedule {cycle: key}, cycles)"""
    out = [
        ("phase1", "programs/phase1_test.asm", {300: 7}, 400),
        ("phase2", "programs/phase2_test.asm", {100: 3, 300: 5, 500: 9}, 700),
        ("fpu", "programs/fpu_test.asm", {}, 200),
    ]
    for target in ("", "main:"):
        for build in ("int", "poll", "p1", "fp"):
            prog = "programs/calc_phase1.asm" if build == "p1" else f"programs/calc_{build}.asm"
            for name, keys, *_ in BUILD_DEMOS[build]:
                sched = sim.schedule(sim.parse_keys(keys), FIRST_KEY, KEY_SPACING)
                out.append((f"{target}{build}:{name}", prog, sched, max(sched) + KEY_SPACING))
    return out


def harness(args, timeout=1800):
    cp = JAR + os.pathsep + os.path.join(ROOT, "build")
    r = subprocess.run(["java", "-Djava.awt.headless=true", "-cp", cp, "LogiHarness"] + args,
                       capture_output=True, text=True, timeout=timeout)
    return r.returncode, r.stdout, r.stderr


def run_case(case):
    name, prog, sched, cycles = case
    t0 = time.time()
    tag = name.replace(":", "_")
    image = asm.assemble_file(os.path.join(ROOT, prog)).image()
    rom_path = os.path.join(OUT, tag + ".rom")
    key_path = os.path.join(OUT, tag + ".keys")
    with open(rom_path, "w") as f:
        f.write("v2.0 raw\n" + "\n".join(
            " ".join(f"{w:04x}" for w in image[i:i + 8]) for i in range(0, len(image), 8)) + "\n")
    with open(key_path, "w") as f:
        f.write(sim.key_rom_image(sched))

    model = []
    cpu = sim.run(image, sched, cycles, model)

    on_main = name.startswith("main:")
    if on_main:
        # main has three programs built in (ROM_INT, ROM_POLL, ROM_FP); the POLL and FP pins
        # select one of them. Check that the built-in ROM is the program the model is running.
        build = name.split(":")[1]
        load = []
        if build == "p1":
            # the Phase 1 program is not built in: load it into ROM_POLL as a student would
            # (right-click the ROM > Load Image...) and select it with POLL = 1
            load = ["-l", rom_path, "ROM_POLL"]
        else:
            rom = circ_rom("ROM_" + build.upper())
            if rom[:len(image)] != image or any(rom[len(image):]):
                return name, False, 0, "main's built-in ROM differs from the assembled program", 0
        presses = ",".join(f"{c}:KEY_{k:X}" for c, k in sorted(sched.items()))
        args = ["run", CIRC, "main", "-set", f"POLL={0 if build == 'int' else 1}",
                "-set", f"FP={1 if build == 'fp' else 0}", "-set", f"MICRO={MICRO}", *load,
                *(["-toggle", f"MICRO:{FLIP}"] if FLIP else []),
                "-press", presses, "-hold", str(HOLD), "-n", str(cycles),
                "-p", ",".join(PROBES + DISPLAYS)]
    else:
        args = ["run", CIRC, "TESTBENCH", "-set", f"UCODE={MICRO}", "-l", rom_path, "PROG",
                *(["-toggle", f"UCODE:{FLIP}"] if FLIP else []),
                "-l", key_path,
                "KEYS", "-n", str(cycles), "-p", ",".join(PROBES)]
    rc, out, err = harness(args)
    with open(os.path.join(OUT, tag + ".trace"), "w") as f:
        f.write(out + err)
    if rc != 0:
        return name, False, 0, f"harness exit {rc}: {(out + err)[-600:]}", time.time() - t0
    circ = [ln for ln in out.splitlines()[1:] if ln[:1].isdigit()]
    if on_main:
        disp_rows = []
        for i, ln in enumerate(circ):
            f = ln.split()
            core, disp = f[:1 + len(PROBES)], f[1 + len(PROBES):]
            vals = {col: int(v, 16) for col, v in zip(sim.TRACE_COLUMNS, core[1:])}
            want = expected_display_values(vals)
            for lab, v in zip(DISPLAYS, disp):
                w = want[lab]
                if w is None:
                    return name, False, i, f"cycle {i + 1}: {lab} port value has no digit", 0
                if int(v, 16) != w:
                    return (name, False, i, f"cycle {i + 1}: display {lab} shows {v}, its "
                            f"signal says {w:x}\n      {ln}", time.time() - t0)
            disp_rows.append(disp)
            circ[i] = " ".join(core)
    for i, (c, m) in enumerate(zip(circ, model)):
        if c != m:
            cf_, mf = c.split(), m.split()
            cols = [f"{col} circuit={a} model={b}"
                    for col, a, b in zip(["cycle"] + sim.TRACE_COLUMNS, cf_, mf) if a != b]
            msg = (f"first mismatch at cycle {i + 1}: " + "; ".join(cols) +
                   f"\n      circuit: {c}\n      model:   {m}")
            return name, False, i, msg, time.time() - t0
    if len(circ) != len(model):
        return (name, False, min(len(circ), len(model)),
                f"length differs: circuit {len(circ)} cycles, model {len(model)}", time.time() - t0)
    info = f"{len(model)} cycles" + (", halted" if cpu.halted else "") + f", BUSY={cpu.busy}"
    demo = name.split(":")[-1]
    if demo in EXPECTED:
        shown = sim.display_string(cpu)
        if on_main:
            # what a person sees: decode the lit segments and lamps of the last cycle
            d = dict(zip(DISPLAYS, (int(v, 16) for v in disp_rows[-1])))
            res = "".join(SEG_CHAR.get(d[k] & 0x7F, "?") + ("." if d[k] & 0x80 else "")
                          for k in RES)
            rem = "".join(SEG_CHAR.get(d[k] & 0x7F, "?") + ("." if d[k] & 0x80 else "")
                          for k in REM)
            lamps = [sym for lab, sym in (("MINUS", "-"), ("ERROR", "E"), ("LESS", "<"),
                                          ("EQUAL", "="), ("GREATER", ">")) if d[lab]]
            shown = (res, rem, lamps)
        if shown != EXPECTED[demo]:
            return (name, False, len(model), f"display {shown} != expected {EXPECTED[demo]}",
                    time.time() - t0)
        res, rem, lamps = shown
        info += f", display '{res}' rem '{rem}' lamps {''.join(lamps) or '-'}"
    return name, True, len(model), info, time.time() - t0


def main(argv):
    global HOLD, MICRO, FLIP
    if "--micro" in argv:
        MICRO = 1
        argv = [a for a in argv if a != "--micro"]
    if "--flip-micro" in argv:
        FLIP = 1
        argv = [a for a in argv if a != "--flip-micro"]
    if "--hold" in argv:
        i = argv.index("--hold")
        HOLD = int(argv[i + 1])
        argv = argv[:i] + argv[i + 2:]
        if not 1 <= HOLD < KEY_SPACING:
            print(f"--hold must be 1..{KEY_SPACING - 1} (keys are {KEY_SPACING} cycles apart)")
            return 2
    os.makedirs(OUT, exist_ok=True)
    import gen_circ  # noqa: E402  (compiles tools/harness/LogiHarness.java into build/ if needed)
    gen_circ.ensure_harness()
    sel = cases()
    if argv:
        sel = [c for c in sel if c[0] in argv or c[0].split(":")[0] in argv
               or ":".join(c[0].split(":")[:2]) in argv]
        if not sel:
            print("no such case:", " ".join(argv))
            return 2
    t0 = time.time()
    failed = 0
    total_cycles = 0
    with cf.ThreadPoolExecutor(max_workers=max(1, min(6, (os.cpu_count() or 2) // 2))) as ex:
        for name, ok, n, msg, dt in ex.map(run_case, sel):
            total_cycles += n
            failed += not ok
            print(f"  {'PASS' if ok else 'FAIL'} {name:22s} {dt:5.1f}s  {msg}")
    held = f", keys held {HOLD} cycles on main" if HOLD != 20 else ""
    held += ", microprogrammed control" if MICRO else ""
    held += ", control unit switched every cycle" if FLIP else ""
    print(f"INTEGRATION: {len(sel) - failed}/{len(sel)} traces identical to the model, "
          f"{total_cycles} cycles compared{held}, {time.time() - t0:.0f}s")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
