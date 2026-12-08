#!/usr/bin/env python3
"""CALC-8 assembler.

Usage:
    python3 tools/asm.py programs/calc_int.asm -o rom/calc_int.txt [-l build/calc_int.lst]

Source syntax
    ; comment                       (everything after ';' is ignored)
    label:  MNEMONIC operands       (a label may stand alone on its line)
    .org   expr                     set the location counter (word address)
    .equ   NAME, expr               define a constant
    .db    expr, expr, ...          one ROM word per value (low 8 bits used)
    .dw    expr, expr, ...          one ROM word per value (16 bits)
    .include "file.asm"             textual include, path relative to the including file

Operands
    registers  R0..R7
    immediate  #expr   (the '#' is optional)
    memory     [expr]
    expr       numbers 12, 0x1F, 0b1010, 'c'; symbols; + - * & | << >> ~ and parentheses

Output
    Logisim-evolution ROM image ("v2.0 raw" followed by hex words) and an optional listing
    with address, hex word and source line.
"""
import argparse
import ast
import os
import sys

ROM_WORDS = 1024  # ROM is 1024 x 16
CODE_LIMIT = 256  # PC is 8 bits: only words 0..255 can be executed

REG3 = ("ADD", "SUB", "AND", "OR", "XOR", "MUL")
ALU_OPC = {"ADD": 0x4, "SUB": 0x5, "AND": 0x6, "OR": 0x7, "XOR": 0x8, "MUL": 0xA}
UNARY_F = {"NOT": 0, "SHL": 1, "SHR": 2, "MOV": 3}
BRANCH_C = {"BEQ": 0, "BNE": 1, "BLT": 2, "BGE": 3, "BGT": 4}
# FPU operations (F 0 5 op): FA <- FA op FB for 0..3, flags only for FCMP,
# ITOF: FB <- float(FB.lo), FMOV: FB <- FA
FOPS = {"FADD": 0, "FSUB": 1, "FMUL": 2, "FDIV": 3, "FCMP": 4, "ITOF": 5, "FMOV": 6}
NOARG = {
    "NOP": 0x0000,
    "RET": 0xE100,
    "RETI": 0xE200,
    "EI": 0xE500,
    "DI": 0xE600,
    "WAIT": 0xF0FE,
    "HALT": 0xF0FF,
}


class AsmError(Exception):
    pass


class Line:
    def __init__(self, fname, lineno, text):
        self.fname = fname
        self.lineno = lineno
        self.text = text

    def where(self):
        return f"{os.path.basename(self.fname)}:{self.lineno}"


def read_source(path, seen=None):
    """Read a file, expanding .include directives. Returns a list of Line."""
    seen = seen or []
    if os.path.abspath(path) in seen:
        raise AsmError(f"recursive include of {path}")
    seen = seen + [os.path.abspath(path)]
    out = []
    with open(path) as f:
        for n, text in enumerate(f, 1):
            body = strip_comment(text).strip()
            if body.lower().startswith(".include"):
                arg = body[len(".include"):].strip().strip('"').strip("'")
                inc = os.path.join(os.path.dirname(path), arg)
                out.extend(read_source(inc, seen))
            else:
                out.append(Line(path, n, text.rstrip("\n")))
    return out


def strip_comment(text):
    # ';' starts a comment unless it is inside a character literal like ';'
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'" and i + 2 < len(text) and text[i + 2] == "'":
            out.append(text[i:i + 3])
            i += 3
            continue
        if ch == ";":
            break
        out.append(ch)
        i += 1
    return "".join(out)


def split_operands(s):
    parts, depth, cur = [], 0, ""
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "'" and i + 2 < len(s) and s[i + 2] == "'":
            cur += s[i:i + 3]
            i += 3
            continue
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
        i += 1
    if cur.strip():
        parts.append(cur.strip())
    return parts


_ALLOWED_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.FloorDiv: lambda a, b: a // b,
    ast.Mod: lambda a, b: a % b,
    ast.BitAnd: lambda a, b: a & b,
    ast.BitOr: lambda a, b: a | b,
    ast.BitXor: lambda a, b: a ^ b,
    ast.LShift: lambda a, b: a << b,
    ast.RShift: lambda a, b: a >> b,
}


def eval_expr(text, symbols, line, allow_undefined=False):
    """Evaluate an integer expression. Returns None if a symbol is undefined and allowed."""
    src = text.strip()
    # character literals 'c' -> their code
    out, i = "", 0
    while i < len(src):
        if src[i] == "'" and i + 2 < len(src) and src[i + 2] == "'":
            out += str(ord(src[i + 1]))
            i += 3
        else:
            out += src[i]
            i += 1
    src = out.replace("/", "//")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError:
        raise AsmError(f"{line.where()}: bad expression '{text}'")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return node.value
        if isinstance(node, ast.Name):
            key = node.id.upper()
            if key in symbols:
                return symbols[key]
            if allow_undefined:
                raise KeyError(key)
            raise AsmError(f"{line.where()}: undefined symbol '{node.id}'")
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_BINOPS:
            return _ALLOWED_BINOPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -ev(node.operand)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Invert):
            return ~ev(node.operand)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.UAdd):
            return ev(node.operand)
        raise AsmError(f"{line.where()}: unsupported expression '{text}'")

    try:
        return ev(tree)
    except KeyError:
        return None


def parse_reg(tok, line):
    t = tok.strip().upper()
    if len(t) == 2 and t[0] == "R" and t[1] in "01234567":
        return int(t[1])
    raise AsmError(f"{line.where()}: expected register R0..R7, got '{tok}'")


def is_reg(tok):
    t = tok.strip().upper()
    return len(t) == 2 and t[0] == "R" and t[1] in "01234567"


class Assembler:
    def __init__(self):
        self.symbols = {}
        self.words = {}  # addr -> (word, Line)
        self.listing = []  # (addr or None, word or None, Line)

    # ------------------------------------------------------------ parsing helpers
    def split_label(self, body, line):
        labels = []
        while True:
            s = body.lstrip()
            if ":" not in s:
                break
            head, rest = s.split(":", 1)
            if head and all(c.isalnum() or c == "_" for c in head) and not head[0].isdigit():
                labels.append(head)
                body = rest
            else:
                break
        return labels, body.strip()

    def statement_size(self, mnem, ops):
        if mnem in (".DB", ".DW"):
            return len(ops)
        return 1

    # ------------------------------------------------------------ two passes
    def assemble(self, lines):
        # pass 1: symbol table
        pc = 0
        for line in lines:
            body = strip_comment(line.text).strip()
            if not body:
                continue
            labels, body = self.split_label(body, line)
            for lab in labels:
                key = lab.upper()
                if key in self.symbols:
                    raise AsmError(f"{line.where()}: duplicate label '{lab}'")
                self.symbols[key] = pc
            if not body:
                continue
            mnem, ops = self.split_statement(body)
            if mnem == ".ORG":
                v = eval_expr(ops[0], self.symbols, line)
                pc = v
            elif mnem == ".EQU":
                if len(ops) != 2:
                    raise AsmError(f"{line.where()}: .equ NAME, value")
                name = ops[0].strip().upper()
                if name in self.symbols:
                    raise AsmError(f"{line.where()}: duplicate symbol '{ops[0]}'")
                v = eval_expr(ops[1], self.symbols, line)
                self.symbols[name] = v
            else:
                pc += self.statement_size(mnem, ops)
        # pass 2: code
        pc = 0
        for line in lines:
            body = strip_comment(line.text).strip()
            if not body:
                self.listing.append((None, None, line))
                continue
            labels, body = self.split_label(body, line)
            if not body:
                self.listing.append((pc, None, line))
                continue
            mnem, ops = self.split_statement(body)
            if mnem == ".ORG":
                pc = eval_expr(ops[0], self.symbols, line)
                if not 0 <= pc < ROM_WORDS:
                    raise AsmError(f"{line.where()}: .org out of range")
                self.listing.append((pc, None, line))
                continue
            if mnem == ".EQU":
                self.listing.append((None, None, line))
                continue
            if mnem in (".DB", ".DW"):
                first = True
                for op in ops:
                    v = eval_expr(op, self.symbols, line)
                    if mnem == ".DB":
                        if not -128 <= v <= 255:
                            raise AsmError(f"{line.where()}: .db value {v} out of range")
                        v &= 0xFF
                    else:
                        if not -32768 <= v <= 0xFFFF:
                            raise AsmError(f"{line.where()}: .dw value {v} out of range")
                        v &= 0xFFFF
                    self.emit(pc, v, line)
                    self.listing.append((pc, v, line if first else None))
                    first = False
                    pc += 1
                continue
            word = self.encode(mnem, ops, line)
            if pc >= CODE_LIMIT:
                raise AsmError(f"{line.where()}: instruction at 0x{pc:03x} is beyond the 8-bit PC range")
            self.emit(pc, word, line)
            self.listing.append((pc, word, line))
            pc += 1
        return self

    def split_statement(self, body):
        parts = body.split(None, 1)
        mnem = parts[0].upper()
        ops = split_operands(parts[1]) if len(parts) > 1 else []
        return mnem, ops

    def emit(self, addr, word, line):
        if not 0 <= addr < ROM_WORDS:
            raise AsmError(f"{line.where()}: address 0x{addr:x} outside ROM")
        if addr in self.words:
            other = self.words[addr][1]
            raise AsmError(f"{line.where()}: address 0x{addr:02x} already used by {other.where()}")
        self.words[addr] = (word, line)

    # ------------------------------------------------------------ encoding
    def value(self, tok, line, bits=8, what="value"):
        t = tok.strip()
        if t.startswith("#"):
            t = t[1:]
        v = eval_expr(t, self.symbols, line)
        lo = -(1 << (bits - 1))
        hi = (1 << bits) - 1
        if not lo <= v <= hi:
            raise AsmError(f"{line.where()}: {what} {v} does not fit in {bits} bits")
        return v & ((1 << bits) - 1)

    def address(self, tok, line):
        t = tok.strip()
        if t.startswith("[") and t.endswith("]"):
            t = t[1:-1]
        v = eval_expr(t, self.symbols, line)
        if not 0 <= v <= 0xFF:
            raise AsmError(f"{line.where()}: address {v} does not fit in 8 bits")
        return v

    def mem(self, tok, line):
        t = tok.strip()
        if not (t.startswith("[") and t.endswith("]")):
            raise AsmError(f"{line.where()}: expected [address], got '{tok}'")
        return self.address(t, line)

    def need(self, ops, n, line, mnem):
        if len(ops) != n:
            raise AsmError(f"{line.where()}: {mnem} takes {n} operand(s), got {len(ops)}")

    def encode(self, m, ops, line):
        if m in NOARG:
            self.need(ops, 0, line, m)
            return NOARG[m]
        if m == "LDI":
            self.need(ops, 2, line, m)
            return 0x1000 | parse_reg(ops[0], line) << 8 | self.value(ops[1], line)
        if m == "LD":
            self.need(ops, 2, line, m)
            return 0x2000 | parse_reg(ops[0], line) << 8 | self.mem(ops[1], line)
        if m == "ST":
            self.need(ops, 2, line, m)
            return 0x3000 | parse_reg(ops[0], line) << 8 | self.mem(ops[1], line)
        if m in REG3:
            self.need(ops, 3, line, m)
            d, a, b = (parse_reg(o, line) for o in ops)
            return ALU_OPC[m] << 12 | d << 8 | a << 4 | b
        if m in UNARY_F:
            self.need(ops, 2, line, m)
            d, a = (parse_reg(o, line) for o in ops)
            return 0x9000 | d << 8 | a << 4 | UNARY_F[m]
        if m == "CMP":
            self.need(ops, 2, line, m)
            a, b = (parse_reg(o, line) for o in ops)
            return 0xB000 | a << 4 | b
        if m == "JMP":
            self.need(ops, 1, line, m)
            return 0xC000 | self.address(ops[0], line)
        if m in BRANCH_C:
            self.need(ops, 1, line, m)
            return 0xD000 | BRANCH_C[m] << 8 | self.address(ops[0], line)
        if m == "CALL":
            self.need(ops, 1, line, m)
            return 0xE000 | self.address(ops[0], line)
        if m == "PUSH":
            self.need(ops, 1, line, m)
            return 0xE300 | parse_reg(ops[0], line) << 4
        if m == "POP":
            self.need(ops, 1, line, m)
            return 0xE400 | parse_reg(ops[0], line) << 4
        if m == "INT":
            self.need(ops, 1, line, m)
            return 0xE700 | self.address(ops[0], line)
        if m == "IN":
            self.need(ops, 1, line, m)
            return 0xF000 | parse_reg(ops[0], line) << 8
        if m == "STAT":
            self.need(ops, 1, line, m)
            return 0xF020 | parse_reg(ops[0], line) << 8
        if m == "OUT":
            self.need(ops, 2, line, m)
            p = self.value(ops[0], line, bits=4, what="port")
            if p > 9:
                raise AsmError(f"{line.where()}: port must be 0..9")
            return 0xF010 | parse_reg(ops[1], line) << 8 | p
        if m == "FLD":       # FLD x, Rs   x = 0 FA.lo, 1 FA.hi, 2 FB.lo, 3 FB.hi
            self.need(ops, 2, line, m)
            x = self.value(ops[0], line, bits=2, what="FPU byte")
            if x > 3:
                raise AsmError(f"{line.where()}: FLD byte must be 0..3")
            return 0xF030 | parse_reg(ops[1], line) << 8 | x
        if m == "FRD":       # FRD Rd, x   x = 0 FA.lo, 1 FA.hi, 2..6 decimal digit 0..4
            self.need(ops, 2, line, m)
            x = self.value(ops[1], line, bits=3, what="FPU read select")
            if x > 6:
                raise AsmError(f"{line.where()}: FRD select must be 0..6")
            return 0xF040 | parse_reg(ops[0], line) << 8 | x
        if m in FOPS:
            self.need(ops, 0, line, m)
            return 0xF050 | FOPS[m]
        raise AsmError(f"{line.where()}: unknown mnemonic '{m}'")

    # ------------------------------------------------------------ output
    def image(self, size=None):
        top = max(self.words) + 1 if self.words else 1
        size = size or top
        mem = [0] * size
        for a, (w, _) in self.words.items():
            mem[a] = w
        return mem

    def rom_text(self):
        mem = self.image()
        lines = ["v2.0 raw"]
        for i in range(0, len(mem), 8):
            lines.append(" ".join(f"{w:04x}" for w in mem[i:i + 8]))
        return "\n".join(lines) + "\n"

    def listing_text(self):
        out = []
        for addr, word, line in self.listing:
            a = f"{addr:03x}" if addr is not None else "   "
            w = f"{word:04x}" if word is not None else "    "
            src = line.text if line is not None else ""
            out.append(f"{a}  {w}  {src}")
        out.append("")
        out.append("symbols:")
        for k in sorted(self.symbols, key=lambda k: (self.symbols[k], k)):
            out.append(f"  {k:<16} 0x{self.symbols[k]:02x}")
        return "\n".join(out) + "\n"


def assemble_file(path):
    return Assembler().assemble(read_source(path))


def assemble_text(text, name="<string>"):
    lines = [Line(name, n, t) for n, t in enumerate(text.splitlines(), 1)]
    return Assembler().assemble(lines)


def load_rom_image(path):
    """Read a 'v2.0 raw' image back into a list of ints (supports N*value run-length)."""
    words = []
    with open(path) as f:
        first = f.readline().strip()
        if first != "v2.0 raw":
            raise ValueError(f"{path}: not a v2.0 raw image")
        for tok in f.read().split():
            if "*" in tok:
                n, v = tok.split("*")
                words.extend([int(v, 16)] * int(n))
            else:
                words.append(int(tok, 16))
    return words


def main(argv=None):
    ap = argparse.ArgumentParser(description="CALC-8 assembler")
    ap.add_argument("source")
    ap.add_argument("-o", "--output", help="ROM image (v2.0 raw)")
    ap.add_argument("-l", "--listing", help="listing file")
    args = ap.parse_args(argv)
    try:
        asm = assemble_file(args.source)
    except AsmError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    out = args.output or os.path.splitext(args.source)[0] + ".txt"
    with open(out, "w") as f:
        f.write(asm.rom_text())
    if args.listing:
        with open(args.listing, "w") as f:
            f.write(asm.listing_text())
    used = len(asm.words)
    print(f"{args.source}: {used} words, highest address 0x{max(asm.words):02x} -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
