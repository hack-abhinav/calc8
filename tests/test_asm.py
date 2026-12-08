"""Unit tests for tools/asm.py"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import asm  # noqa: E402


def words(src):
    a = asm.assemble_text(src)
    return a.image()


class Encoding(unittest.TestCase):
    CASES = [
        ("NOP", 0x0000),
        ("LDI R3, #0x7f", 0x137F),
        ("LDI R0, 255", 0x10FF),
        ("LDI R1, #-1", 0x11FF),
        ("LD R2, [0x40]", 0x2240),
        ("ST R7, [3]", 0x3703),
        ("ADD R1, R2, R3", 0x4123),
        ("SUB R4, R5, R6", 0x5456),
        ("AND R0, R1, R2", 0x6012),
        ("OR R0, R1, R2", 0x7012),
        ("XOR R7, R7, R7", 0x8777),
        ("NOT R1, R2", 0x9120),
        ("SHL R1, R2", 0x9121),
        ("SHR R1, R2", 0x9122),
        ("MOV R1, R2", 0x9123),
        ("MUL R3, R4, R5", 0xA345),
        ("CMP R4, R5", 0xB045),
        ("JMP 0x12", 0xC012),
        ("BEQ 0x20", 0xD020),
        ("BNE 0x20", 0xD120),
        ("BLT 0x20", 0xD220),
        ("BGE 0x20", 0xD320),
        ("BGT 0x20", 0xD420),
        ("CALL 0x33", 0xE033),
        ("RET", 0xE100),
        ("RETI", 0xE200),
        ("PUSH R5", 0xE350),
        ("POP R6", 0xE460),
        ("EI", 0xE500),
        ("DI", 0xE600),
        ("INT 0xF0", 0xE7F0),
        ("IN R2", 0xF200),
        ("OUT 5, R3", 0xF315),
        ("STAT R4", 0xF420),
        ("OUT 9, R3", 0xF319),
        ("FLD 3, R2", 0xF233),
        ("FRD R1, 6", 0xF146),
        ("FADD", 0xF050),
        ("FSUB", 0xF051),
        ("FMUL", 0xF052),
        ("FDIV", 0xF053),
        ("FCMP", 0xF054),
        ("ITOF", 0xF055),
        ("FMOV", 0xF056),
        ("WAIT", 0xF0FE),
        ("HALT", 0xF0FF),
    ]

    def test_every_mnemonic(self):
        for src, want in self.CASES:
            with self.subTest(src=src):
                self.assertEqual(words(src)[0], want)

    def test_case_insensitive(self):
        self.assertEqual(words("ldi r3, #1")[0], 0x1301)


class Syntax(unittest.TestCase):
    def test_labels_forward_and_backward(self):
        w = words("""
        top:  JMP end     ; forward
              NOP
        end:  JMP top     ; backward
        """)
        self.assertEqual(w, [0xC002, 0x0000, 0xC000])

    def test_equ_org_expressions(self):
        w = words("""
              .equ BASE, 0x10
              .equ TWO, 1+1
              .org 4
              LDI R1, #BASE*TWO + 1
              LDI R2, #'A'
              LDI R3, #(1 << 7) | 1
        """)
        self.assertEqual(w[:4], [0, 0, 0, 0])
        self.assertEqual(w[4:], [0x1121, 0x1241, 0x1381])

    def test_db_dw(self):
        w = words(".org 2\n.db 1, 2, 0xFF\n.dw 0x1234")
        self.assertEqual(w, [0, 0, 1, 2, 0xFF, 0x1234])

    def test_label_on_own_line_and_semicolon_in_char(self):
        w = words("here:\n  LDI R0, #';'  ; comment\n  JMP here")
        self.assertEqual(w, [0x103B, 0xC000])

    def test_include(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "inc.asm"), "w") as f:
                f.write("sub: RET\n")
            with open(os.path.join(d, "main.asm"), "w") as f:
                f.write("CALL sub\n.include \"inc.asm\"\n")
            a = asm.assemble_file(os.path.join(d, "main.asm"))
            self.assertEqual(a.image(), [0xE001, 0xE100])


class Errors(unittest.TestCase):
    BAD = [
        "FOO R1",
        "LDI R8, #1",
        "LDI R1, #256",
        "LDI R1, #-129",
        "ADD R1, R2",
        "JMP nowhere",
        "LD R1, 5",
        "OUT 10, R1",
        "FLD 4, R1",
        "FRD R1, 7",
        "FADD R1",
        "x: NOP\nx: NOP",
        ".org 0x100\nNOP",
        ".org 3\nNOP\n.org 3\nNOP",
    ]

    def test_errors(self):
        for src in self.BAD:
            with self.subTest(src=src):
                with self.assertRaises(asm.AsmError):
                    asm.assemble_text(src)


class Output(unittest.TestCase):
    def test_rom_image_roundtrip_and_listing(self):
        a = asm.assemble_text("start: LDI R1, #5\n  OUT 0, R1\n  HALT\n")
        text = a.rom_text()
        self.assertTrue(text.startswith("v2.0 raw\n"))
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
            f.write(text)
        try:
            self.assertEqual(asm.load_rom_image(f.name), [0x1105, 0xF110, 0xF0FF])
        finally:
            os.unlink(f.name)
        lst = a.listing_text()
        self.assertIn("000  1105", lst)
        self.assertIn("002  f0ff", lst)
        self.assertIn("START", lst)

    def test_real_programs_assemble(self):
        root = os.path.join(os.path.dirname(__file__), "..", "programs")
        for name in ("calc_int.asm", "calc_poll.asm"):
            a = asm.assemble_file(os.path.join(root, name))
            self.assertLess(max(a.words), 256)
        a = asm.assemble_file(os.path.join(root, "calc_int.asm"))
        self.assertEqual(a.symbols["ISR"], 0xF0)


if __name__ == "__main__":
    unittest.main()
