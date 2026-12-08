#!/usr/bin/env python3
"""Run every CALC-8 test and print one summary.

    python3 tests/run_all.py            assemble the ROM images, then run all tests
    python3 tests/run_all.py --regen    also regenerate calc8.circ first (tools/gen_circ.py)

Steps:
  1. assemble programs/*.asm into rom/*.txt (ROM images) and build/*.lst (listings)
  2. Python unit tests: assembler, reference model, acceptance demos in the model
  3. circuit block tests in headless Logisim: exhaustive or large test vectors per
     subcircuit, the SP counter sequence, and Logisim's own -w test-vector runner
  4. integration: the CPU (TESTBENCH) and the whole main circuit, trace-compared with
     the model on every cycle for every demo, including the displays and lamps on main
  5. the main-circuit demos again with every key held 390 cycles (a slow click), to show
     that a held key is read once
  6. step 4 again with the CPU on the microprogrammed control unit (MCONTROL)
  7. step 4 again with the control unit switched (MICRO / UCODE flipped) in the middle
     of every cycle, to show that MICRO may be changed while a program runs
"""
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROGRAMS = ["calc_int", "calc_poll", "calc_phase1", "calc_fp"]


def step(title, cmd):
    print(f"\n=== {title}\n$ {' '.join(cmd)}", flush=True)
    t0 = time.time()
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    out = r.stdout + r.stderr
    print(out.rstrip())
    return r.returncode, out, time.time() - t0


def main(argv):
    results = []
    os.makedirs(os.path.join(ROOT, "build"), exist_ok=True)

    ok = True
    for p in PROGRAMS:
        rc, out, _ = step(f"assemble {p}", [sys.executable, "tools/asm.py", f"programs/{p}.asm",
                                            "-o", f"rom/{p}.txt", "-l", f"build/{p}.lst"])
        ok &= rc == 0
    results.append(("ROM images (rom/*.txt)", ok, f"{len(PROGRAMS)} programs assembled"))

    if "--regen" in argv:
        rc, out, _ = step("generate calc8.circ", [sys.executable, "tools/gen_circ.py"])
        m = re.search(r"lint problems: (\d+)", out)
        results.append(("calc8.circ generated + lint", rc == 0 and m and m.group(1) == "0",
                        m.group(0) if m else "no lint result"))

    rc, out, dt = step("unit tests", [sys.executable, "-m", "unittest", "discover", "-s", "tests",
                                      "-p", "test_*.py"])
    m = re.search(r"Ran (\d+) tests", out)
    results.append(("Python unit tests", rc == 0, f"{m.group(1) if m else '?'} tests, "
                    f"{'OK' if rc == 0 else 'FAILED'} ({dt:.0f}s)"))

    rc, out, dt = step("circuit block tests", [sys.executable, "tests/circuit_tests.py", "all"])
    vec = re.findall(r"^(\w+): (\d+) vectors, (\d+) failed", out, re.M)
    off = re.findall(r"official -w (\w+): exit \d+; Passed: (\d+), Failed: (\d+)", out)
    sp = re.search(r"TB_SP: (\d+) cycles, (\d+) mismatches", out)
    nvec = sum(int(n) for _, n, _ in vec)
    nbad = sum(int(f) for _, _, f in vec) + sum(int(f) for _, _, f in off)
    results.append(("Circuit block tests", rc == 0 and nbad == 0 and "BLOCK TESTS: PASS" in out,
                    f"{len(vec)} subcircuits, {nvec} vectors, {nbad} failed; "
                    f"Logisim -w: {len(off)} circuits; SP counter: "
                    f"{sp.group(1) + ' cycles, ' + sp.group(2) + ' mismatches' if sp else '?'} "
                    f"({dt:.0f}s)"))

    rc, out, dt = step("integration (TESTBENCH and main vs sim.py)",
                       [sys.executable, "tests/integration.py"])
    m = re.search(r"INTEGRATION: (\d+)/(\d+) traces identical to the model, (\d+) cycles", out)
    results.append(("Integration traces", rc == 0,
                    f"{m.group(1)}/{m.group(2)} traces identical, {m.group(3)} cycles "
                    f"compared ({dt:.0f}s)" if m else "no summary"))

    rc, out, dt = step("main demos with long key presses",
                       [sys.executable, "tests/integration.py", "main", "--hold", "390"])
    m = re.search(r"INTEGRATION: (\d+)/(\d+) traces identical to the model, (\d+) cycles", out)
    results.append(("Long key presses (390 cycles)", rc == 0,
                    f"{m.group(1)}/{m.group(2)} main traces identical, {m.group(3)} cycles "
                    f"compared ({dt:.0f}s)" if m else "no summary"))

    rc, out, dt = step("integration with the microprogrammed control unit",
                       [sys.executable, "tests/integration.py", "--micro"])
    m = re.search(r"INTEGRATION: (\d+)/(\d+) traces identical to the model, (\d+) cycles", out)
    results.append(("Microprogrammed control", rc == 0,
                    f"{m.group(1)}/{m.group(2)} traces identical, {m.group(3)} cycles "
                    f"compared ({dt:.0f}s)" if m else "no summary"))

    rc, out, dt = step("integration with the control unit switched every cycle",
                       [sys.executable, "tests/integration.py", "--flip-micro"])
    m = re.search(r"INTEGRATION: (\d+)/(\d+) traces identical to the model, (\d+) cycles", out)
    results.append(("MICRO switched every cycle", rc == 0,
                    f"{m.group(1)}/{m.group(2)} traces identical, {m.group(3)} cycles "
                    f"compared ({dt:.0f}s)" if m else "no summary"))

    print("\n" + "=" * 78 + "\nSUMMARY")
    for name, good, info in results:
        print(f"  {'PASS' if good else 'FAIL'}  {name:30s} {info}")
    allok = all(g for _, g, _ in results)
    print("ALL TESTS PASS" if allok else "SOME TESTS FAILED")
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
