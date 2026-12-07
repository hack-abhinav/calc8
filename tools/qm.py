#!/usr/bin/env python3
"""Quine-McCluskey minimisation (prime implicants + exact minimum cover).

Used by gen_circ.py to derive the BCD -> 7-segment decoder equations (don't cares 10..15)
and by the report generator to print K-maps and the derivation.

    python3 tools/qm.py            prints the 7-segment and 2-bit comparator derivations
"""
from itertools import combinations

SEGMENTS = "abcdefg"
# segments lit for digits 0..9 (6 with tail a, 7 without f, 9 with tail d)
DIGIT_SEGS = ["abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg"]


def seg_minterms(seg):
    return [d for d, s in enumerate(DIGIT_SEGS) if seg in s]


def _combine(a, b):
    """Implicants are strings over '01-'; combine if they differ in exactly one fixed bit."""
    diff = 0
    out = []
    for x, y in zip(a, b):
        if x != y:
            if x == "-" or y == "-":
                return None
            diff += 1
            out.append("-")
        else:
            out.append(x)
    return "".join(out) if diff == 1 else None


def prime_implicants(n, ones, dcs=()):
    terms = {format(m, f"0{n}b") for m in list(ones) + list(dcs)}
    primes = set()
    while terms:
        used = set()
        nxt = set()
        tl = sorted(terms)
        for a, b in combinations(tl, 2):
            c = _combine(a, b)
            if c:
                nxt.add(c)
                used.add(a)
                used.add(b)
        primes |= terms - used
        terms = nxt
    return sorted(primes)


def covers(imp, m, n):
    bits = format(m, f"0{n}b")
    return all(i == "-" or i == b for i, b in zip(imp, bits))


def literals(imp):
    return sum(1 for c in imp if c != "-")


def minimum_cover(n, ones, dcs=()):
    """Exact minimum: fewest terms, then fewest literals (exhaustive over prime implicants)."""
    ones = list(ones)
    if not ones:
        return []
    primes = prime_implicants(n, ones, dcs)
    # essential prime implicants first
    chosen = []
    remaining = set(ones)
    for m in ones:
        cov = [p for p in primes if covers(p, m, n)]
        if len(cov) == 1 and cov[0] not in chosen:
            chosen.append(cov[0])
    for p in chosen:
        remaining -= {m for m in ones if covers(p, m, n)}
    rest = [p for p in primes if p not in chosen]
    best = None
    for k in range(0, len(rest) + 1):
        for combo in combinations(rest, k):
            if all(any(covers(p, m, n) for p in combo) for m in remaining):
                cost = (k, sum(literals(p) for p in combo))
                if best is None or cost < best[0]:
                    best = (cost, combo)
        if best is not None:
            break
    return sorted(chosen + list(best[1]), key=lambda p: (literals(p), p))


def term_str(imp, names):
    lits = []
    for c, v in zip(imp, names):
        if c == "1":
            lits.append(v)
        elif c == "0":
            lits.append(v + "'")
    return "".join(lits) if lits else "1"


def sop_str(cover, names):
    return " + ".join(term_str(t, names) for t in cover) if cover else "0"


def term_literals(imp, names):
    """[('W', True), ('X', False) ...]  True = complemented"""
    return [(v, c == "0") for c, v in zip(imp, names) if c != "-"]


def seven_segment_equations():
    names = ["W", "X", "Y", "Z"]  # W = D3 (MSB) ... Z = D0
    dcs = list(range(10, 16))
    return {s: minimum_cover(4, seg_minterms(s), dcs) for s in SEGMENTS}, names


def kmap_4(ones, dcs=()):
    """Text K-map, rows WX (00 01 11 10), columns YZ (00 01 11 10)."""
    gray = ["00", "01", "11", "10"]
    lines = ["WX\\YZ  00  01  11  10"]
    for r in gray:
        row = []
        for c in gray:
            m = int(r + c, 2)
            row.append("1" if m in ones else ("x" if m in dcs else "0"))
        lines.append(f"  {r}    " + "   ".join(row))
    return "\n".join(lines)


def comparator_2bit():
    """2-bit magnitude comparator A1A0 vs B1B0: minterm order A1 A0 B1 B0."""
    gt, eq, lt = [], [], []
    for m in range(16):
        a, b = m >> 2, m & 3
        (gt if a > b else lt if a < b else eq).append(m)
    names = ["A1", "A0", "B1", "B0"]
    return {"GT": (gt, minimum_cover(4, gt)), "EQ": (eq, minimum_cover(4, eq)),
            "LT": (lt, minimum_cover(4, lt))}, names


def main():
    eqs, names = seven_segment_equations()
    print("BCD -> 7-segment, inputs W X Y Z (W = MSB), don't cares 10..15")
    for s in SEGMENTS:
        print(f"\nsegment {s}: minterms {seg_minterms(s)}")
        print(kmap_4(seg_minterms(s), range(10, 16)))
        print(f"  {s} = {sop_str(eqs[s], names)}")
    cmp_eqs, cn = comparator_2bit()
    print("\n2-bit comparator (A1 A0 B1 B0)")
    for k, (ms, cov) in cmp_eqs.items():
        print(f"\n{k}: minterms {ms}")
        print(kmap_4(ms).replace("WX\\YZ", "A1A0\\B1B0"))
        print(f"  {k} = {sop_str(cov, cn)}")


if __name__ == "__main__":
    main()
