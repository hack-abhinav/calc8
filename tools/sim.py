#!/usr/bin/env python3
"""CALC-8 cycle-accurate reference model (the golden model).

One clock cycle = one instruction slot:
  rising edge  (fetch):   IR <- INT word if an interrupt is taken,
                          else NOP + STALL if the CPU is halted or WAITing,
                          else ROM[PC]
  high phase:             a scripted key press may arrive (sets KEYCODE and key-ready)
  falling edge (execute): if not STALL, execute IR: register file, flags, RAM, SP, PC,
                          ports and the BUSY counter are all written here.

Usage:
  python3 tools/sim.py rom/calc_int.txt --keys "1 2 * 9 =" [--trace] [--cycles N]
  python3 tools/sim.py rom/calc_fp.txt --keys "2 . 5 + 1 . 2 5 ="
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm import load_rom_image  # noqa: E402
import fp16  # noqa: E402

INT_WORD = 0xE7F0
# ports 0..9: 0..2 result hundreds/tens/ones, 3..4 remainder tens/ones, 5 status lamps,
# 6 remainder hundreds, 7..8 result thousands/ten-thousands, 9 decimal point (bit 3 = on,
# bits 2..0 = the digit it follows). Ports 6..9 are additions to the spec.
NPORTS = 10
RESULT_PORTS = (8, 7, 0, 1, 2)   # result digits, most significant first (positions 4..0)
DP_PORT = 9

KEYNAMES = {str(i): i for i in range(10)}
KEYNAMES.update({"+": 0xA, "-": 0xB, "*": 0xC, "x": 0xC, "/": 0xD, "=": 0xE, "C": 0xF,
                 "A": 0xA, "B": 0xB, "D": 0xD, "E": 0xE, "F": 0xF, ".": 0x10})

TRACE_COLUMNS = (["PC", "IR", "R0", "R1", "R2", "R3", "R4", "R5", "R6", "R7", "FZ", "FC", "FG",
                  "SP", "IE", "SLEEP", "KR"] + [f"P{i}" for i in range(NPORTS)] +
                 ["BUSY", "HALTED", "FA", "FB"])


class CPU:
    def __init__(self, rom):
        self.rom = list(rom) + [0] * (1024 - len(rom))
        self.ram = [0] * 256
        self.R = [0] * 8
        self.Z = self.C = self.G = 0
        self.pc = 0
        self.sp = 0xFF
        self.ie = 0
        self.sleep = 0
        self.halted = 0
        self.kr = 0
        self.keycode = 0
        self.ports = [0] * NPORTS
        self.fa = 0      # FPU registers (IEEE half precision)
        self.fb = 0
        self.busy = 0
        self.ir = 0
        self.stall = 0
        self.cycle = 0
        self.int_count = 0

    # ------------------------------------------------------------------ one clock cycle
    def step(self, key=None):
        # rising edge: fetch
        intreq = self.kr and self.ie
        take_int = intreq and not self.halted
        self.stall = 1 if (self.halted or (self.sleep and not intreq)) else 0
        if take_int:
            self.ir = INT_WORD
            self.int_count += 1
        elif self.stall:
            self.ir = 0x0000
        else:
            self.ir = self.rom[self.pc & 0xFF]
        # high phase: key press from the keypad / key script
        if key is not None:
            self.keycode = key & 0x1F
            self.kr = 1
        # falling edge: execute
        if not self.stall:
            self.execute(self.ir)
            self.busy = (self.busy + 1) & 0xFFFF
        self.cycle += 1

    def push(self, v):
        self.ram[self.sp] = v & 0xFF
        self.sp = (self.sp - 1) & 0xFF

    def pop(self):
        self.sp = (self.sp + 1) & 0xFF
        return self.ram[self.sp]

    def execute(self, ir):
        op = ir >> 12
        n2 = (ir >> 8) & 0xF
        n1 = (ir >> 4) & 0xF
        n0 = ir & 0xF
        d, a, b = n2 & 7, n1 & 7, n0 & 7
        imm = ir & 0xFF
        R = self.R
        next_pc = (self.pc + 1) & 0xFF
        if op == 0x0:
            pass
        elif op == 0x1:
            R[d] = imm
        elif op == 0x2:
            R[d] = self.ram[imm]
        elif op == 0x3:
            self.ram[imm] = R[d]
        elif 0x4 <= op <= 0xB:
            self.alu(op, d, R[a], R[b], n0)
        elif op == 0xC:
            next_pc = imm
        elif op == 0xD:
            cond = n2 & 7
            taken = (self.Z, not self.Z, self.C, not self.C, self.G, 0, 0, 0)[cond]
            if taken:
                next_pc = imm
        elif op == 0xE:
            sub = n2 & 7
            if sub == 0:  # CALL
                self.push(next_pc)
                next_pc = imm
            elif sub in (1, 2):  # RET / RETI
                next_pc = self.pop()
                if sub == 2:
                    self.ie = 1
            elif sub == 3:  # PUSH Rs (s in IR[6:4])
                self.push(R[a])
            elif sub == 4:  # POP Rd (d in IR[6:4])
                R[a] = self.pop()
            elif sub == 5:
                self.ie = 1
            elif sub == 6:
                self.ie = 0
            elif sub == 7:  # INT: push PC of the interrupted instruction, jump, IE <- 0
                self.push(self.pc)
                next_pc = imm
                self.ie = 0
                self.sleep = 0
        elif op == 0xF:
            if n1 == 0x0:  # IN Rd
                R[d] = self.keycode
                self.kr = 0
            elif n1 == 0x1:  # OUT p, Rs
                if n0 < NPORTS:
                    self.ports[n0] = R[d]
            elif n1 == 0x2:  # STAT Rd
                R[d] = self.kr
            elif n1 == 0x3:  # FLD x, Rs: x = 0 FA.lo, 1 FA.hi, 2 FB.lo, 3 FB.hi
                x = n0 & 3
                v = R[d]
                if x == 0:
                    self.fa = (self.fa & 0xFF00) | v
                elif x == 1:
                    self.fa = (self.fa & 0x00FF) | v << 8
                elif x == 2:
                    self.fb = (self.fb & 0xFF00) | v
                else:
                    self.fb = (self.fb & 0x00FF) | v << 8
            elif n1 == 0x4:  # FRD Rd, x
                R[d] = fp16.frd(n0 & 7, self.fa, self.fb)
            elif n1 == 0x5:  # FOP op
                self.fa, self.fb, self.Z, self.C, self.G = fp16.fop(n0 & 7, self.fa, self.fb)
            elif n1 == 0xF:
                if n0 & 1:  # HALT
                    self.halted = 1
                else:  # WAIT: enable interrupts and sleep
                    self.sleep = 1
                    self.ie = 1
        self.pc = next_pc

    def alu(self, op, d, A, B, f):
        Z = C = G = 0
        write = True
        if op == 0x4:
            s = A + B
            res, C = s & 0xFF, s >> 8
        elif op == 0x5:
            res, C = (A - B) & 0xFF, int(A < B)
        elif op == 0x6:
            res = A & B
        elif op == 0x7:
            res = A | B
        elif op == 0x8:
            res = A ^ B
        elif op == 0x9:
            f &= 3
            if f == 0:
                res = ~A & 0xFF
            elif f == 1:
                res, C = (A << 1) & 0xFF, A >> 7
            elif f == 2:
                res, C = A >> 1, A & 1
            else:
                res = A
        elif op == 0xA:
            p = A * B
            res, C = p & 0xFF, int(p > 0xFF)
        else:  # 0xB CMP
            res = 0
            write = False
            Z, C, G = int(A == B), int(A < B), int(A > B)
        if write:
            Z = int(res == 0)
            self.R[d] = res
        self.Z, self.C, self.G = Z, C, G

    # ------------------------------------------------------------------ observation
    def trace_values(self):
        v = [self.pc, self.ir] + self.R + [self.Z, self.C, self.G, self.sp, self.ie, self.sleep,
                                           self.kr] + self.ports + [self.busy, self.halted,
                                                                    self.fa, self.fb]
        return v

    def trace_line(self):
        widths = [2, 4] + [2] * 8 + [1, 1, 1, 2, 1, 1, 1] + [2] * NPORTS + [4, 1, 4, 4]
        vals = self.trace_values()
        return f"{self.cycle} " + " ".join(f"{x:0{w}x}" for x, w in zip(vals, widths))


# ---------------------------------------------------------------------- key scripts
def parse_keys(text):
    """'1 2 * 9 =' -> [1, 2, 12, 9, 14]"""
    out = []
    for tok in text.split():
        if tok.upper() in KEYNAMES:
            out.append(KEYNAMES[tok.upper()])
        elif tok in KEYNAMES:
            out.append(KEYNAMES[tok])
        else:
            raise ValueError(f"unknown key '{tok}'")
    return out


def schedule(keys, first=20, spacing=400):
    """Key press i arrives in cycle first + i*spacing."""
    return {first + i * spacing: k for i, k in enumerate(keys)}


def key_rom_image(sched, depth=1 << 16):
    """Logisim image for the testbench key-script ROM (16-bit address, 8-bit data).
    The testbench cycle counter increments on every rising edge, so during cycle n the
    ROM address is n+1. Data bit 5 = key strobe, bits 4..0 = key code."""
    top = max(sched) + 3 if sched else 2
    mem = [0] * top
    for cyc, k in sched.items():
        mem[cyc + 1] = 0x20 | k
    lines = ["v2.0 raw"]
    for i in range(0, len(mem), 16):
        lines.append(" ".join(f"{w:02x}" for w in mem[i:i + 16]))
    return "\n".join(lines) + "\n"


def run(rom, sched, cycles, trace=None):
    cpu = CPU(rom)
    for _ in range(cycles):
        cpu.step(sched.get(cpu.cycle))
        if trace is not None:
            trace.append(cpu.trace_line())
        if cpu.halted:
            break
    return cpu


def digit_char(v):
    if v & 0x80:
        return " "
    return str(v & 0xF) if (v & 0xF) < 10 else "?"


def result_digits(ports):
    """The five result digits as the main circuit shows them, most significant first:
    a list of (char, decimal point lit). Port value bit 7 blanks a digit. The display also
    blanks leading zeros by itself (ripple blanking, like a 7447): a zero digit is blanked
    while every digit to its left is blanked, except the digit with the decimal point and
    the last digit. Port 9: bit 3 lights a decimal point, bits 2..0 say after which digit."""
    dpc = ports[DP_PORT]
    dp_pos = dpc & 7 if dpc & 8 else None
    out = []
    ripple = True
    for pos, p in zip(range(4, -1, -1), RESULT_PORTS):
        v = ports[p]
        dp = pos == dp_pos
        ripple = ripple and (v & 0xF) == 0 and not dp and pos > 0
        out.append((" " if ripple else digit_char(v), dp))
    return out


def display_string(cpu):
    """What the displays show: result (5 digits, '.' after a digit whose decimal point is
    lit), remainder (3 digits), lamps."""
    res = "".join(ch + ("." if dp else "") for ch, dp in result_digits(cpu.ports))
    rem = "".join(digit_char(cpu.ports[p]) for p in (6, 3, 4))
    st = cpu.ports[5]
    lamps = [name for bit, name in enumerate(["-", "E", "<", "=", ">"]) if st >> bit & 1]
    return res, rem, lamps


def main(argv=None):
    ap = argparse.ArgumentParser(description="CALC-8 reference model")
    ap.add_argument("rom")
    ap.add_argument("--keys", default="", help="e.g. '1 2 * 9 ='")
    ap.add_argument("--spacing", type=int, default=400)
    ap.add_argument("--first", type=int, default=20)
    ap.add_argument("--cycles", type=int, default=0, help="default: until 300 cycles after the last key")
    ap.add_argument("--trace", action="store_true")
    args = ap.parse_args(argv)
    rom = load_rom_image(args.rom)
    keys = parse_keys(args.keys)
    sched = schedule(keys, args.first, args.spacing)
    cycles = args.cycles or ((max(sched) if sched else 0) + args.spacing)
    tr = [] if args.trace else None
    cpu = run(rom, sched, cycles, tr)
    if tr is not None:
        print("cycle " + " ".join(TRACE_COLUMNS))
        print("\n".join(tr))
    res, rem, lamps = display_string(cpu)
    print(f"result [{res}]  remainder [{rem}]  lamps {lamps}  BUSY={cpu.busy}  cycles={cpu.cycle}"
          f"  interrupts={cpu.int_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
