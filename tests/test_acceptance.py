"""Acceptance demos run on the Python reference model, for both program builds."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
sys.path.insert(0, HERE)
import asm  # noqa: E402
import sim  # noqa: E402
from demos import DEMOS, FIRST_KEY, KEY_SPACING, PHASE1_DEMOS  # noqa: E402

ROOT = os.path.join(HERE, "..")
BUILDS = {name: asm.assemble_file(os.path.join(ROOT, "programs", f"calc_{name}.asm")).image()
          for name in ("int", "poll")}


def run_demo(build, keys, extra=KEY_SPACING):
    sched = sim.schedule(sim.parse_keys(keys), FIRST_KEY, KEY_SPACING)
    return sim.run(BUILDS[build], sched, max(sched) + extra)


class Demos(unittest.TestCase):
    def test_demos(self):
        for build in BUILDS:
            for name, keys, res, rem, lamps in DEMOS:
                with self.subTest(build=build, demo=name):
                    cpu = run_demo(build, keys)
                    if name == "entry_limit":
                        # '=' after A selects compare mode; the display still shows 25
                        self.assertEqual(sim.display_string(cpu)[0], " 25")
                        continue
                    self.assertEqual(sim.display_string(cpu), (res, rem, lamps))

    def test_clear_resets_state(self):
        for build in BUILDS:
            cpu = run_demo(build, "1 0 0 / 7 = C")
            self.assertEqual(cpu.R[4:8], [0, 0, 0, 0])
            self.assertEqual(cpu.ports, [0x80, 0x80, 0, 0x80, 0x80, 0, 0x80])

    def test_stack_balanced(self):
        for build in BUILDS:
            for name, keys, *_ in DEMOS:
                self.assertEqual(run_demo(build, keys).sp, 0xFE, f"{build} {name}")  # one CALL deep, in getkey


class PollingVsInterrupt(unittest.TestCase):
    def test_busy_counter(self):
        keys = "1 2 * 9 ="
        poll = run_demo("poll", keys)
        intr = run_demo("int", keys)
        # polling: the CPU executes an instruction in every cycle
        self.assertEqual(poll.busy, poll.cycle)
        # interrupt: BUSY only counts the cycles spent processing keys
        self.assertLess(intr.busy, poll.busy // 3)
        # identical displays
        self.assertEqual(sim.display_string(poll), sim.display_string(intr))

    def test_busy_frozen_while_waiting(self):
        cpu = sim.CPU(BUILDS["int"])
        for _ in range(200):
            cpu.step()
        b = cpu.busy
        self.assertTrue(cpu.sleep)
        for _ in range(1000):
            cpu.step()
        self.assertEqual(cpu.busy, b)
        cpu.step(5)
        for _ in range(300):
            cpu.step()
        self.assertGreater(cpu.busy, b)
        self.assertEqual(sim.display_string(cpu)[0], "  5")


class Phase1(unittest.TestCase):
    """programs/calc_phase1.asm: + and - with polled input, on Phase 1 hardware only."""
    ROM = asm.assemble_file(os.path.join(ROOT, "programs", "calc_phase1.asm")).image()

    def test_only_phase1_instructions(self):
        for addr, w in enumerate(self.ROM):
            op = w >> 12
            self.assertNotIn(op, (0xA, 0xB, 0xE), f"{addr:02x}: {w:04x} is a Phase 2 instruction")
            if op == 0xF:
                self.assertIn((w >> 4) & 0xF, (0, 1, 2), f"{addr:02x}: {w:04x} (WAIT/HALT)")

    def test_demos(self):
        for name, keys, res, rem, lamps in PHASE1_DEMOS:
            with self.subTest(demo=name):
                sched = sim.schedule(sim.parse_keys(keys), FIRST_KEY, KEY_SPACING)
                cpu = sim.run(self.ROM, sched, max(sched) + KEY_SPACING)
                self.assertEqual(sim.display_string(cpu), (res, rem, lamps))
                self.assertEqual(cpu.busy, cpu.cycle)      # polling: never asleep
                self.assertEqual(cpu.sp, 0xFF)             # the stack is never used


if __name__ == "__main__":
    unittest.main()
