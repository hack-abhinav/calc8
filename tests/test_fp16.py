"""Unit tests for tools/fp16.py: the half-precision reference and the circuit algorithms.

The reference (exact fractions, one rounding) is checked against Python's own
half-precision packing (struct 'e'); the hw_* functions, which follow the gates of the FPU
blocks step by step, are checked against the reference. tests/circuit_tests.py then checks
each FPU block in Logisim against the reference.
"""
import os
import random
import struct
import sys
import unittest
from fractions import Fraction

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import fp16  # noqa: E402

EDGE = [0x0000, 0x8000, 0x0001, 0x03FF, 0x0400, 0x8400, 0x07FF, 0x3BFF, 0x3C00, 0xBC00,
        0x3C01, 0x3555, 0x4900, 0x7BFF, 0xFBFF, 0x7C00, 0xFC00, 0x7E00, 0x2E66, 0x3266]


def struct_half(x):
    return struct.unpack("<H", struct.pack("<e", x))[0]


def pairs(n, seed):
    rnd = random.Random(seed)
    out = [(a, b) for a in EDGE for b in EDGE]
    out += [(rnd.randrange(65536), rnd.randrange(65536)) for _ in range(n)]
    for _ in range(n):           # close values: cancellation, carries in rounding
        a = rnd.randrange(65536)
        out.append((a, a ^ rnd.randrange(1 << rnd.randrange(1, 12)) ^ rnd.randrange(2) << 15))
    return out


class Reference(unittest.TestCase):
    def test_round16_matches_struct(self):
        rnd = random.Random(1)
        for _ in range(20000):
            x = rnd.uniform(-1, 1) * 2.0 ** rnd.randrange(-14, 16)
            if abs(x) < 2.0 ** -14 or abs(x) >= 65520:
                continue                       # flush to zero / overflow: checked below
            self.assertEqual(fp16.round16(Fraction(x)), (struct_half(x), 0), repr(x))

    def test_values(self):
        self.assertEqual(fp16.from_float(0.1), 0x2E66)
        self.assertEqual(fp16.from_float(65504), 0x7BFF)
        self.assertEqual(fp16.div(0x3C00, 0x4200), (0x3555, 0))            # 1/3
        self.assertEqual(fp16.add(0x7BFF, 0x7BFF), (0x7C00, 1))            # overflow
        self.assertEqual(fp16.mul(0xFBFF, 0x4000), (0xFC00, 1))            # -inf
        self.assertEqual(fp16.mul(0x0400, 0x3800), (0x0000, 0))            # flush to zero
        self.assertEqual(fp16.div(0x0000, 0x0000), (fp16.NAN, 1))
        self.assertEqual(fp16.div(0xBC00, 0x0000), (0xFC00, 1))            # -1 / +0
        self.assertEqual(fp16.add(0x3C00, 0xBC00), (0x0000, 0))            # +0, never -0
        self.assertEqual(fp16.add(0x7C00, 0x3C00), (fp16.NAN, 1))          # inf in: NaN
        self.assertEqual(fp16.cmp(0x8000, 0x0000), (1, 0, 0))              # -0 = +0
        self.assertEqual(fp16.cmp(0x7E00, 0x7E00), (0, 0, 0))              # unordered

    def test_to_dec(self):
        self.assertEqual(fp16.to_dec(0x4380, 2), 375)                      # 3.75
        self.assertEqual(fp16.to_dec(0x3555, 3), 333)                      # 0.33325
        self.assertEqual(fp16.to_dec(0x3800, 0), 0)                        # 0.5: tie to even
        self.assertEqual(fp16.to_dec(0x3E00, 0), 2)                        # 1.5: tie to even
        self.assertEqual(fp16.to_dec(0x7BFF, 0), 65504)
        self.assertEqual(fp16.to_dec(0x7BFF, 1), 655040 % 65536)           # modulo 2^16
        self.assertEqual(fp16.to_dec(0x7BFF, 2), 0)                        # e + k > 31
        self.assertEqual(fp16.to_dec(0x7C00, 0), 0)
        self.assertEqual(fp16.to_dec(0x4380, 5), 0)                        # k > 4

    def test_itof_exact(self):
        for n in range(256):
            self.assertEqual(fp16.to_float(fp16.itof(n)), n)


class CircuitAlgorithms(unittest.TestCase):
    """The step-by-step algorithms of the FPU blocks against the reference."""

    def test_addsub(self):
        for a, b in pairs(3000, 2):
            for sub in (0, 1):
                self.assertEqual(fp16.hw_addsub(a, b, sub), fp16.add(a, b, sub),
                                 f"{a:04x} {'-' if sub else '+'} {b:04x}")

    def test_mul(self):
        for a, b in pairs(3000, 3):
            self.assertEqual(fp16.hw_mul(a, b), fp16.mul(a, b), f"{a:04x} x {b:04x}")

    def test_div(self):
        for a, b in pairs(3000, 4):
            self.assertEqual(fp16.hw_div(a, b), fp16.div(a, b), f"{a:04x} / {b:04x}")

    def test_cmp(self):
        for a, b in pairs(3000, 5) + [(a, a) for a in EDGE]:
            self.assertEqual(fp16.hw_cmp(a, b), fp16.cmp(a, b), f"{a:04x} ? {b:04x}")

    def test_itof_all(self):
        for n in range(256):
            self.assertEqual(fp16.hw_itof(n), fp16.itof(n))

    def test_ftoi(self):
        for h in range(0, 65536, 5):
            for k in range(8):
                self.assertEqual(fp16.hw_ftoi(h, k), fp16.to_dec(h, k), f"{h:04x} k={k}")

    def test_bcd_all(self):
        for n in range(65536):
            self.assertEqual(fp16.hw_bcd(n), fp16.digits(n))


if __name__ == "__main__":
    unittest.main()
