#!/usr/bin/env python3
"""Print the computed tables used in docs/report.md, so every number in the report can be
reproduced. All tables come from the same models the tests use.

    python3 tools/report_tables.py [booth|div|sp|busy|control|kmaps|all]
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tests"))
import asm  # noqa: E402
import control_ref  # noqa: E402
import qm  # noqa: E402
import sim  # noqa: E402


def bits(v, n):
    return format(v & ((1 << n) - 1), f"0{n}b")


# ------------------------------------------------------------------ Booth (mirrors BOOTH8)
def booth_digit(yh, ym, yl):
    return {0b000: 0, 0b001: 1, 0b010: 1, 0b011: 2, 0b100: -2, 0b101: -1, 0b110: -1,
            0b111: 0}[(yh << 2) | (ym << 1) | yl]


def booth(x=12, y=9):
    yb = [(y >> i) & 1 for i in range(8)] + [0, 0]
    trip = [(yb[1], yb[0], 0), (yb[3], yb[2], yb[1]), (yb[5], yb[4], yb[3]),
            (yb[7], yb[6], yb[5]), (0, 0, yb[7])]
    out = [f"X (multiplicand) = {x} = {bits(x, 8)},  Y (multiplier) = {y} = {bits(y, 8)}", "",
           "| group i | y(2i+1) y(2i) y(2i-1) | digit | ONE TWO NEG | row value | "
           "10-bit row V = (ONE?X:TWO?2X:0) xor NEG |",
           "|---|---|---|---|---|---|"]
    rows = []
    total = 0
    for i, (h, m, lo) in enumerate(trip):
        d = booth_digit(h, m, lo)
        one, two, neg = m ^ lo, int((h and not m and not lo) or (not h and m and lo)), h
        mag = x if one else (2 * x if two else 0)
        v = (mag ^ (0x1FF if neg else 0)) & 0x1FF | (neg << 9)
        rows.append((i, v, neg))
        total += d * x * 4 ** i
        out.append(f"| {i} | {h} {m} {lo} | {d:+d} | {one} {two} {neg} | "
                   f"{d:+d} x {x} x 4^{i} = {d * x * 4 ** i:+d} | {bits(v, 10)} |")
    out += ["", f"Sum of row values = {total} (= {x} x {y})", "",
            "The rows as the 16-bit adder operands (row i shifted left 2i, sign-extended to bit 15;",
            "the +1 that completes the two's complement of a negative row i-1 sits at bit 2i-2):",
            "", "```"]
    s = 0
    for i, v, neg in rows:
        op = 0
        for p in range(16):
            if p < 2 * i:
                b = rows[i - 1][2] if p == 2 * i - 2 else 0
            elif p <= 2 * i + 9:
                b = (v >> (p - 2 * i)) & 1
            else:
                b = (v >> 9) & 1
            op |= b << p
        s = (s + op) & 0xFFFF
        out.append(f"OP{i}  {bits(op, 16)}   ({op if op < 32768 else op - 65536:+d})")
    out += [f"sum  {bits(s, 16)}   = {s}" + ("   (low 8 bits 0x%02x, C = %d)" % (s & 0xFF, int(s > 255))),
            "```"]
    assert s == x * y
    return "\n".join(out)


# ------------------------------------------------------------------ restoring division
def division(a=100, b=7):
    """Mirrors the div routine of programs/calc_core.asm step by step."""
    out = [f"A = {a} = {bits(a, 8)} (dividend, shifted out of the quotient register), "
           f"B = {b} = {bits(b, 8)}", "",
           "| step | R (remainder) after shift-in | R - B | borrow? | action | Q (quotient bits so far) |",
           "|---|---|---|---|---|---|"]
    r, q = 0, a
    for step in range(8):
        hi = r >> 7
        r = (r << 1) & 0xFF
        dbit = q >> 7
        q = (q << 1) & 0xFF
        r |= dbit
        full = (hi << 8) | r
        trial = full - b
        if trial >= 0:
            r = trial & 0xFF
            q |= 1
            act = "keep, q=1"
        else:
            act = "restore, q=0"
        out.append(f"| {step + 1} | {full} ({bits(full, 9)}) | {trial} | "
                   f"{'yes' if trial < 0 else 'no'} | {act} | {bits(q, 8)} |")
    out += ["", f"Quotient = {q}, remainder = {r}   ({a} = {b} x {q} + {r})"]
    assert (q, r) == divmod(a, b)
    return "\n".join(out)


# ------------------------------------------------------------------ SP counter
def sp_tables():
    out = ["State table of a 3-bit slice (the 8-bit counter has the same structure). "
           "Q is what the flip-flops hold, SP = NOT Q.", "",
           "| SP | Q2 Q1 Q0 | PUSH (EN=1, PUSH=1): next SP / next Q | POP (EN=1, PUSH=0): next SP / next Q |"
           " hold (EN=0) |",
           "|---|---|---|---|---|"]
    for sp in range(7, -1, -1):
        q = (~sp) & 7
        push_sp, pop_sp = (sp - 1) & 7, (sp + 1) & 7
        out.append(f"| {sp} | {bits(q, 3)} | {push_sp} / {bits(~push_sp & 7, 3)} | "
                   f"{pop_sp} / {bits(~pop_sp & 7, 3)} | {sp} / {bits(q, 3)} |")
    out += ["", "D flip-flop excitation table (D = next state), and the toggle condition used:", "",
            "| Q(t) | Q(t+1) | D | T = Q(t) xor Q(t+1) |", "|---|---|---|---|"]
    for a in (0, 1):
        for b in (0, 1):
            out.append(f"| {a} | {b} | {b} | {a ^ b} |")
    out += ["", "Excitation for the 3-bit slice, Q counting up on PUSH and down on POP "
            "(D inputs = next Q):", "",
            "| Q2 Q1 Q0 | EN PUSH | D2 D1 D0 | T2 T1 T0 |", "|---|---|---|---|"]
    for q in range(8):
        for en, push in ((1, 1), (1, 0)):
            nq = (q + 1) & 7 if push else (q - 1) & 7
            t = q ^ nq
            out.append(f"| {bits(q, 3)} | {en} {push} | {bits(nq, 3)} | {bits(t, 3)} |")
    return "\n".join(out)


# ------------------------------------------------------------------ BUSY measurement
def busy():
    from demos import DEMOS, FIRST_KEY, KEY_SPACING
    roms = {b: asm.assemble_file(os.path.join(ROOT, "programs", f"calc_{b}.asm")).image()
            for b in ("int", "poll")}
    out = ["| demo | keys | cycles | BUSY interrupt build | BUSY polling build | "
           "CPU busy (interrupt) |", "|---|---|---|---|---|---|"]
    tot = [0, 0, 0]
    for name, keys, *_ in DEMOS:
        sched = sim.schedule(sim.parse_keys(keys), FIRST_KEY, KEY_SPACING)
        n = max(sched) + KEY_SPACING
        bi = sim.run(roms["int"], sched, n).busy
        bp = sim.run(roms["poll"], sched, n).busy
        tot = [tot[0] + n, tot[1] + bi, tot[2] + bp]
        out.append(f"| {name} | `{keys}` | {n} | {bi} | {bp} | {100 * bi / n:.0f} % |")
    out.append(f"| **all** | | {tot[0]} | {tot[1]} | {tot[2]} | {100 * tot[1] / tot[0]:.0f} % |")
    return "\n".join(out)


def busy_timeline():
    """BUSY sampled every 50 cycles for 12 x 9 in both builds."""
    from demos import FIRST_KEY, KEY_SPACING
    roms = {b: asm.assemble_file(os.path.join(ROOT, "programs", f"calc_{b}.asm")).image()
            for b in ("int", "poll")}
    sched = sim.schedule(sim.parse_keys("1 2 * 9 ="), FIRST_KEY, KEY_SPACING)
    cpus = {b: sim.CPU(roms[b]) for b in roms}
    out = ["| cycle | key pressed in this interval | BUSY interrupt | BUSY polling |",
           "|---|---|---|---|"]
    keys = {c: k for c, k in sched.items()}
    for c in range(0, 2020):
        for cpu in cpus.values():
            cpu.step(keys.get(c))
        if (c + 1) % 100 == 0:
            pressed = [f"{k:X}" for kc, k in keys.items() if c + 1 - 100 <= kc < c + 1]
            out.append(f"| {c + 1} | {' '.join(pressed) or '-'} | {cpus['int'].busy} | "
                       f"{cpus['poll'].busy} |")
    return "\n".join(out)


# ------------------------------------------------------------------ K-maps
def kmaps():
    import io
    from contextlib import redirect_stdout
    f = io.StringIO()
    with redirect_stdout(f):
        qm.main() if hasattr(qm, "main") else None
    return f.getvalue()


def main(argv):
    what = argv[0] if argv else "all"
    parts = {"booth": booth, "div": division, "sp": sp_tables, "busy": busy,
             "timeline": busy_timeline, "control": control_ref.table_markdown}
    for k, fn in parts.items():
        if what in (k, "all"):
            print(f"\n## {k}\n")
            print(fn())


if __name__ == "__main__":
    main(sys.argv[1:])
