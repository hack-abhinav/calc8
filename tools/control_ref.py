#!/usr/bin/env python3
"""Reference model of the hardwired control unit: control lines as a function of IR and flags.

This is the control-signal table of the report written as code; tests compare the CONTROL
subcircuit against it for every 16-bit instruction word.

    python3 tools/control_ref.py      prints the control-signal table (one row per instruction)
"""
SIGNALS = ["RW", "WSEL", "RSA", "RSB", "WB", "FW", "MW", "MADDR", "MDATA", "SPEN", "SPPUSH",
           "PCSEL", "SETIE", "CLRIE", "SETSLEEP", "CLRSLEEP", "SETHALT", "INOP", "OUTW"]
WIDTH = {"WSEL": 3, "RSA": 3, "RSB": 3, "WB": 3, "MADDR": 2, "MDATA": 2, "PCSEL": 2}

# encodings of the multi-bit selects
WB_NAMES = {0: "ALU", 1: "imm8", 2: "RAM", 3: "key", 4: "status"}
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
        elif n1 == 0xF:
            if ir & 1:                  # HALT
                s.update(SETHALT=1)
            else:                       # WAIT
                s.update(SETSLEEP=1, SETIE=1)
    return s


TABLE_ROWS = [
    ("NOP", 0x0000), ("LDI", 0x1000), ("LD", 0x2000), ("ST", 0x3000), ("ADD", 0x4000),
    ("SUB", 0x5000), ("AND", 0x6000), ("OR", 0x7000), ("XOR", 0x8000), ("NOT/SHL/SHR/MOV", 0x9000),
    ("MUL", 0xA000), ("CMP", 0xB000), ("JMP", 0xC000), ("Bcc taken", None), ("Bcc not taken", None),
    ("CALL", 0xE000), ("RET", 0xE100), ("RETI", 0xE200), ("PUSH", 0xE300), ("POP", 0xE400),
    ("EI", 0xE500), ("DI", 0xE600), ("INT (internal)", 0xE7F0), ("IN", 0xF000), ("OUT", 0xF010),
    ("STAT", 0xF020), ("WAIT", 0xF0FE), ("HALT", 0xF0FF),
]
SHOWN = ["RW", "WB", "WSEL", "RSA", "FW", "MW", "MADDR", "MDATA", "SPEN", "SPPUSH", "PCSEL",
         "SETIE", "CLRIE", "SETSLEEP", "CLRSLEEP", "SETHALT", "INOP", "OUTW"]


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
                cells.append("d" if (name in ("ST", "OUT")) else "a")
            else:
                cells.append(str(v) if v else ".")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(table_markdown())
