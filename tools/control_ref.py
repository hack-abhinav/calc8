#!/usr/bin/env python3
"""Reference model of the hardwired control unit: control lines as a function of IR and flags.

This is the control-signal table of the report written as code; tests compare the CONTROL
subcircuit against it for every 16-bit instruction word.

    python3 tools/control_ref.py        prints the control-signal table (one row per instruction)
    python3 tools/control_ref.py micro  prints the microcode of the microprogrammed unit
"""
SIGNALS = ["RW", "WSEL", "RSA", "RSB", "WB", "FW", "MW", "MADDR", "MDATA", "SPEN", "SPPUSH",
           "PCSEL", "SETIE", "CLRIE", "SETSLEEP", "CLRSLEEP", "SETHALT", "INOP", "OUTW",
           "FLDW", "FOPW"]
WIDTH = {"WSEL": 3, "RSA": 3, "RSB": 3, "WB": 3, "MADDR": 2, "MDATA": 2, "PCSEL": 2}

# encodings of the multi-bit selects
WB_NAMES = {0: "ALU", 1: "imm8", 2: "RAM", 3: "key", 4: "status", 5: "FPU"}
MADDR_NAMES = {0: "imm8", 1: "SP", 2: "SP+1"}
MDATA_NAMES = {0: "Rs", 1: "PC+1", 2: "PC"}
PCSEL_NAMES = {0: "PC+1", 1: "imm8", 2: "RAM"}


def control(ir, fz=0, fc=0, fg=0):
    op = ir >> 12
    d = (ir >> 8) & 7
    a = (ir >> 4) & 7
    b = ir & 7
    n1 = (ir >> 4) & 0xF
    s = {k: 0 for k in SIGNALS}
    s["WSEL"], s["RSA"], s["RSB"] = d, a, b
    if op == 0x1:                       # LDI
        s.update(RW=1, WB=1)
    elif op == 0x2:                     # LD
        s.update(RW=1, WB=2)
    elif op == 0x3:                     # ST
        s.update(MW=1, RSA=d)
    elif 0x4 <= op <= 0xA:              # ADD SUB AND OR XOR unary MUL
        s.update(RW=1, FW=1)
    elif op == 0xB:                     # CMP
        s.update(FW=1)
    elif op == 0xC:                     # JMP
        s.update(PCSEL=1)
    elif op == 0xD:                     # conditional branch
        taken = (fz, 1 - fz, fc, 1 - fc, fg, 0, 0, 0)[d]
        s.update(PCSEL=1 if taken else 0)
    elif op == 0xE:
        if d == 0:                      # CALL
            s.update(MW=1, MADDR=1, MDATA=1, SPEN=1, SPPUSH=1, PCSEL=1)
        elif d == 1:                    # RET
            s.update(MADDR=2, SPEN=1, PCSEL=2)
        elif d == 2:                    # RETI
            s.update(MADDR=2, SPEN=1, PCSEL=2, SETIE=1)
        elif d == 3:                    # PUSH Rs (s in IR[6:4])
            s.update(MW=1, MADDR=1, SPEN=1, SPPUSH=1)
        elif d == 4:                    # POP Rd (d in IR[6:4])
            s.update(RW=1, WB=2, WSEL=a, MADDR=2, SPEN=1)
        elif d == 5:                    # EI
            s.update(SETIE=1)
        elif d == 6:                    # DI
            s.update(CLRIE=1)
        else:                           # INT word
            s.update(MW=1, MADDR=1, MDATA=2, SPEN=1, SPPUSH=1, PCSEL=1, CLRIE=1, CLRSLEEP=1)
    elif op == 0xF:
        if n1 == 0x0:                   # IN
            s.update(RW=1, WB=3, INOP=1)
        elif n1 == 0x1:                 # OUT
            s.update(OUTW=1, RSA=d)
        elif n1 == 0x2:                 # STAT
            s.update(RW=1, WB=4)
        elif n1 == 0x3:                 # FLD x, Rs: FPU byte <- Rs
            s.update(FLDW=1, RSA=d)
        elif n1 == 0x4:                 # FRD Rd, x: Rd <- FPU byte or digit
            s.update(RW=1, WB=5)
        elif n1 == 0x5:                 # FOP: FPU operation, FPU flags
            s.update(FOPW=1, FW=1)
        elif n1 == 0xF:
            if ir & 1:                  # HALT
                s.update(SETHALT=1)
            else:                       # WAIT
                s.update(SETSLEEP=1, SETIE=1)
    return s


# ---------------------------------------------------------------- microprogrammed version
# The CPU is single-cycle, so each instruction is one microinstruction: the control store
# (MCONTROL's ROM, 512 x 24) is addressed by a mapping of the instruction word, and the
# microword fields drive the control lines. Three small pieces of logic stay outside the ROM:
# the register-field routing (WSEL = d or a, RSA = a or d), and the branch-condition test,
# enabled by the microword's BR bit (PCSEL bit 0 |= BR AND condition).
#
# Address (9 bits): [8:5] opcode, [4:1] SUB = IR[7:4] for opcode F, else IR[11:8], [0] IR[0].
UFIELDS = [("RW", 1), ("WSELA", 1), ("RSAD", 1), ("WB", 3), ("FW", 1), ("MW", 1),
           ("MADDR", 2), ("MDATA", 2), ("SPEN", 1), ("SPPUSH", 1), ("PCSEL", 2), ("BR", 1),
           ("SETIE", 1), ("CLRIE", 1), ("SETSLEEP", 1), ("CLRSLEEP", 1), ("SETHALT", 1),
           ("INOP", 1), ("OUTW", 1), ("FLDW", 1), ("FOPW", 1)]
UWIDTH = sum(w for _, w in UFIELDS)       # 26 bits
UADDR_BITS = 9


def uaddr(ir):
    """Control-store address of an instruction word (what MCONTROL's mapping logic forms)."""
    op = ir >> 12
    sub = (ir >> 4) & 0xF if op == 0xF else (ir >> 8) & 0xF
    return (op << 5) | (sub << 1) | (ir & 1)


def microword_fields(addr):
    """Microword for one control-store address, derived from control(): a representative
    instruction is built with distinct register fields, so the routing bits can be read off."""
    op, sub, ir0 = addr >> 5, (addr >> 1) & 0xF, addr & 1
    if op == 0xF:                       # SUB is IR[7:4]; pick a d field unlike a
        a = sub & 7
        d = 5 if a != 5 else 3
        ir = (op << 12) | (d << 8) | (sub << 4) | ir0
    else:                               # SUB is IR[11:8]; pick an a field unlike d
        d = sub & 7
        a = 6 if d != 6 else 5
        ir = (op << 12) | (sub << 8) | (a << 4) | ir0
    flagsets = [(z, c, g) for z in (0, 1) for c in (0, 1) for g in (0, 1)]
    outs = [control(ir, *f) for f in flagsets]
    base = control(ir, 0, 0, 0)
    f = {k: base[k] for k, _ in UFIELDS if k in base}
    f["BR"] = int(len({o["PCSEL"] for o in outs}) > 1)
    if f["BR"]:
        f["PCSEL"] = 0
    # routing: WSEL is d or a, RSA is a or d (d != a in the representative word)
    f["WSELA"] = int(base["WSEL"] == a)
    f["RSAD"] = int(base["RSA"] == d)
    return f


def microword(addr):
    f = microword_fields(addr)
    w, pos = 0, 0
    for k, n in UFIELDS:
        w |= f[k] << pos
        pos += n
    return w


def microcode():
    return [microword(a) for a in range(1 << UADDR_BITS)]


def micro_control(ir, fz=0, fc=0, fg=0, code=None):
    """What MCONTROL computes: mapping -> control store -> fields + routing + branch test."""
    w = (code or microcode())[uaddr(ir)]
    f, pos = {}, 0
    for k, n in UFIELDS:
        f[k] = (w >> pos) & ((1 << n) - 1)
        pos += n
    d, a, b = (ir >> 8) & 7, (ir >> 4) & 7, ir & 7
    cond = (fz, 1 - fz, fc, 1 - fc, fg, 0, 0, 0)[d]
    s = {k: f[k] for k in SIGNALS if k in f}
    s["WSEL"] = a if f["WSELA"] else d
    s["RSA"] = d if f["RSAD"] else a
    s["RSB"] = b
    s["PCSEL"] = f["PCSEL"] | (f["BR"] & cond)
    return s


TABLE_ROWS = [
    ("NOP", 0x0000), ("LDI", 0x1000), ("LD", 0x2000), ("ST", 0x3000), ("ADD", 0x4000),
    ("SUB", 0x5000), ("AND", 0x6000), ("OR", 0x7000), ("XOR", 0x8000), ("NOT/SHL/SHR/MOV", 0x9000),
    ("MUL", 0xA000), ("CMP", 0xB000), ("JMP", 0xC000), ("Bcc taken", None), ("Bcc not taken", None),
    ("CALL", 0xE000), ("RET", 0xE100), ("RETI", 0xE200), ("PUSH", 0xE300), ("POP", 0xE400),
    ("EI", 0xE500), ("DI", 0xE600), ("INT (internal)", 0xE7F0), ("IN", 0xF000), ("OUT", 0xF010),
    ("STAT", 0xF020), ("FLD", 0xF030), ("FRD", 0xF040), ("FOP (FADD...)", 0xF050),
    ("WAIT", 0xF0FE), ("HALT", 0xF0FF),
]
SHOWN = ["RW", "WB", "WSEL", "RSA", "FW", "MW", "MADDR", "MDATA", "SPEN", "SPPUSH", "PCSEL",
         "SETIE", "CLRIE", "SETSLEEP", "CLRSLEEP", "SETHALT", "INOP", "OUTW", "FLDW", "FOPW"]


def table_markdown():
    names = {"WB": WB_NAMES, "MADDR": MADDR_NAMES, "MDATA": MDATA_NAMES, "PCSEL": PCSEL_NAMES}
    lines = ["| Instruction | " + " | ".join(SHOWN) + " |",
             "|---|" + "---|" * len(SHOWN)]
    for name, ir in TABLE_ROWS:
        if name == "Bcc taken":
            s = control(0xD000, fz=1)
        elif name == "Bcc not taken":
            s = control(0xD000, fz=0)
        else:
            s = control(ir)
        cells = []
        for k in SHOWN:
            v = s[k]
            if k in names:
                active = {"WB": s["RW"], "MADDR": s["MW"] or s["SPEN"], "MDATA": s["MW"],
                          "PCSEL": 1}[k]
                cells.append(names[k][v] if active else "-")
            elif k == "WSEL":
                cells.append(("a" if s["WSEL"] == 0 and ir == 0xE400 else "d") if s["RW"] else "-")
            elif k == "RSA":
                cells.append("d" if (name in ("ST", "OUT", "FLD")) else "a")
            else:
                cells.append(str(v) if v else ".")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def micro_table_markdown():
    """One row per instruction: control-store address and microword, with its fields."""
    shown = [k for k, _ in UFIELDS]
    lines = ["| Instruction | address | microword | " + " | ".join(shown) + " |",
             "|---|---|---|" + "---|" * len(shown)]
    rows = [(n, ir) for n, ir in TABLE_ROWS if ir is not None]
    rows.insert(13, ("Bcc (BEQ)", 0xD000))
    code = microcode()
    for name, ir in rows:
        a = uaddr(ir)
        f = microword_fields(a)
        cells = [str(f[k]) if f[k] else "." for k in shown]
        lines.append(f"| {name} | {a:03x} | {code[a]:06x} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    import sys
    print(micro_table_markdown() if sys.argv[1:] == ["micro"] else table_markdown())
