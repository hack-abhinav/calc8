"""The microcode (tools/control_ref.py) reproduces the hardwired control unit's reference."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "tools"))
import control_ref as C  # noqa: E402


class Microcode(unittest.TestCase):
    def test_every_word_and_flag_value(self):
        code = C.microcode()
        flags = [(z, c, g) for z in (0, 1) for c in (0, 1) for g in (0, 1)]
        for ir in range(65536):
            for f in flags:
                self.assertEqual(C.micro_control(ir, *f, code=code), C.control(ir, *f),
                                 f"IR={ir:04x} flags={f}")

    def test_size(self):
        code = C.microcode()
        self.assertEqual(len(code), 1 << C.UADDR_BITS)
        self.assertTrue(all(0 <= w < 1 << C.UWIDTH for w in code))


if __name__ == "__main__":
    unittest.main()
