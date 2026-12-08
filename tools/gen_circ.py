#!/usr/bin/env python3
"""Generate calc8.circ (Logisim-evolution 5.1) from the netlists below.

    python3 tools/gen_circ.py            writes calc8.circ (and builds the Java harness if needed)

One function per subcircuit. Gate-level blocks (taught parts): CLA4, CLA8, ADD16, CMP4, CMP8,
SEG7DEC, BREC, PPROW, BOOTH8, SPCOUNTER, KEYLATCH, and the floating-point unit FPU with its
blocks (tools/gen_fpu.py). Built-in parts are used for the register file, multiplexers,
decoders, ROM/RAM, PC register and counters.

Clocking (two-phase, one instruction per clock):
  CLK rising  (fetch):   IR <- ROM[PC] / INT word / NOP,   STALL flip-flop
  CLK falling (execute): every other state element. They are all clocked by NCLK = NOT CLK
                         (rising edge), so they see exactly the same edge.
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import asm  # noqa: E402
import control_ref  # noqa: E402
import gen_fpu  # noqa: E402
import qm  # noqa: E402
from circlib import (BUILD, JAR, Circuit, GenError, Geometry, project_xml,  # noqa: E402
                     rom_contents, run_harness)

INT_WORD = 0xE7F0
RESULT_PORTS = (8, 7, 0, 1, 2)   # result digits 4..0 (most significant first), sim.RESULT_PORTS


# ============================================================================ arithmetic
def CLA4():
    c = Circuit("CLA4")
    c.inp("A", 4)
    c.inp("B", 4)
    c.inp("CIN")
    c.out("S", 4)
    c.out("PG")
    c.out("GG")
    c.bits("A", "A", 4)
    c.bits("B", "B", 4)
    for i in range(4):
        c.gate("XOR", [f"A{i}", f"B{i}"], f"P{i}", col=1)   # propagate
        c.gate("AND", [f"A{i}", f"B{i}"], f"G{i}", col=1)   # generate
    # carry look-ahead:  C(i+1) = Gi + Pi.Ci  expanded
    c.sop("C1", [["G0"], ["P0", "CIN"]], col=2)
    c.sop("C2", [["G1"], ["P1", "G0"], ["P1", "P0", "CIN"]], col=2)
    c.sop("C3", [["G2"], ["P2", "G1"], ["P2", "P1", "G0"], ["P2", "P1", "P0", "CIN"]], col=2)
    c.sop("GG", [["G3"], ["P3", "G2"], ["P3", "P2", "G1"], ["P3", "P2", "P1", "G0"]], col=2)
    c.gate("AND", ["P0", "P1", "P2", "P3"], "PG", col=3)
    c.gate("XOR", ["P0", "CIN"], "S0", col=5)
    for i in range(1, 4):
        c.gate("XOR", [f"P{i}", f"C{i}"], f"S{i}", col=5)
    c.merge("S", ["S0", "S1", "S2", "S3"], col=6)
    return c


def CLA8(cla4):
    """8-bit adder/subtractor: two CLA4 groups + second-level look-ahead on group P/G."""
    c = Circuit("CLA8")
    c.inp("A", 8)
    c.inp("B", 8)
    c.inp("SUB")
    c.out("S", 8)
    c.out("COUT")
    c.split("A", [("AL", 4), ("AH", 4)])
    c.bits("B", "B", 8)
    for i in range(8):
        c.gate("XOR", [f"B{i}", "SUB"], f"BX{i}", col=1)   # SUB=1: one's complement of B
    c.merge("BXL", [f"BX{i}" for i in range(4)], col=2)
    c.merge("BXH", [f"BX{i}" for i in range(4, 8)], col=2)
    c.sub(cla4, {"A": "AL", "B": "BXL", "CIN": "SUB", "S": "SL", "PG": "P0g", "GG": "G0g"}, col=3)
    c.sop("C4", [["G0g"], ["P0g", "SUB"]], col=4)             # look-ahead carry into group 1
    c.sub(cla4, {"A": "AH", "B": "BXH", "CIN": "C4", "S": "SH", "PG": "P1g", "GG": "G1g"}, col=7)
    c.sop("COUT", [["G1g"], ["P1g", "G0g"], ["P1g", "P0g", "SUB"]], col=8)
    c.split("S", [("SL", 4), ("SH", 4)], col=11)
    return c


def ADD16(cla4):
    """16-bit adder (carry-in 0): four CLA4 groups + look-ahead carry unit."""
    c = Circuit("ADD16")
    c.inp("A", 16)
    c.inp("B", 16)
    c.out("S", 16)
    c.split("A", [(f"A{g}", 4) for g in range(4)])
    c.split("B", [(f"B{g}", 4) for g in range(4)])
    # with C0 = 0:  C4 = G0,  C8 = G1 + P1.G0,  C12 = G2 + P2.G1 + P2.P1.G0
    c.sub(cla4, {"A": "A0", "B": "B0", "CIN": 0, "S": "S0", "GG": "GG0"}, col=1)
    c.sub(cla4, {"A": "A1", "B": "B1", "CIN": "GG0", "S": "S1", "PG": "PG1", "GG": "GG1"}, col=1)
    c.sop("C8", [["GG1"], ["PG1", "GG0"]], col=2)
    c.sub(cla4, {"A": "A2", "B": "B2", "CIN": "C8", "S": "S2", "PG": "PG2", "GG": "GG2"}, col=5)
    c.sop("C12", [["GG2"], ["PG2", "GG1"], ["PG2", "PG1", "GG0"]], col=6)
    c.sub(cla4, {"A": "A3", "B": "B3", "CIN": "C12", "S": "S3"}, col=9)
    c.split("S", [(f"S{g}", 4) for g in range(4)], col=10)
    return c


def CMP4():
    """4-bit magnitude comparator with cascade inputs (7485 style)."""
    c = Circuit("CMP4")
    c.inp("A", 4)
    c.inp("B", 4)
    c.inp("GTI")
    c.inp("EQI")
    c.inp("LTI")
    c.out("GT")
    c.out("EQ")
    c.out("LT")
    c.bits("A", "A", 4)
    c.bits("B", "B", 4)
    for i in range(4):
        c.gate("XNOR", [f"A{i}", f"B{i}"], f"X{i}", col=1)   # Xi = 1 when Ai == Bi
    c.sop("GT4", [["A3", "!B3"], ["X3", "A2", "!B2"], ["X3", "X2", "A1", "!B1"],
                  ["X3", "X2", "X1", "A0", "!B0"]], col=2)
    c.sop("LT4", [["!A3", "B3"], ["X3", "!A2", "B2"], ["X3", "X2", "!A1", "B1"],
                  ["X3", "X2", "X1", "!A0", "B0"]], col=2)
    c.gate("AND", ["X3", "X2", "X1", "X0"], "EQ4", col=3)
    c.sop("GT", [["GT4"], ["EQ4", "GTI"]], col=5)
    c.sop("LT", [["LT4"], ["EQ4", "LTI"]], col=5)
    c.gate("AND", ["EQ4", "EQI"], "EQ", col=7)
    return c


def CMP8(cmp4):
    c = Circuit("CMP8")
    c.inp("A", 8)
    c.inp("B", 8)
    c.out("GT")
    c.out("EQ")
    c.out("LT")
    c.split("A", [("AL", 4), ("AH", 4)])
    c.split("B", [("BL", 4), ("BH", 4)])
    c.sub(cmp4, {"A": "AL", "B": "BL", "GTI": 0, "EQI": 1, "LTI": 0,
                 "GT": "GTL", "EQ": "EQL", "LT": "LTL"}, col=1)
    c.sub(cmp4, {"A": "AH", "B": "BH", "GTI": "GTL", "EQI": "EQL", "LTI": "LTL",
                 "GT": "GT", "EQ": "EQ", "LT": "LT"}, col=2)
    return c


def SEG7DEC():
    """BCD -> 7-segment decoder; SOP equations come from Quine-McCluskey (tools/qm.py)
    with 10..15 as don't cares. Input PV is an output-port value: bits 3..0 = BCD digit,
    bit 7 = BI (blanking input, all segments off)."""
    c = Circuit("SEG7DEC")
    c.inp("PV", 8)
    for s in "abcdefg":
        c.out(s)
    c.split("PV", [("Z", 1), ("Y", 1), ("X", 1), ("W", 1), (None, 3), ("BI", 1)])
    eqs, names = qm.seven_segment_equations()          # W = D3 (MSB) .. Z = D0
    nbi = c.inv("BI", col=0)
    for s in "abcdefg":
        terms = [[("!" if neg else "") + v for v, neg in qm.term_literals(t, names)]
                 for t in eqs[s]]
        c.sop(f"{s}_on", terms, col=1)
        c.gate("AND", [f"{s}_on", nbi], s, col=4)
    return c


def BREC():
    """Radix-4 Booth (bit-pair) recoder for the triple (y2i+1, y2i, y2i-1)."""
    c = Circuit("BREC")
    c.inp("YH")
    c.inp("YM")
    c.inp("YL")
    c.out("ONE")
    c.out("TWO")
    c.out("NEG")
    c.gate("XOR", ["YM", "YL"], "ONE", col=1)                       # digit is +-1
    c.sop("TWO", [["YH", "!YM", "!YL"], ["!YH", "YM", "YL"]], col=0)  # digit is +-2
    c.gate("BUF", "YH", "NEG", col=1)                                # digit is negative
    return c


def PPROW(n=8, name="PPROW"):
    """One Booth partial product row: V = (ONE ? X : TWO ? 2X : 0) xor NEG  (n + 2 bits).
    n = 8 for BOOTH8; n = 11 (PPROW11) for the FPU's significand multiplier."""
    c = Circuit(name)
    c.inp("X", n)
    c.inp("ONE")
    c.inp("TWO")
    c.inp("NEG")
    c.out("V", n + 2)
    c.bits("X", "X", n)
    for j in range(n + 1):
        terms = []
        if j <= n - 1:
            c.gate("AND", ["ONE", f"X{j}"], f"A{j}", col=1)
            terms.append(f"A{j}")
        if j >= 1:
            c.gate("AND", ["TWO", f"X{j - 1}"], f"T{j}", col=1)
            terms.append(f"T{j}")
        m = terms[0] if len(terms) == 1 else f"M{j}"
        if len(terms) > 1:
            c.gate("OR", terms, m, col=2)
        c.gate("XOR", [m, "NEG"], f"V{j}", col=3)
    c.merge("V", [f"V{j}" for j in range(n + 1)] + ["NEG"], col=4)   # top bit = sign = NEG
    return c


def BOOTH8(brec, pprow, add16):
    """8x8 unsigned multiplier, radix-4 Booth recoding (5 partial products), CLA adders."""
    c = Circuit("BOOTH8")
    c.inp("X", 8)
    c.inp("Y", 8)
    c.out("P", 16)
    c.out("OVF")
    c.bits("Y", "Y", 8)
    trip = [("Y1", "Y0", 0), ("Y3", "Y2", "Y1"), ("Y5", "Y4", "Y3"), ("Y7", "Y6", "Y5"),
            (0, 0, "Y7")]   # unsigned: y8 = y9 = 0, y(-1) = 0
    for i, (h, m, lo) in enumerate(trip):
        c.sub(brec, {"YH": h, "YM": m, "YL": lo, "ONE": f"ONE{i}", "TWO": f"TWO{i}",
                     "NEG": f"NEG{i}"}, col=1)
        c.sub(pprow, {"X": "X", "ONE": f"ONE{i}", "TWO": f"TWO{i}", "NEG": f"NEG{i}",
                      "V": f"V{i}"}, col=2)
        used = min(10, 16 - 2 * i)   # row 4 only needs its low 8 bits
        c.split(f"V{i}", [(f"V{i}_{k}", 1) for k in range(used)] + ([(None, 10 - used)] if used < 10 else []), col=3)
    c.add("Constant", {"out": "ZERO"}, col=3, width=1, value="0x0")
    # row i occupies bits 2i..2i+9, sign-extended to bit 15; the +1 of row i-1's negation
    # is placed at bit 2i-2 (a hole in row i)
    for i in range(5):
        bits = []
        for p in range(16):
            if p < 2 * i:
                bits.append(f"NEG{i - 1}" if p == 2 * i - 2 else "ZERO")
            elif p <= 2 * i + 9:
                bits.append(f"V{i}_{p - 2 * i}")
            else:
                bits.append(f"V{i}_9")
        c.merge(f"OP{i}", bits, col=4)
    c.sub(add16, {"A": "OP0", "B": "OP1", "S": "S1"}, col=5)
    c.sub(add16, {"A": "S1", "B": "OP2", "S": "S2"}, col=6)
    c.sub(add16, {"A": "S2", "B": "OP3", "S": "S3"}, col=7)
    c.sub(add16, {"A": "S3", "B": "OP4", "S": "P"}, col=8)
    c.split("P", [(None, 8)] + [(f"P{k}", 1) for k in range(8, 16)], col=9)
    c.gate("OR", [f"P{k}" for k in range(8, 16)], "OVF", col=10)   # product > 255
    return c


# ============================================================================ sequential
def SPCOUNTER():
    """8-bit synchronous up/down counter from D flip-flops (the stack pointer).
    The flip-flops hold Q = NOT SP, so the power-on state 00 reads as SP = FF.
    PUSH=1: SP <- SP-1 (Q counts up). PUSH=0: SP <- SP+1 (Q counts down).
    T_i = UP_i + DN_i,  UP_i = EN.PUSH.Q0...Q(i-1),  DN_i = EN.PUSH'.Q0'...Q(i-1)',
    D_i = Q_i xor T_i.  SPN = value SP will have after the clock (pop address)."""
    c = Circuit("SPCOUNTER")
    c.inp("EN")
    c.inp("PUSH")
    c.inp("CLK")
    c.out("SP", 8)
    c.out("SPN", 8)
    npush = c.inv("PUSH", col=0)
    c.gate("AND", ["EN", "PUSH"], "UP0", col=1)
    c.gate("AND", ["EN", npush], "DN0", col=1)
    for i in range(8):
        c.gate("OR", [f"UP{i}", f"DN{i}"], f"T{i}", col=2 + 2 * i)
        c.gate("XOR", [f"Q{i}", f"T{i}"], f"N{i}", col=2 + 2 * i)
        c.add("D Flip-Flop", {"D": f"N{i}", "CLK": "CLK", "Q": f"Q{i}", "NQ": f"SP{i}",
                              "CLR": 0, "PRE": 0}, col=3 + 2 * i, label=f"SPFF{i}")
        c.gate("NOT", f"N{i}", f"SPN{i}", col=3 + 2 * i)
        if i < 7:
            c.gate("AND", [f"UP{i}", f"Q{i}"], f"UP{i + 1}", col=3 + 2 * i)
            c.gate("AND", [f"DN{i}", f"SP{i}"], f"DN{i + 1}", col=3 + 2 * i)
    c.merge("SP", [f"SP{i}" for i in range(8)], col=20)
    c.merge("SPN", [f"SPN{i}" for i in range(8)], col=20)
    return c


def KEYLATCH():
    """Key-code register + key-ready flip-flop. A key strobe (rising) stores the code and
    sets KR; CLR (from the IN instruction) clears KR asynchronously. The three buffers delay
    the strobe so the code is stable when it is clocked in."""
    c = Circuit("KEYLATCH")
    c.inp("KEY", 5)
    c.inp("KSTB")
    c.inp("CLR")
    c.out("KEYCODE", 5)
    c.out("KR")
    c.gate("BUF", "KSTB", "KD1", col=1)
    c.gate("BUF", "KD1", "KD2", col=2)
    c.gate("BUF", "KD2", "KCLK", col=3)
    c.add("Register", {"D": "KEY", "CLK": "KCLK", "EN": 1, "CLR": 0, "Q": "KEYCODE"}, col=4,
          width=5, label="KEYREG")
    c.add("D Flip-Flop", {"D": 1, "CLK": "KCLK", "CLR": "CLR", "PRE": 0, "Q": "KR"}, col=4,
          label="KRFF")
    return c


# ============================================================================ datapath
def REGFILE():
    c = Circuit("REGFILE")
    c.inp("WD", 8)
    c.inp("WS", 3)
    c.inp("WE")
    c.inp("RAS", 3)
    c.inp("RBS", 3)
    c.inp("CLK")
    c.out("RA", 8)
    c.out("RB", 8)
    dec = {"sel": "WS", "en": "WE"}
    dec.update({f"o{i}": f"W{i}" for i in range(8)})
    c.add("Decoder", dec, col=1, select=3, label="WDEC")
    for i in range(8):
        c.add("Register", {"D": "WD", "CLK": "CLK", "EN": f"W{i}", "CLR": 0, "Q": f"R{i}"},
              col=2, width=8, label=f"REG{i}")
    for port, sel in (("RA", "RAS"), ("RB", "RBS")):
        m = {"sel": sel, "out": port}
        m.update({f"in{i}": f"R{i}" for i in range(8)})
        c.add("Multiplexer", m, col=3, select=3, width=8)
    return c


def ALU(cla8, booth8, cmp8):
    c = Circuit("ALU")
    c.inp("A", 8)
    c.inp("B", 8)
    c.inp("OP", 4)
    c.inp("F", 2)
    c.out("Y", 8)
    c.out("ZF")
    c.out("CF")
    c.out("GF")
    c.bits("OP", "OP", 4)
    c.sop("SUBM", [["!OP3", "OP2", "!OP1", "OP0"]], col=1)     # opcode 5 = SUB
    c.sop("ISCMP", [["OP3", "!OP2", "OP1", "OP0"]], col=1)     # opcode B = CMP
    c.sub(cla8, {"A": "A", "B": "B", "SUB": "SUBM", "S": "SUM", "COUT": "COUT"}, col=4)
    c.sub(booth8, {"X": "A", "Y": "B", "P": "PROD", "OVF": "MOVF"}, col=4)
    c.sub(cmp8, {"A": "A", "B": "B", "GT": "CGT", "EQ": "CEQ", "LT": "CLT"}, col=4)
    c.gate("AND", ["A", "B"], "ANDY", col=4, width=8)
    c.gate("OR", ["A", "B"], "ORY", col=4, width=8)
    c.gate("XOR", ["A", "B"], "XORY", col=4, width=8)
    c.gate("NOT", "A", "NOTA", col=4, width=8)
    c.bits("A", "A", 8, col=4)
    c.merge("SHLY", ["ZERO"] + [f"A{i}" for i in range(7)], col=5)   # shift left, 0 in
    c.merge("SHRY", [f"A{i}" for i in range(1, 8)] + ["ZERO"], col=5)  # shift right, 0 in
    c.add("Constant", {"out": "ZERO"}, col=5, width=1, value="0x0")
    c.split("PROD", [("PLO", 8), (None, 8)], col=5)
    c.add("Multiplexer", {"in0": "NOTA", "in1": "SHLY", "in2": "SHRY", "in3": "A", "sel": "F",
                          "out": "UNY"}, col=6, select=2, width=8)
    c.add("Multiplexer", {"in0": 0, "in1": "A7", "in2": "A0", "in3": 0, "sel": "F",
                          "out": "UNC"}, col=6, select=2, width=1)
    c.gate("NOT", "COUT", "BORROW", col=6)
    ym = {"sel": "OP", "out": "Y"}
    for k in range(16):
        ym[f"in{k}"] = {4: "SUM", 5: "SUM", 6: "ANDY", 7: "ORY", 8: "XORY", 9: "UNY",
                        10: "PLO"}.get(k, 0)
    c.add("Multiplexer", ym, col=7, select=4, width=8, label="RESULTMUX")
    cm = {"sel": "OP", "out": "CF"}
    for k in range(16):
        cm[f"in{k}"] = {4: "COUT", 5: "BORROW", 9: "UNC", 10: "MOVF", 11: "CLT"}.get(k, 0)
    c.add("Multiplexer", cm, col=7, select=4, width=1, label="CARRYMUX")
    c.bits("Y", "Y", 8, col=8)
    c.gate("NOR", [f"Y{i}" for i in range(8)], "YZERO", col=9)
    c.add("Multiplexer", {"in0": "YZERO", "in1": "CEQ", "sel": "ISCMP", "out": "ZF"}, col=10,
          select=1, width=1)
    c.gate("AND", ["ISCMP", "CGT"], "GF", col=10)
    return c


CTRL_LINES = [("RW", 1), ("WSEL", 3), ("RSA", 3), ("RSB", 3), ("WB", 3), ("FW", 1),
              ("MW", 1), ("MADDR", 2), ("MDATA", 2), ("SPEN", 1), ("SPPUSH", 1),
              ("PCSEL", 2), ("SETIE", 1), ("CLRIE", 1), ("SETSLEEP", 1),
              ("CLRSLEEP", 1), ("SETHALT", 1), ("INOP", 1), ("OUTW", 1), ("FLDW", 1),
              ("FOPW", 1)]
CTRL_WIDTH = sum(w for _, w in CTRL_LINES)     # 32 bits


def ctrl_chunks(limit=32):
    """CTRL_LINES cut into groups of at most 32 bits (Logisim's widest bus)."""
    chunks, cur, w = [], [], 0
    for name, width in CTRL_LINES:
        if w + width > limit:
            chunks.append(cur)
            cur, w = [], 0
        cur.append((name, width))
        w += width
    return chunks + [cur]


def CONTROL():
    """Hardwired control unit: opcode decoder + sub-op decoders + gates."""
    c = Circuit("CONTROL")
    c.inp("IR", 16)
    c.inp("FZ")
    c.inp("FC")
    c.inp("FG")
    for name, w in CTRL_LINES:
        net = {"CLRSLEEP": "E7", "INOP": "F0", "OUTW": "F1", "FLDW": "F3", "FOPW": "F5"}.get(name)
        c.out(name, w, net=net)
    # IR fields: d = IR[10:8], a = IR[6:4], b = IR[2:0], opcode = IR[15:12], n1 = IR[7:4]
    c.split("IR", [("RSB", 3), (None, 1), ("FA", 3), (None, 1), ("FD", 3), (None, 1),
                   ("OPC", 4)], col=0)
    c.split("IR", [("IR0", 1), (None, 3), ("N1", 4), (None, 8)], col=0)
    dop = {"sel": "OPC", "en": 1}
    dop.update({f"o{i}": f"D{i}" for i in range(1, 16)})
    c.add("Decoder", dop, col=1, select=4, label="OPDEC")
    de = {"sel": "FD", "en": "D14"}
    de.update({f"o{i}": f"E{i}" for i in range(8)})
    c.add("Decoder", de, col=2, select=3, label="EDEC")
    c.add("Decoder", {"sel": "N1", "en": "D15", "o0": "F0", "o1": "F1", "o2": "F2",
                      "o3": "F3", "o4": "F4", "o5": "F5", "o15": "F15"}, col=2, select=4,
          label="FDEC")
    # branch condition: d = 0 BEQ, 1 BNE, 2 BLT, 3 BGE, 4 BGT
    nfz = c.inv("FZ", col=1)
    nfc = c.inv("FC", col=1)
    c.add("Multiplexer", {"in0": "FZ", "in1": nfz, "in2": "FC", "in3": nfc, "in4": "FG",
                          "in5": 0, "in6": 0, "in7": 0, "sel": "FD", "out": "COND"},
          col=3, select=3, width=1, label="CONDMUX")
    c.gate("AND", ["D13", "COND"], "TAKEN", col=4)
    c.gate("OR", [f"D{k}" for k in range(4, 11)], "ALUW", col=4)          # ALU ops except CMP
    c.gate("OR", ["D1", "D2", "ALUW", "E4", "F0", "F2", "F4"], "RW", col=5)
    c.gate("OR", ["ALUW", "D11", "F5"], "FW", col=5)                     # FOP writes FPU flags
    c.add("Multiplexer", {"in0": "FD", "in1": "FA", "sel": "E4", "out": "WSEL"}, col=5,
          select=1, width=3)                                              # POP: d in IR[6:4]
    c.gate("OR", ["D3", "F1", "F3"], "SRCD", col=5)                       # ST OUT FLD read Rs=d
    c.add("Multiplexer", {"in0": "FA", "in1": "FD", "sel": "SRCD", "out": "RSA"}, col=6,
          select=1, width=3)
    c.gate("OR", ["D1", "F0", "F4"], "WB0", col=5)
    c.gate("OR", ["D2", "E4", "F0"], "WB1", col=5)
    c.gate("OR", ["F2", "F4"], "WB2", col=5)
    c.merge("WB", ["WB0", "WB1", "WB2"], col=6)   # 0 ALU 1 imm 2 RAM 3 key 4 status 5 FPU
    c.gate("OR", ["D3", "E0", "E3", "E7"], "MW", col=5)
    c.gate("OR", ["E0", "E3", "E7"], "SPPUSH", col=5)   # CALL PUSH INT: address SP
    c.gate("OR", ["E1", "E2", "E4"], "POPOP", col=5)    # RET RETI POP: address SP+1
    c.merge("MADDR", ["SPPUSH", "POPOP"], col=6)
    c.merge("MDATA", ["E0", "E7"], col=6)               # 0 Rs 1 PC+1 (CALL) 2 PC (INT)
    c.gate("OR", ["SPPUSH", "POPOP"], "SPEN", col=6)
    c.gate("OR", ["D12", "TAKEN", "E0", "E7"], "PCS0", col=5)
    c.gate("OR", ["E1", "E2"], "PCS1", col=5)
    c.merge("PCSEL", ["PCS0", "PCS1"], col=6)           # 0 PC+1 1 imm8 2 RAM (return addr)
    nir0 = c.inv("IR0", col=1)
    c.gate("AND", ["F15", nir0], "SETSLEEP", col=4)     # WAIT
    c.gate("AND", ["F15", "IR0"], "SETHALT", col=4)     # HALT
    c.gate("OR", ["E2", "E5", "SETSLEEP"], "SETIE", col=5)   # RETI EI WAIT
    c.gate("OR", ["E6", "E7"], "CLRIE", col=5)               # DI INT
    return c


def MCONTROL():
    """Microprogrammed control unit: mapping logic -> control store ROM (512 x 26) ->
    microword fields. Outside the ROM: register-field routing and the branch-condition test
    (see tools/control_ref.py for the microword format; its contents are generated there)."""
    c = Circuit("MCONTROL")
    c.inp("IR", 16)
    c.inp("FZ")
    c.inp("FC")
    c.inp("FG")
    for name, w in CTRL_LINES:
        c.out(name, w)
    c.split("IR", [("RSB", 3), (None, 1), ("FA", 3), (None, 1), ("FD", 3), (None, 5)], col=0)
    c.split("IR", [("IR0", 1), (None, 3), ("N1", 4), ("HI4", 4), ("OPC", 4)], col=0)
    # mapping: address = opcode, SUB (IR[7:4] for opcode F, else IR[11:8]), IR[0]
    c.split("OPC", [("O0", 1), ("O1", 1), ("O2", 1), ("O3", 1)], col=1)
    c.gate("AND", ["O0", "O1", "O2", "O3"], "ISF", col=2)
    c.add("Multiplexer", {"in0": "HI4", "in1": "N1", "sel": "ISF", "out": "SUB"}, col=3,
          select=1, width=4, label="MAPMUX")
    c.split("UADDR", [("IR0", 1), ("SUB", 4), ("OPC", 4)], col=4)
    c.add("ROM", {"A": "UADDR", "D": "UWORD"}, col=5, addrWidth=control_ref.UADDR_BITS,
          dataWidth=control_ref.UWIDTH, label="CSTORE",
          contents=rom_contents(control_ref.microcode(), control_ref.UADDR_BITS,
                                control_ref.UWIDTH))
    names = {"PCSEL": "PCSF"}
    c.split("UWORD", [(names.get(k, k), w) for k, w in control_ref.UFIELDS], col=6)
    # register-field routing
    c.add("Multiplexer", {"in0": "FD", "in1": "FA", "sel": "WSELA", "out": "WSEL"}, col=7,
          select=1, width=3, label="WSELMUX")
    c.add("Multiplexer", {"in0": "FA", "in1": "FD", "sel": "RSAD", "out": "RSA"}, col=7,
          select=1, width=3, label="RSAMUX")
    # conditional branch: PCSEL bit 0 |= BR AND condition(d)
    nfz = c.inv("FZ", col=6)
    nfc = c.inv("FC", col=6)
    c.add("Multiplexer", {"in0": "FZ", "in1": nfz, "in2": "FC", "in3": nfc, "in4": "FG",
                          "in5": 0, "in6": 0, "in7": 0, "sel": "FD", "out": "COND"},
          col=7, select=3, width=1, label="UCONDMUX")
    c.split("PCSF", [("PCSF0", 1), ("PCS1", 1)], col=7)
    c.gate("AND", ["BR", "COND"], "BRT", col=8)
    c.gate("OR", ["PCSF0", "BRT"], "PCS0", col=9)
    c.merge("PCSEL", ["PCS0", "PCS1"], col=10)
    return c


NPORTS = 10   # output ports 0..9 (sim.NPORTS)


def IOPORTS():
    c = Circuit("IOPORTS")
    c.inp("D", 8)
    c.inp("P", 4)
    c.inp("WE")
    c.inp("CLK")
    for i in range(NPORTS):
        c.out(f"P{i}", 8)
    dec = {"sel": "P", "en": "WE"}
    dec.update({f"o{i}": f"E{i}" for i in range(NPORTS)})
    c.add("Decoder", dec, col=1, select=4, label="PORTDEC")
    for i in range(NPORTS):
        c.add("Register", {"D": "D", "CLK": "CLK", "EN": f"E{i}", "CLR": 0, "Q": f"P{i}"},
              col=2, width=8, label=f"PORT{i}")
    return c


def CPU(b):
    c = Circuit("CPU")
    c.inp("CLK")
    c.inp("ROMD", 16)
    c.inp("KEY", 5)
    c.inp("KSTB")
    c.inp("UCODE")
    c.out("PC", 8)
    for i in range(NPORTS):
        c.out(f"P{i}", 8)
    c.out("FA", 16)
    c.out("FB", 16)
    c.out("BUSY", 16)
    c.out("HALTED")
    c.out("SLEEP")
    c.out("IE")
    c.gate("NOT", "CLK", "NCLK", col=0)
    # ---- fetch: interrupt / stall / normal
    c.gate("AND", ["KR", "IE"], "INTREQ", col=1)
    nhalt = c.inv("HALTED", col=1)
    nint = c.inv("INTREQ", col=2)
    c.gate("AND", ["INTREQ", nhalt], "TAKEINT", col=3)
    c.gate("AND", ["SLEEP", nint], "SLPW", col=3)
    c.gate("OR", ["HALTED", "SLPW"], "STALLN", col=4)
    c.add("Multiplexer", {"in0": "ROMD", "in1": 0, "sel": "STALLN", "out": "IRM"}, col=4,
          select=1, width=16)
    c.add("Multiplexer", {"in0": "IRM", "in1": INT_WORD, "sel": "TAKEINT", "out": "IRNEXT"},
          col=5, select=1, width=16)
    c.add("Register", {"D": "IRNEXT", "CLK": "CLK", "EN": 1, "CLR": 0, "Q": "IR"}, col=6,
          width=16, label="IRREG")
    c.add("D Flip-Flop", {"D": "STALLN", "CLK": "CLK", "CLR": 0, "PRE": 0,
                          "NQ": "NSTALL"}, col=6, label="STALLFF")
    c.split("IR", [("IMM8", 8), (None, 4), ("OPC", 4)], col=7)
    c.split("IR", [("FUNC", 2), (None, 14)], col=7)
    c.split("IR", [("PSEL", 4), (None, 12)], col=7)     # OUT port number
    c.split("IR", [("FSEL", 3), (None, 13)], col=7)     # FLD byte / FOP operation / FRD select
    # ---- control
    # ---- control: hardwired (CONTROL) or microprogrammed (MCONTROL), chosen by UCODE.
    # Both produce the same 21 control lines (32 bits); they are packed into words of at most
    # 32 bits (Logisim's widest bus; today that is one word, CW) and multiplexed.
    chunks = ctrl_chunks()
    for unit, sfx in (("CONTROL", "_H"), ("MCONTROL", "_M")):
        c.sub(b[unit], {"IR": "IR", "FZ": "FZ", "FC": "FC", "FG": "FG",
                        **{k: k + sfx for k, _ in CTRL_LINES}}, col=8)
        for j, chunk in enumerate(chunks):
            c.split(f"CW{j + 1 if j else ''}{sfx}", [(k + sfx, w) for k, w in chunk], col=9)
    for j, chunk in enumerate(chunks):
        cw = f"CW{j + 1 if j else ''}"
        c.add("Multiplexer", {"in0": cw + "_H", "in1": cw + "_M", "sel": "UCODE", "out": cw},
              col=10, select=1, width=sum(w for _, w in chunk),
              label=f"CTRLSEL{j + 1 if j else ''}")
        c.split(cw, chunk, col=11)
    # ---- datapath
    c.sub(b["REGFILE"], {"WD": "WBV", "WS": "WSEL", "WE": "RW", "RAS": "RSA", "RBS": "RSB",
                         "CLK": "NCLK", "RA": "RA", "RB": "RB"}, col=9)
    c.sub(b["ALU"], {"A": "RA", "B": "RB", "OP": "OPC", "F": "FUNC", "Y": "ALUY", "ZF": "ZF",
                     "CF": "CF", "GF": "GF"}, col=9)
    c.sub(b["FPU"], {"D": "RA", "SEL": "FSEL", "FLDW": "FLDW", "FOPW": "FOPW", "CLK": "NCLK",
                     "FA": "FA", "FB": "FB", "FRB": "FRB", "ZF": "FPZ", "CF": "FPC",
                     "GF": "FPG"}, col=9)
    c.merge("FLAGA", ["ZF", "CF", "GF"], col=10)        # ALU flags
    c.merge("FLAGP", ["FPZ", "FPC", "FPG"], col=10)     # FPU flags (FOP)
    c.add("Multiplexer", {"in0": "FLAGA", "in1": "FLAGP", "sel": "FOPW", "out": "FLAGD"},
          col=10, select=1, width=3, label="FLAGMUX")
    c.add("Register", {"D": "FLAGD", "CLK": "NCLK", "EN": "FW", "CLR": 0, "Q": "FLAGQ"},
          col=11, width=3, label="FLAGS")
    c.split("FLAGQ", [("FZ", 1), ("FC", 1), ("FG", 1)], col=12)
    c.add("Register", {"D": "PCNEXT", "CLK": "NCLK", "EN": "NSTALL", "CLR": 0, "Q": "PC"},
          col=11, width=8, label="PCREG")
    c.add("Adder", {"A": "PC", "B": 1, "CIN": 0, "S": "PCP1"}, col=12, width=8)
    c.add("Multiplexer", {"in0": "PCP1", "in1": "IMM8", "in2": "RAMOUT", "in3": 0,
                          "sel": "PCSEL", "out": "PCNEXT"}, col=13, select=2, width=8,
          label="PCMUX")
    c.add("Multiplexer", {"in0": "IMM8", "in1": "SP", "in2": "SPN", "in3": 0, "sel": "MADDR",
                          "out": "RAMA"}, col=13, select=2, width=8, label="ADDRMUX")
    c.add("Multiplexer", {"in0": "RA", "in1": "PCP1", "in2": "PC", "in3": 0, "sel": "MDATA",
                          "out": "RAMDIN"}, col=13, select=2, width=8, label="MDATAMUX")
    c.add("RAM", {"A": "RAMA", "DIN": "RAMDIN", "ST": "MW", "LD": 1, "CLK": "NCLK",
                  "DOUT": "RAMOUT"}, col=14, addrWidth=8, dataWidth=8, label="DATARAM",
          asyncread="true")   # combinational read in the execute phase; writes on NCLK rising
    c.sub(b["SPCOUNTER"], {"EN": "SPEN", "PUSH": "SPPUSH", "CLK": "NCLK", "SP": "SP",
                           "SPN": "SPN"}, col=14)
    c.gate("AND", ["INOP", "NCLK"], "CLRKR", col=14)
    c.sub(b["KEYLATCH"], {"KEY": "KEY", "KSTB": "KSTB", "CLR": "CLRKR", "KEYCODE": "KEYCODE",
                          "KR": "KR"}, col=15)
    c.add("Bit Extender", {"in": "KEYCODE", "out": "KEY8"}, col=16, in_width=5, out_width=8,
          type="zero")
    c.add("Bit Extender", {"in": "KR", "out": "KR8"}, col=16, in_width=1, out_width=8,
          type="zero")
    c.add("Multiplexer", {"in0": "ALUY", "in1": "IMM8", "in2": "RAMOUT", "in3": "KEY8",
                          "in4": "KR8", "in5": "FRB", "in6": 0, "in7": 0, "sel": "WB",
                          "out": "WBV"}, col=17, select=3, width=8, label="WBMUX")
    # ---- interrupt enable, sleep (WAIT) and halt flip-flops
    for q, j, k in (("IE", "SETIE", "CLRIE"), ("SLEEP", "SETSLEEP", "CLRSLEEP"),
                    ("HALTED", "SETHALT", 0)):
        c.add("J-K Flip-Flop", {"J": j, "K": k, "CLK": "NCLK", "CLR": 0, "PRE": 0, "Q": q},
              col=17, label=f"{q}FF")
    c.sub(b["IOPORTS"], {"D": "RA", "P": "PSEL", "WE": "OUTW", "CLK": "NCLK",
                         **{f"P{i}": f"P{i}" for i in range(NPORTS)}}, col=18)
    c.add("Counter", {"D": 0, "CLK": "NCLK", "CLR": 0, "LD": 0, "UD": 1, "EN": "NSTALL",
                      "Q": "BUSY"}, col=18, width=16, max="0xffff", label="BUSYCTR")
    return c


NKEYS = 17    # key codes 0..15 and 16 = '.'


def KEYPAD():
    c = Circuit("KEYPAD")
    for i in range(NKEYS):
        c.inp(f"K{i}")
    c.out("KEY", 5)
    c.out("KSTB")
    pe = {f"in{i}": (f"K{i}" if i < NKEYS else 0) for i in range(32)}
    pe.update({"ein": 1, "out": "KEY", "gs": "KSTB"})
    c.add("Priority Encoder", pe, col=1, select=5, label="KEYENC")
    return c


# ============================================================================ top level
KEY_LAYOUT = [  # (label shown, key code) row by row, like a calculator
    [("7", 7), ("8", 8), ("9", 9), ("/", 0xD)],
    [("4", 4), ("5", 5), ("6", 6), ("x", 0xC)],
    [("1", 1), ("2", 2), ("3", 3), ("-", 0xB)],
    [("C", 0xF), ("0", 0), ("=", 0xE), ("+", 0xA)],
    [None, (".", 0x10)],
]


def place_digit(c, seg7dec, port, ox, oy, label, dp=0):
    """One display digit: SEG7DEC (outputs at x = ox) and a 7-segment display to its right.
    dp: the net lighting its decimal point (0 = never lit)."""
    dec = c.sub(seg7dec, {"PV": port}, pos=(ox, oy))
    disp = c.add("7-Segment Display", {"dp": dp}, pos=(ox + 100, oy), label=label,
                 labelvisible="false")
    return dec, disp


def route_digit(c, dec, disp):
    """Wires from SEG7DEC outputs (east side, a..g top to bottom) to the display pins
    (top row g f a b, bottom row e d c). Each output gets its own riser column and its own
    horizontal track above or below everything, so no wire touches another net."""
    top = ["g", "f", "a", "b"]
    hi = dec.y + dec.end("a")[1]
    lo = dec.y + dec.end("g")[1]
    for k, s in enumerate("abcdefg"):
        ox, oy = dec.x + dec.end(s)[0], dec.y + dec.end(s)[1]
        px, py = disp.x + disp.end(s)[0], disp.y + disp.end(s)[1]
        riser = ox + 20 + 10 * k
        if s in top:
            ty = min(hi, disp.y) - 20 - 10 * top.index(s)
        else:
            ty = max(lo, disp.y + 60) + 20 + 10 * ["e", "d", "c"].index(s)
        net = f"seg_{dec.x}_{dec.y}_{s}"
        pts = [(ox, oy), (riser, oy), (riser, ty), (px, ty), (px, py)]
        for a, b2 in zip(pts, pts[1:]):
            if a != b2:
                c.wires.append((a, b2, net))


def MAIN(b, roms):
    c = Circuit("main")
    bold = lambda n: "SansSerif bold %d" % n  # noqa: E731
    c.text(700, 40, "CALC-8  -  a calculator running on an 8-bit CPU", font=bold(22))
    c.text(700, 66, "Run: Simulate > Auto-Tick Frequency 1 kHz or more, Simulate > Auto-Tick Enabled; "
                    "click the keys with the Poke Tool (hand). Program: set the 'Reset value' of "
                    "the POLL and FP pins, then Simulate > Reset Simulation.")
    # ---- keypad (left edge)
    c.text(215, 110, "KEYPAD", font=bold(16))
    for r, row in enumerate(KEY_LAYOUT):
        for col, key in enumerate(row):
            if key is None:
                continue
            lab, code = key
            x, y = 80 + 90 * col, 150 + 60 * r
            c.add("Button", {"out": f"K{code}"}, pos=(x, y), label=f"KEY_{code:X}",
                  labelvisible="false")
            c.text(x - 10, y - 16, lab, font=bold(16))
    c.sub(b["KEYPAD"], {**{f"K{i}": f"K{i}" for i in range(NKEYS)}, "KEY": "KEY",
                        "KSTB": "KSTB"}, pos=(330, 480))
    c.text(280, 460, "priority encoder", font="SansSerif plain 12")
    # ---- clock, mode pins, CPU
    c.add("Clock", {"out": "CLK"}, pos=(560, 150), label="SYSCLK")
    c.inp("POLL", 1, pos=(510, 225))
    c.inp("MICRO", 1, pos=(510, 270))
    c.inp("FP", 1, pos=(510, 315))
    for k, line in enumerate(["POLL: 0 = interrupt program, 1 = polling program",
                              "FP: 1 = floating-point program (POLL is then ignored)",
                              "(set the Reset value, then Simulate > Reset Simulation)",
                              "MICRO: 0 = hardwired control, 1 = microprogrammed",
                              "(control ROM; it may be poked while running)"]):
        c.text(590, 350 + 17 * k, line, font="SansSerif plain 12")
    c.sub(b["CPU"], {"CLK": "CLK", "ROMD": "ROMD", "KEY": "KEY", "KSTB": "KSTB", "PC": "PC",
                     "UCODE": "MICRO",
                     **{f"P{i}": f"P{i}" for i in range(NPORTS)}, "FA": "FA", "FB": "FB",
                     "BUSY": "BUSY", "HALTED": "HALTED", "SLEEP": "SLEEP", "IE": "IE"},
          pos=(900, 150))
    c.text(835, 125, "CPU", font=bold(16))
    # ---- program ROMs
    c.text(740, 560, "PROGRAM ROMs  1024 x 16", font=bold(14))
    c.add("Bit Extender", {"in": "PC", "out": "ROMA"}, pos=(560, 660), in_width=8,
          out_width=10, type="zero")
    c.add("ROM", {"A": "ROMA", "D": "ROMI"}, pos=(620, 600), addrWidth=10, dataWidth=16,
          label="ROM_INT", contents=rom_contents(roms["int"], 10, 16))
    c.add("ROM", {"A": "ROMA", "D": "ROMP"}, pos=(620, 870), addrWidth=10, dataWidth=16,
          label="ROM_POLL", contents=rom_contents(roms["poll"], 10, 16))
    c.add("ROM", {"A": "ROMA", "D": "ROMF"}, pos=(620, 1140), addrWidth=10, dataWidth=16,
          label="ROM_FP", contents=rom_contents(roms["fp"], 10, 16))
    c.merge("PROGS", ["POLL", "FP"], pos=(1100, 960))
    c.add("Multiplexer", {"in0": "ROMI", "in1": "ROMP", "in2": "ROMF", "in3": "ROMF",
                          "sel": "PROGS", "out": "ROMD"}, pos=(1200, 820), select=2, width=16,
          label="PROGSEL")
    # ---- displays: five result digits (ports 8 7 0 1 2) with leading-zero blanking and a
    # decimal point (port 9), three remainder digits (ports 6 3 4) under the last three
    X0 = 1250
    digits = []
    c.text(X0 + 840, 90, "RESULT", font=bold(18))
    c.sub(b["LZBLANK"], {**{f"V{j}": f"P{p}" for j, p in zip(range(4, -1, -1), RESULT_PORTS)},
                         "DPC": "P9", **{f"Q{j}": f"RV{j}" for j in range(5)},
                         **{f"DP{j}": f"DP{j}" for j in range(5)}}, pos=(X0 + 270, 760))
    c.text(X0 + 310, 735, "leading-zero blanking, decimal point", font="SansSerif plain 12")
    for i in range(5):
        digits.append(place_digit(c, b["SEG7DEC"], f"RV{4 - i}", X0 + 140 + 300 * i, 170,
                                  f"RES{4 - i}", dp=f"DP{4 - i}"))
    c.text(X0 + 1140, 390, "REMAINDER", font=bold(18))
    for i, port in enumerate(("P6", "P3", "P4")):
        digits.append(place_digit(c, b["SEG7DEC"], port, X0 + 140 + 300 * (i + 2), 470,
                                  f"REM{2 - i}"))
    # ---- status lamps, BUSY counter, PC
    SX = 3000
    c.text(SX + 300, 120, "STATUS", font=bold(16))
    c.split("P5", [(f"ST{i}", 1) for i in range(5)] + [(None, 3)], pos=(SX, 170))
    for i, (name, sym, word) in enumerate([("MINUS", "-", "minus"), ("ERROR", "E", "error"),
                                           ("LESS", "<", "less"), ("EQUAL", "=", "equal"),
                                           ("GREATER", ">", "greater")]):
        c.add("LED", {"in": f"ST{i}"}, pos=(SX + 300, 170 + 40 * i), label=name,
              labelvisible="false")
        c.text(SX + 345, 175 + 40 * i, sym, font=bold(18))
        c.text(SX + 390, 175 + 40 * i, word, font="SansSerif plain 13")
    c.text(SX + 335, 420, "BUSY cycles (hex)", font=bold(14))
    c.split("BUSY", [(f"BZ{i}", 4) for i in range(4)], pos=(SX, 450))
    for i in range(4):
        c.add("Hex Digit Display", {"d": f"BZ{3 - i}", "dp": 0}, pos=(SX + 260 + 50 * i, 560),
              label=f"BUSY{3 - i}", labelvisible="false")
    c.text(SX + 195, 660, "PC (hex)", font=bold(14))
    c.split("PC", [("PCL", 4), ("PCH", 4)], pos=(SX, 690))
    c.add("Hex Digit Display", {"d": "PCH", "dp": 0}, pos=(SX + 170, 800), label="PCHI",
          labelvisible="false")
    c.add("Hex Digit Display", {"d": "PCL", "dp": 0}, pos=(SX + 220, 800), label="PCLO",
          labelvisible="false")
    for i, (net, lab) in enumerate((("IE", "INT_ENABLED"), ("SLEEP", "WAITING"),
                                    ("HALTED", "HALT"))):
        c.add("LED", {"in": net}, pos=(SX + 110, 900 + 40 * i), label=lab + "_LAMP",
              labelvisible="false")
        c.text(SX + 200, 905 + 40 * i, {"IE": "interrupts enabled", "SLEEP": "WAIT (asleep)",
                                         "HALTED": "halted"}[net], font="SansSerif plain 12")
    # ---- FPU registers (IEEE half precision, hex)
    for r, (reg, y) in enumerate((("FA", 1100), ("FB", 1400))):
        c.text(SX + 335, y - 30, f"FPU register {reg} (hex)", font=bold(14))
        c.split(reg, [(f"{reg}Z{i}", 4) for i in range(4)], pos=(SX, y))
        for i in range(4):
            c.add("Hex Digit Display", {"d": f"{reg}Z{3 - i}", "dp": 0},
                  pos=(SX + 260 + 50 * i, y + 110), label=f"{reg}{3 - i}", labelvisible="false")
    return c, digits


def TESTBENCH(b):
    """Headless test bench: program ROM 'PROG' and key script ROM 'KEYS' (loaded by the
    harness), a cycle counter that addresses the key script, and a 'halt' output."""
    c = Circuit("TESTBENCH")
    c.add("Clock", {"out": "CLK"}, col=0, label="TBCLOCK")
    c.add("Counter", {"D": 0, "CLK": "CLK", "CLR": 0, "LD": 0, "UD": 1, "EN": 1, "Q": "CYC"},
          col=1, width=16, max="0xffff", label="CYCLES")
    c.add("ROM", {"A": "CYC", "D": "KEYW"}, col=2, addrWidth=16, dataWidth=8, label="KEYS")
    c.split("KEYW", [("KEY", 5), ("KSTB", 1), (None, 2)], col=3)
    c.add("Bit Extender", {"in": "PC", "out": "ROMA"}, col=3, in_width=8, out_width=10,
          type="zero")
    c.add("ROM", {"A": "ROMA", "D": "ROMD"}, col=4, addrWidth=10, dataWidth=16, label="PROG")
    c.inp("UCODE", 1, col=4)
    c.sub(b["CPU"], {"CLK": "CLK", "ROMD": "ROMD", "KEY": "KEY", "KSTB": "KSTB", "PC": "PC",
                     "UCODE": "UCODE", "HALTED": "HALTED"}, col=5)
    c.out("halt", 1, net="HALTED")
    return c


def TB_SP(b):
    """Sequential test bench for SPCOUNTER: stimulus ROM 'STIM' (bit0 EN, bit1 PUSH)."""
    c = Circuit("TB_SP")
    c.add("Clock", {"out": "CLK"}, col=0, label="SPCLOCK")
    c.gate("NOT", "CLK", "NCLK", col=0)
    c.add("Counter", {"D": 0, "CLK": "CLK", "CLR": 0, "LD": 0, "UD": 1, "EN": 1, "Q": "CYC"},
          col=1, width=8, max="0xff", label="SPCYC")
    c.add("ROM", {"A": "CYC", "D": "STW"}, col=2, addrWidth=8, dataWidth=2, label="STIM")
    c.split("STW", [("EN", 1), ("PUSH", 1)], col=3)
    c.sub(b["SPCOUNTER"], {"EN": "EN", "PUSH": "PUSH", "CLK": "NCLK", "SP": "SPV",
                           "SPN": "SPNV"}, col=4)
    c.out("SPOUT", 8, net="SPV")
    c.out("SPNOUT", 8, net="SPNV")
    return c


# ============================================================================ driver
def build_all():
    b = {}
    b["CLA4"] = CLA4()
    b["CLA8"] = CLA8(b["CLA4"])
    b["ADD16"] = ADD16(b["CLA4"])
    b["CMP4"] = CMP4()
    b["CMP8"] = CMP8(b["CMP4"])
    b["SEG7DEC"] = SEG7DEC()
    b["BREC"] = BREC()
    b["PPROW"] = PPROW()
    b["BOOTH8"] = BOOTH8(b["BREC"], b["PPROW"], b["ADD16"])
    # floating-point unit (tools/gen_fpu.py)
    b["ADD24"] = gen_fpu.ADDN(b["CLA4"], 24, "ADD24")
    b["AS16"] = gen_fpu.ADDSUB(b["CLA4"], 16, "AS16")
    b["AS12"] = gen_fpu.ADDSUB(b["CLA4"], 12, "AS12")
    b["CMP16"] = gen_fpu.CMP16(b["CMP4"])
    b["PPROW11"] = PPROW(11, "PPROW11")
    b["BOOTH11"] = gen_fpu.BOOTH11(b["BREC"], b["PPROW11"], b["ADD24"])
    b["DIVROW"] = gen_fpu.DIVROW(b["AS12"])
    b["FROUND"] = gen_fpu.FROUND()
    b["FADDSUB"] = gen_fpu.FADDSUB(b)
    b["FMUL"] = gen_fpu.FMUL(b)
    b["FDIV"] = gen_fpu.FDIV(b)
    b["FCMP"] = gen_fpu.FCMP(b)
    b["ITOF"] = gen_fpu.ITOF(b)
    b["FTOI"] = gen_fpu.FTOI(b)
    b["ADD3"] = gen_fpu.ADD3()
    b["BCD5"] = gen_fpu.BCD5(b["ADD3"])
    b["FPU"] = gen_fpu.FPU(b)
    b["LZBLANK"] = gen_fpu.LZBLANK()
    b["SPCOUNTER"] = SPCOUNTER()
    b["KEYLATCH"] = KEYLATCH()
    b["REGFILE"] = REGFILE()
    b["ALU"] = ALU(b["CLA8"], b["BOOTH8"], b["CMP8"])
    b["CONTROL"] = CONTROL()
    b["MCONTROL"] = MCONTROL()
    b["IOPORTS"] = IOPORTS()
    b["CPU"] = CPU(b)
    b["KEYPAD"] = KEYPAD()
    roms = {k: asm.assemble_file(os.path.join(ROOT, "programs", f"calc_{k}.asm")).image(1024)
            for k in ("int", "poll", "fp")}
    main, digits = MAIN(b, roms)
    b["main"] = main
    b["TESTBENCH"] = TESTBENCH(b)
    b["TB_SP"] = TB_SP(b)
    return b, digits


ORDER = ["main", "CPU", "CONTROL", "MCONTROL", "REGFILE", "ALU", "CLA8", "CLA4", "ADD16", "BOOTH8", "BREC",
         "PPROW", "CMP8", "CMP4", "SEG7DEC", "SPCOUNTER", "KEYLATCH", "IOPORTS", "KEYPAD",
         "FPU", "FADDSUB", "FMUL", "FDIV", "FCMP", "FROUND", "ITOF", "FTOI", "BCD5", "ADD3",
         "BOOTH11", "PPROW11", "DIVROW", "ADD24", "AS16", "AS12", "CMP16", "LZBLANK",
         "TESTBENCH", "TB_SP"]


def check_labels(b):
    """The Logisim editor removes a label equal (ignoring case) to a component or circuit
    name, or to another label in the same circuit. Catch that here."""
    names_file = os.path.join(BUILD, "names.txt")
    if not os.path.exists(names_file):
        out = run_harness(["names", os.path.join(BUILD, "probe.circ")])
        with open(names_file, "w") as f:
            f.write(out)
    with open(names_file) as f:
        reserved = {ln[5:].strip().lower() for ln in f if ln.startswith("NAME ")}
    reserved |= {n.lower() for n in b}
    errors = []
    for cname, circ in b.items():
        seen = {}
        for comp in circ.comps:
            lab = comp.attrs.get("label")
            if not lab:
                continue
            if lab.lower() in reserved:
                errors.append(f"{cname}: label {lab} equals a component/circuit name")
            if lab.lower() in seen:
                errors.append(f"{cname}: label {lab} used twice")
            seen[lab.lower()] = comp
    if errors:
        raise GenError("\n".join(errors))


def ensure_harness():
    cls = os.path.join(BUILD, "LogiHarness.class")
    src = os.path.join(HERE, "harness", "LogiHarness.java")
    if not os.path.exists(cls) or os.path.getmtime(cls) < os.path.getmtime(src):
        os.makedirs(BUILD, exist_ok=True)
        subprocess.run(["javac", "-cp", JAR, "-d", BUILD, src], check=True)


def generate(out_path):
    ensure_harness()
    geo = Geometry()
    for attempt in range(8):
        b, digits = build_all()
        complete = True
        for name in ORDER:
            if not b[name].resolve(geo):
                complete = False
        if complete:
            break
        geo.probe(b)
    else:
        raise GenError("geometry did not converge")
    for name in ORDER:
        c = b[name]
        c.check_nets()
        c.layout()
    for dec, disp in digits:
        route_digit(b["main"], dec, disp)
    check_labels(b)
    xml = project_xml([b[n] for n in ORDER], main="main")
    with open(out_path, "w") as f:
        f.write(xml)
    return b


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", default=os.path.join(ROOT, "calc8.circ"))
    args = ap.parse_args(argv)
    try:
        b = generate(args.output)
    except GenError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    ncomp = sum(len(c.comps) for c in b.values())
    print(f"wrote {args.output}: {len(b)} circuits, {ncomp} components (before stubs/tunnels)")
    out = run_harness(["lint", args.output])
    print(out.strip().splitlines()[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
