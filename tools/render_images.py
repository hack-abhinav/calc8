#!/usr/bin/env python3
"""Render the drawings in docs/img/ from calc8.circ with Logisim's own renderer (headless).

    python3 tools/render_images.py

The main_*.png images are taken after running a demo on the main circuit (keypad buttons
pressed by the harness, POLL and FP pins set), so the displays show the results.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import gen_circ  # noqa: E402

SUBCIRCUITS = ["CPU", "CONTROL", "MCONTROL", "ALU", "REGFILE", "IOPORTS", "CLA4", "CLA8", "ADD16", "BOOTH8",
               "BREC", "PPROW", "CMP4", "CMP8", "SEG7DEC", "SPCOUNTER", "KEYLATCH", "KEYPAD",
               "TESTBENCH",
               # the floating-point unit (tools/gen_fpu.py)
               "FPU", "FADDSUB", "FMUL", "FDIV", "FCMP", "FROUND", "ITOF", "FTOI", "BCD5", "ADD3",
               "BOOTH11", "PPROW11", "DIVROW", "LZBLANK"]
DEMOS = [  # (file, POLL, FP, keys)
    ("main_12x9.png", 0, 0, "1 2 * 9 ="),
    ("main_5minus9_poll.png", 1, 0, "5 - 9 ="),
    ("main_fp_22by7.png", 0, 1, "2 2 / 7 ="),
    ("main_fp_1minus2p5.png", 0, 1, "1 - 2 . 5 ="),
]


def harness(args):
    cp = gen_circ.JAR + os.pathsep + gen_circ.BUILD
    r = subprocess.run(["java", "-Djava.awt.headless=true", "-cp", cp, "LogiHarness"] + args,
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(r.stdout + r.stderr)
    return r.stdout


def main():
    gen_circ.ensure_harness()
    import sim
    out = os.path.join(ROOT, "docs", "img")
    os.makedirs(out, exist_ok=True)
    circ = os.path.join(ROOT, "calc8.circ")
    for name in SUBCIRCUITS:
        print(harness(["png", circ, name, os.path.join(out, name + ".png"), "0.5"]).strip())
    for fname, poll, fp, keys in DEMOS:
        sched = sim.schedule(sim.parse_keys(keys), 20, 400)
        presses = ",".join(f"{c}:KEY_{k:X}" for c, k in sorted(sched.items()))
        n = max(sched) + 400
        txt = harness(["run", circ, "main", "-set", f"POLL={poll}", "-set", f"FP={fp}",
                       "-press", presses, "-n", str(n),
                       "-p", "CPU/PC", "-every", str(n + 1), "-png", os.path.join(out, fname), "0.6"])
        print(txt.strip().splitlines()[-1])


if __name__ == "__main__":
    main()
