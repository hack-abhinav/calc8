"""Unit tests for tools/sim.py (the golden model)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import asm  # noqa: E402
import sim  # noqa: E402


def cpu_for(src):
    return sim.CPU(asm.assemble_text(src).image())


def run(src, cycles=200, keys=None):
    c = cpu_for(src)
    keys = keys or {}
    for _ in range(cycles):
        c.step(keys.get(c.cycle))
        if c.halted:
            break
    return c


class Basic(unittest.TestCase):
    def test_ldi_ld_st_mov(self):
        c = run("LDI R1,#42\nST R1,[0x10]\nLD R2,[0x10]\nMOV R3,R2\nHALT")
        self.assertEqual((c.R[1], c.R[2], c.R[3], c.ram[0x10]), (42, 42, 42, 42))

    def test_one_instruction_per_cycle(self):
        c = run("NOP\nNOP\nNOP\nHALT")
        self.assertEqual(c.cycle, 4)
        self.assertEqual(c.busy, 4)

    def test_halt_stops(self):
        c = cpu_for("HALT\nLDI R1,#1")
        for _ in range(10):
            c.step()
        self.assertEqual(c.R[1], 0)
        self.assertEqual(c.busy, 1)
        self.assertEqual(c.pc, 1)


class ALU(unittest.TestCase):
    def alu(self, op, a, b):
        c = cpu_for(f"LDI R1,#{a}\nLDI R2,#{b}\n{op}\nHALT")
        for _ in range(4):
            c.step()
        return c

    def test_add_carry_zero(self):
        c = self.alu("ADD R3,R1,R2", 200, 100)
        self.assertEqual((c.R[3], c.C, c.Z), (44, 1, 0))
        c = self.alu("ADD R3,R1,R2", 128, 128)
        self.assertEqual((c.R[3], c.C, c.Z), (0, 1, 1))

    def test_sub_borrow(self):
        c = self.alu("SUB R3,R1,R2", 5, 9)
        self.assertEqual((c.R[3], c.C), (252, 1))
        c = self.alu("SUB R3,R1,R2", 9, 9)
        self.assertEqual((c.R[3], c.C, c.Z), (0, 0, 1))

    def test_logic_clears_c(self):
        c = self.alu("AND R3,R1,R2", 0xF0, 0x0F)
        self.assertEqual((c.R[3], c.Z, c.C), (0, 1, 0))
        self.assertEqual(self.alu("OR R3,R1,R2", 0xF0, 0x0F).R[3], 0xFF)
        self.assertEqual(self.alu("XOR R3,R1,R2", 0xFF, 0x0F).R[3], 0xF0)

    def test_unary(self):
        self.assertEqual(self.alu("NOT R3,R1", 0x0F, 0).R[3], 0xF0)
        c = self.alu("SHL R3,R1", 0x81, 0)
        self.assertEqual((c.R[3], c.C), (0x02, 1))
        c = self.alu("SHR R3,R1", 0x81, 0)
        self.assertEqual((c.R[3], c.C), (0x40, 1))
        c = self.alu("MOV R3,R1", 0, 0)
        self.assertEqual((c.R[3], c.Z), (0, 1))

    def test_mul(self):
        c = self.alu("MUL R3,R1,R2", 12, 9)
        self.assertEqual((c.R[3], c.C), (108, 0))
        c = self.alu("MUL R3,R1,R2", 16, 16)
        self.assertEqual((c.R[3], c.C, c.Z), (0, 1, 1))

    def test_cmp(self):
        for a, b, zcg in [(37, 52, (0, 1, 0)), (52, 37, (0, 0, 1)), (44, 44, (1, 0, 0))]:
            c = self.alu("CMP R1,R2", a, b)
            self.assertEqual((c.Z, c.C, c.G), zcg)
            self.assertEqual(c.R[0], 0)

    def test_exhaustive_against_python(self):
        c = sim.CPU([0])
        for a in range(256):
            for b in range(256):
                c.R[1], c.R[2] = a, b
                c.alu(0xA, 3, a, b, 0)
                self.assertEqual((c.R[3], c.C), ((a * b) & 255, int(a * b > 255)))
                c.alu(0x4, 3, a, b, 0)
                self.assertEqual((c.R[3], c.C), ((a + b) & 255, (a + b) >> 8))
                c.alu(0x5, 3, a, b, 0)
                self.assertEqual((c.R[3], c.C), ((a - b) & 255, int(a < b)))
                c.alu(0xB, 3, a, b, 0)
                self.assertEqual((c.Z, c.C, c.G), (int(a == b), int(a < b), int(a > b)))


class Control(unittest.TestCase):
    def test_branches(self):
        # (setup a, b, branch, taken?)
        cases = [(1, 1, "BEQ", 1), (1, 2, "BEQ", 0), (1, 2, "BNE", 1), (1, 1, "BNE", 0),
                 (1, 2, "BLT", 1), (2, 1, "BLT", 0), (2, 1, "BGE", 1), (1, 1, "BGE", 1),
                 (1, 2, "BGE", 0), (2, 1, "BGT", 1), (1, 1, "BGT", 0)]
        for a, b, br, taken in cases:
            with self.subTest(a=a, b=b, br=br):
                c = run(f"LDI R1,#{a}\nLDI R2,#{b}\nCMP R1,R2\n{br} yes\nLDI R3,#1\nHALT\n"
                        f"yes: LDI R3,#2\nHALT")
                self.assertEqual(c.R[3], 2 if taken else 1)

    def test_call_ret_stack(self):
        c = cpu_for("CALL f\nHALT\nf: LDI R1,#7\nRET")
        c.step()  # CALL
        self.assertEqual((c.pc, c.sp, c.ram[0xFF]), (2, 0xFE, 1))
        c.step()
        c.step()  # RET
        self.assertEqual((c.pc, c.sp), (1, 0xFF))

    def test_push_pop(self):
        c = run("LDI R1,#11\nLDI R2,#22\nPUSH R1\nPUSH R2\nPOP R3\nPOP R4\nHALT")
        self.assertEqual((c.R[3], c.R[4], c.sp, c.ram[0xFF], c.ram[0xFE]), (22, 11, 0xFF, 11, 22))

    def test_nested_calls(self):
        c = run("CALL a\nHALT\na: CALL b\nRET\nb: LDI R1,#3\nRET")
        self.assertEqual((c.R[1], c.sp, c.pc), (3, 0xFF, 2))


class IO(unittest.TestCase):
    def test_out_ports(self):
        c = run("LDI R1,#9\nOUT 0,R1\nOUT 6,R1\nOUT 9,R1\nHALT")
        self.assertEqual((c.ports[0], c.ports[6], c.ports[9]), (9, 9, 9))

    def test_result_display(self):
        """Five result digits (ports 8 7 0 1 2), leading zeros blanked, decimal point
        from port 9; a zero left of the point and the last digit stay lit."""
        ports = [0] * 10
        for p, v in zip(sim.RESULT_PORTS, (0, 0, 3, 7, 5)):
            ports[p] = v
        self.assertEqual("".join(c for c, _ in sim.result_digits(ports)), "  375")
        ports[9] = 8 | 2
        self.assertEqual([dp for _, dp in sim.result_digits(ports)], [0, 0, 1, 0, 0])
        ports[0] = 0                         # 0.75: the digit with the point is not blanked
        self.assertEqual("".join(c for c, _ in sim.result_digits(ports)), "  075")
        ports[0], ports[9] = 0x80, 0         # bit 7 blanks a digit
        self.assertEqual("".join(c for c, _ in sim.result_digits(ports)), "   75")

    def test_key_visible_in_same_cycle_and_in_clears(self):
        # key arrives in cycle 2; STAT in cycle 2 sees it; IN in cycle 3 reads it and clears
        c = run("NOP\nNOP\nSTAT R1\nIN R2\nSTAT R3\nHALT", keys={2: 7})
        self.assertEqual((c.R[1], c.R[2], c.R[3], c.kr), (1, 7, 0, 0))

    def test_polling_loop(self):
        src = "loop: STAT R0\nLDI R1,#1\nAND R0,R0,R1\nBEQ loop\nIN R2\nHALT"
        c = run(src, cycles=500, keys={100: 5})
        self.assertEqual(c.R[2], 5)
        self.assertEqual(c.busy, c.cycle)  # polling never stalls

    def test_interrupt_and_reti(self):
        src = """
              EI
        loop: JMP loop
              .org 0xF0
        isr:  IN R1
              RETI
        """
        c = cpu_for(src)
        for _ in range(10):
            c.step(9 if c.cycle == 5 else None)
        # key arrives in cycle 5, interrupt taken at the fetch of cycle 6
        self.assertEqual(c.int_count, 1)
        self.assertEqual(c.R[1], 9)
        self.assertEqual((c.ie, c.sp, c.pc), (1, 0xFF, 1))
        self.assertEqual(c.ram[0xFF], 1)  # pushed PC = interrupted instruction

    def test_int_cycle_details(self):
        c = cpu_for("EI\nloop: JMP loop\n.org 0xF0\nisr: RETI")
        for _ in range(6):
            c.step(9 if c.cycle == 5 else None)
        c.step()  # cycle 6: INT
        self.assertEqual(c.ir, sim.INT_WORD)
        self.assertEqual((c.pc, c.ie, c.sp), (0xF0, 0, 0xFE))

    def test_wait_stops_busy_and_wakes(self):
        src = """
        loop: WAIT
              LDI R3,#1
              HALT
              .org 0xF0
        isr:  IN R1
              RETI
        """
        c = cpu_for(src)
        for _ in range(100):
            c.step(4 if c.cycle == 50 else None)
            if c.cycle == 40:
                busy40 = c.busy
            if c.halted:
                break
        self.assertEqual(busy40, 1)          # only WAIT executed so far
        self.assertEqual((c.R[1], c.R[3]), (4, 1))
        self.assertEqual(c.busy, 6)          # WAIT, INT, IN, RETI, LDI, HALT

    def test_wait_with_pending_key(self):
        # key already pending when WAIT executes: interrupt is taken at once
        c = cpu_for("NOP\nNOP\nWAIT\nLDI R3,#1\nHALT\n.org 0xF0\nIN R1\nRETI")
        for _ in range(20):
            c.step(6 if c.cycle == 0 else None)
            if c.halted:
                break
        self.assertEqual((c.R[1], c.R[3]), (6, 1))


class FPU(unittest.TestCase):
    """FLD / FRD / FOP (the floating-point unit, IEEE half precision)."""
    LOAD = "LDI R0,#{lo}\nFLD {x},R0\nLDI R0,#{hi}\nFLD {y},R0\n"

    def fpu(self, a, b, body):
        src = (self.LOAD.format(lo=a & 0xFF, hi=a >> 8, x=0, y=1) +
               self.LOAD.format(lo=b & 0xFF, hi=b >> 8, x=2, y=3) + body + "\nHALT")
        return run(src)

    def test_fld_frd_bytes(self):
        c = self.fpu(0x1234, 0xABCD, "FRD R1,0\nFRD R2,1")
        self.assertEqual((c.fa, c.fb, c.R[1], c.R[2]), (0x1234, 0xABCD, 0x34, 0x12))

    def test_arithmetic_and_flags(self):
        one, two, three = 0x3C00, 0x4000, 0x4200
        c = self.fpu(one, two, "FADD")
        self.assertEqual((c.fa, c.fb, c.Z, c.C, c.G), (three, two, 0, 0, 0))
        c = self.fpu(two, two, "FSUB")
        self.assertEqual((c.fa, c.Z, c.C), (0, 1, 0))
        c = self.fpu(three, two, "FMUL")
        self.assertEqual(c.fa, 0x4600)                       # 6.0
        c = self.fpu(one, three, "FDIV")
        self.assertEqual(c.fa, 0x3555)                       # 0.33325
        c = self.fpu(one, 0, "FDIV")
        self.assertEqual((c.fa, c.Z, c.C), (0x7C00, 0, 1))   # divide by zero: inf, C
        c = self.fpu(0x7BFF, 0x7BFF, "FADD")
        self.assertEqual((c.fa, c.C), (0x7C00, 1))           # overflow

    def test_compare(self):
        for a, b, flags in ((0x3C00, 0x4000, (0, 1, 0)), (0x4000, 0x3C00, (0, 0, 1)),
                            (0x8000, 0x0000, (1, 0, 0)), (0xC000, 0x3C00, (0, 1, 0)),
                            (0x7E00, 0x3C00, (0, 0, 0))):
            c = self.fpu(a, b, "FCMP")
            self.assertEqual((c.Z, c.C, c.G), flags, f"{a:04x} {b:04x}")
            self.assertEqual((c.fa, c.fb), (a, b))           # FCMP changes no register

    def test_itof_fmov(self):
        c = self.fpu(0x4200, 200, "ITOF")
        self.assertEqual(c.fb, 0x5A40)                       # 200.0
        c = self.fpu(0x4200, 0, "FMOV")
        self.assertEqual(c.fb, 0x4200)

    def test_frd_digits(self):
        # 3.75 with k = 2 digits after the point: 375 -> digits 5 7 3 0 0
        c = self.fpu(0x4380, 2, "\n".join(f"FRD R{i + 1},{i + 2}" for i in range(5)))
        self.assertEqual(c.R[1:6], [5, 7, 3, 0, 0])
        # 1/3 with k = 3: round(333.25) = 333
        c = self.fpu(0x3555, 3, "FRD R1,2\nFRD R2,3\nFRD R3,4\nFRD R4,5")
        self.assertEqual(c.R[1:5], [3, 3, 3, 0])


class KeyRom(unittest.TestCase):
    def test_key_rom_image(self):
        img = sim.key_rom_image({3: 0xC})
        vals = img.split()[2:]
        self.assertEqual(int(vals[4], 16), 0x2C)  # cycle 3 -> address 4, strobe = bit 5
        self.assertEqual(sum(int(v, 16) for v in vals), 0x2C)
        self.assertEqual(sim.key_rom_image({0: 0x10}).split()[3], "30")   # '.' = code 16


if __name__ == "__main__":
    unittest.main()
