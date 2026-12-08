"""circlib: a small netlist -> Logisim-evolution .circ writer used by gen_circ.py.

A Circuit is a list of components whose ports are connected to *named nets*. When the file
is written every connected port gets a short wire stub ending in a Tunnel labelled with the
net name (same label = same net in Logisim), or ending in a Constant for literal values.

Port positions are never guessed: for every distinct (component type, attributes) pair the
generator places one instance in a probe file, asks Logisim for the real port offsets
(tools/harness/LogiHarness dump) and caches the answer in build/geometry.json.

Static checks done here, before Logisim ever sees the file:
  * every net has exactly one driver and at least one reader (pins/splitters count as both)
  * all ports on one net have the same bit width
  * no two different nets touch the same grid point, and no wire runs over a foreign point
"""
import json
import os
import re
import subprocess
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, "build")
JAR = os.environ.get(
    "LOGISIM_JAR",
    "/Applications/Logisim-evolution.app/Contents/app/logisim-evolution-5.1.0-all.jar")
CACHE = os.path.join(BUILD, "geometry.json")

LIB_ID = {"Wiring": "0", "Gates": "1", "Plexers": "2", "Arithmetic": "3", "Memory": "4",
          "I/O": "5", "Base": "8"}
KIND_LIB = {}
for _k in ["Pin", "Tunnel", "Splitter", "Constant", "Clock", "Probe", "Bit Extender"]:
    KIND_LIB[_k] = "Wiring"
for _k in ["AND Gate", "OR Gate", "NAND Gate", "NOR Gate", "XOR Gate", "XNOR Gate", "NOT Gate",
           "Buffer"]:
    KIND_LIB[_k] = "Gates"
for _k in ["Multiplexer", "Decoder", "Priority Encoder"]:
    KIND_LIB[_k] = "Plexers"
KIND_LIB["Adder"] = "Arithmetic"
for _k in ["Register", "Counter", "ROM", "RAM", "D Flip-Flop", "J-K Flip-Flop"]:
    KIND_LIB[_k] = "Memory"
for _k in ["Button", "LED", "7-Segment Display", "Hex Digit Display"]:
    KIND_LIB[_k] = "I/O"
KIND_LIB["Text"] = "Base"

FIXED_PORTS = {
    "Register": {"Q": 0, "D": 1, "CLK": 2, "CLR": 3, "EN": 4},
    "Counter": {"Q": 0, "D": 1, "CLK": 2, "CLR": 3, "LD": 4, "UD": 5, "EN": 6, "CARRY": 7},
    "ROM": {"A": 0, "D": 1},
    "RAM": {"A": 0, "DOUT": 1, "DIN": 2, "LD": 3, "ST": 4, "CLK": 5},
    "D Flip-Flop": {"D": 0, "CLK": 1, "Q": 2, "NQ": 3, "CLR": 4, "PRE": 5},
    "J-K Flip-Flop": {"J": 0, "K": 1, "CLK": 2, "Q": 3, "NQ": 4, "CLR": 5, "PRE": 6},
    "Adder": {"A": 0, "B": 1, "S": 2, "CIN": 3, "COUT": 4},
    "Bit Extender": {"out": 0, "in": 1},
    "Constant": {"out": 0},
    "Clock": {"out": 0},
    "Button": {"out": 0},
    "LED": {"in": 0},
    "Pin": {"p": 0},
    "7-Segment Display": {"a": 0, "b": 1, "c": 2, "d": 3, "e": 4, "f": 5, "g": 6, "dp": 7},
    "Hex Digit Display": {"d": 0, "dp": 1},
}
GATE_KIND = {"AND": "AND Gate", "OR": "OR Gate", "XOR": "XOR Gate", "NAND": "NAND Gate",
             "NOR": "NOR Gate", "XNOR": "XNOR Gate", "NOT": "NOT Gate", "BUF": "Buffer"}
OPPOSITE = {"east": "west", "west": "east", "north": "south", "south": "north"}
STEP = {"east": (1, 0), "west": (-1, 0), "north": (0, -1), "south": (0, 1)}
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")


class GenError(Exception):
    pass


def snap(v, g=10):
    return int(-(-v // g) * g) if v >= 0 else -int((-v) // g * g)


# ----------------------------------------------------------------------------- geometry
class Geometry:
    """Port offsets and bounds of every component configuration, measured by Logisim."""

    def __init__(self, path=CACHE):
        self.path = path
        self.data = {}
        if os.path.exists(path):
            with open(path) as f:
                self.data = json.load(f)
        self.missing = {}

    @staticmethod
    def key(kind, attrs, sig=None):
        return json.dumps([kind, sorted(attrs.items()), sig])

    def get(self, comp):
        k = self.key(comp.kind, comp.geo_attrs(), comp.sig)
        if k in self.data:
            return self.data[k]
        self.missing[k] = comp
        return None

    def probe(self, subdefs):
        """Place one of every missing configuration in a probe file and measure it."""
        if not self.missing:
            return
        os.makedirs(BUILD, exist_ok=True)
        probe = Circuit("probe")
        keys = []
        for i, (k, comp) in enumerate(sorted(self.missing.items())):
            c = Comp(comp.kind, comp.geo_attrs(), {}, sig=comp.sig, subname=comp.subname)
            c.x, c.y = 1000, 1000 + 1000 * i
            probe.comps.append(c)
            keys.append((k, (c.x, c.y)))
        needed = {comp.subname for comp in self.missing.values() if comp.subname}
        defs = [subdefs[n].pins_only() for n in sorted(needed)]
        path = os.path.join(BUILD, "probe.circ")
        with open(path, "w") as f:
            f.write(project_xml(defs + [probe], main="probe", raw=True))
        out = run_harness(["dump", path])
        found = parse_dump(out, "probe")
        for k, loc in keys:
            if loc not in found:
                raise GenError(f"probe did not report component at {loc} for {k}\n{out[-2000:]}")
            self.data[k] = found[loc]
        with open(self.path, "w") as f:
            json.dump(self.data, f, indent=0, sort_keys=True)
        self.missing = {}


def run_harness(args):
    cp = JAR + os.pathsep + BUILD
    r = subprocess.run(["java", "-Djava.awt.headless=true", "-cp", cp, "LogiHarness"] + args, capture_output=True, text=True)
    if r.returncode not in (0, 1):
        raise GenError(f"harness {' '.join(args)} failed:\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r.stdout


COMP_LINE = re.compile(r"^  (.+?) @\((-?\d+),(-?\d+)\) label=(.*) bounds=\((-?\d+),(-?\d+)\): (\d+)x(\d+)$")
END_LINE = re.compile(r"^    end(\d+) (in|out|io) dx=(-?\d+) dy=(-?\d+) w=(\d+) ?(.*)$")


def parse_dump(text, circuit_name):
    found = {}
    cur = None
    in_circ = False
    for line in text.splitlines():
        if line.startswith("circuit "):
            in_circ = line[8:].strip() == circuit_name
            continue
        if not in_circ:
            continue
        m = COMP_LINE.match(line)
        if m:
            x, y = int(m.group(2)), int(m.group(3))
            cur = {"ends": [], "bounds": [int(m.group(5)) - x, int(m.group(6)) - y,
                                          int(m.group(7)), int(m.group(8))]}
            found[(x, y)] = cur
            continue
        m = END_LINE.match(line)
        if m and cur is not None:
            cur["ends"].append([int(m.group(3)), int(m.group(4)), int(m.group(5)), m.group(2),
                                m.group(6).strip()])
    return found


# ----------------------------------------------------------------------------- components
class Comp:
    def __init__(self, kind, attrs, conns, col=0, pos=None, sig=None, subname=None):
        self.kind = kind
        self.attrs = {k: str(v) for k, v in attrs.items()}
        self.conns = dict(conns)
        self.col = col
        self.pos = pos
        self.sig = sig
        self.subname = subname
        self.x = self.y = None
        self.g = None
        self.stub = {}  # port name -> stub length override

    def geo_attrs(self):
        # attributes that cannot change geometry are left out of the cache key
        return {k: v for k, v in self.attrs.items() if k not in ("label", "contents", "text")}

    def port_index(self, name):
        k = self.kind
        if self.subname:
            for i, e in enumerate(self.g["ends"]):
                if e[4] == name:
                    return i
            raise GenError(f"subcircuit {self.subname} has no port {name}")
        if k in FIXED_PORTS:
            return FIXED_PORTS[k][name]
        if k.endswith("Gate") or k == "Buffer":
            if name == "out":
                return 0
            if name == "in":
                return 1
            return int(name[2:])
        if k == "Multiplexer":
            n = 1 << int(self.attrs.get("select", "1"))
            if name == "sel":
                return n
            if name == "out":
                return n + 1
            return int(name[2:])
        if k == "Priority Encoder":
            # inputs 0..n-1, then out, enable in, enable out, group select
            n = 1 << int(self.attrs.get("select", "3"))
            extra = {"out": 0, "ein": 1, "eout": 2, "gs": 3}
            return n + extra[name] if name in extra else int(name[2:])
        if k == "Decoder":
            n = 1 << int(self.attrs.get("select", "1"))
            return {"sel": n, "en": n + 1}[name] if name in ("sel", "en") else int(name[1:])
        if k == "Splitter":
            return 0 if name == "c" else int(name[1:]) + 1
        raise GenError(f"no port map for {k}")

    def end(self, name):
        e = self.g["ends"][self.port_index(name)]
        return e

    def side(self, name):
        """Which side of the component body a port is on (direction of its stub)."""
        if self.kind == "Splitter":
            return "west" if name == "c" else "east"
        if self.kind == "Pin":
            return "west" if self.attrs.get("output") == "true" else "east"
        dx, dy = self.end(name)[:2]
        bx, by, bw, bh = self.g["bounds"]
        d = {"west": abs(dx - bx), "east": abs(dx - (bx + bw)), "north": abs(dy - by),
             "south": abs(dy - (by + bh))}
        order = ["south", "east", "west", "north"]
        return min(order, key=lambda s: (d[s], order.index(s)))


def label_w(text):
    return 14 + 8 * len(str(text))


# ----------------------------------------------------------------------------- circuits
class Circuit:
    def __init__(self, name):
        self.name = name
        self.comps = []
        self.wires = []      # extra hand-routed wires ((x1,y1),(x2,y2), net)
        self.texts = []      # (x, y, text)
        self.pins = []       # pin comps in declaration order
        self._n = 0
        self.nots = {}

    # -- building helpers
    def add(self, kind, conns, col=0, pos=None, **attrs):
        if kind == "ROM" and "contents" not in attrs:
            # Without an explicit contents attribute Logisim falls back to 256x8 contents,
            # whatever addrWidth/dataWidth say: always store contents of the right size.
            attrs["contents"] = rom_contents([0], attrs.get("addrWidth", 8),
                                             attrs.get("dataWidth", 8))
        c = Comp(kind, attrs, conns, col, pos)
        self.comps.append(c)
        return c

    def inp(self, label, width=1, net=None, col=-1000, pos=None):
        c = self.add("Pin", {"p": net or label}, col=col, pos=pos, width=width, label=label)
        self.pins.append(c)
        return c

    def out(self, label, width=1, net=None, col=1000, pos=None):
        c = self.add("Pin", {"p": net or label}, col=col, pos=pos, width=width, label=label,
                     facing="west", output="true")
        self.pins.append(c)
        return c

    def gate(self, op, ins, out, col=0, width=None, pos=None):
        kind = GATE_KIND[op]
        attrs = {}
        if width and width > 1:
            attrs["width"] = width
        if op in ("NOT", "BUF"):
            conns = {"in": ins if isinstance(ins, (str, int)) else ins[0], "out": out}
        else:
            if len(ins) < 2:
                raise GenError(f"{self.name}: {op} gate needs >= 2 inputs")
            attrs["inputs"] = len(ins)
            conns = {f"in{i + 1}": n for i, n in enumerate(ins)}
            conns["out"] = out
        return self.add(kind, conns, col=col, pos=pos, **attrs)

    def inv(self, net, col=0):
        """Shared inverter: returns the name of the net carrying NOT net."""
        if net not in self.nots:
            n = f"n{net}"
            self.gate("NOT", net, n, col=col)
            self.nots[net] = n
        return self.nots[net]

    def sop(self, out, terms, col=0):
        """out = OR of AND terms; a literal '!X' is the complement of net X."""
        tnets = []
        for k, term in enumerate(terms):
            lits = [self.inv(t[1:], col) if t.startswith("!") else t for t in term]
            if len(lits) == 1:
                tnets.append(lits[0])
            else:
                tn = out if len(terms) == 1 else f"{out}_t{k}"
                self.gate("AND", lits, tn, col=col + 1)
                tnets.append(tn)
        if len(terms) == 1:
            if tnets[0] != out:
                self.gate("BUF", tnets[0], out, col=col + 2)
        else:
            self.gate("OR", tnets, out, col=col + 2)

    def split(self, bus, parts, col=0, pos=None, spacing=2):
        """parts: LSB first, list of (net or None, nbits). None = bits not brought out."""
        width = sum(n for _, n in parts)
        attrs = {"incoming": width, "appear": "right", "spacing": spacing}
        conns = {"c": bus}
        bit = 0
        fan = 0
        for net, n in parts:
            for _ in range(n):
                attrs[f"bit{bit}"] = fan if net is not None else "none"
                bit += 1
            if net is not None:
                conns[f"e{fan}"] = net
                fan += 1
        attrs["fanout"] = fan
        # Logisim omits bitK attributes that equal the default mapping; harmless to write them
        return self.add("Splitter", conns, col=col, pos=pos, **attrs)

    def bits(self, bus, prefix, n, col=0, pos=None):
        names = [f"{prefix}{i}" for i in range(n)]
        self.split(bus, [(nm, 1) for nm in names], col=col, pos=pos)
        return names

    def merge(self, bus, nets, col=0, pos=None):
        """bus <- concatenation of 1-bit nets (LSB first)."""
        return self.split(bus, [(n, 1) for n in nets], col=col, pos=pos)

    def sub(self, subc, conns, col=0, pos=None, label=None):
        c = Comp("SUB:" + subc.name, {}, conns, col, pos, sig=subc.signature(),
                 subname=subc.name)
        if label:
            c.attrs["label"] = label
        self.comps.append(c)
        return c

    def text(self, x, y, s, **attrs):
        self.texts.append((x, y, s, attrs))

    # -- appearance signature (port layout depends only on the pins)
    def signature(self):
        return ";".join(f"{p.attrs['label']}:{p.attrs.get('width', '1')}:"
                        f"{'o' if p.attrs.get('output') == 'true' else 'i'}" for p in self.pins)

    def pins_only(self):
        c = Circuit(self.name)
        for i, p in enumerate(self.pins):
            q = Comp("Pin", p.attrs, {})
            out = p.attrs.get("output") == "true"
            q.x, q.y = (600, 100 + 40 * i) if out else (100, 100 + 40 * i)
            c.comps.append(q)
        return c

    # ------------------------------------------------------------------ geometry + layout
    def resolve(self, geo):
        ok = True
        for c in self.comps:
            if c.kind in ("Tunnel", "Text"):
                continue
            c.g = geo.get(c)
            if c.g is None:
                ok = False
        return ok

    def connected_ports(self, c):
        return [p for p, n in c.conns.items() if n is not None]

    def plan_stubs(self, c):
        """Stub length per connected port; dense rows of ports get staggered stubs."""
        by_side = {}
        for p in self.connected_ports(c):
            by_side.setdefault(c.side(p), []).append(p)
        plan = {}
        for side, ports in by_side.items():
            horiz = side in ("east", "west")
            ports.sort(key=lambda p: c.end(p)[1] if horiz else c.end(p)[0])
            prev = None
            level = 0
            longest = [0, 0, 0]
            for p in ports:
                pos = c.end(p)[1] if horiz else c.end(p)[0]
                if prev is not None and pos - prev < 25:
                    level = (level + 1) % 3
                else:
                    level = 0
                prev = pos
                plan[p] = [side, level]
                longest[level] = max(longest[level], self.term_len(c, p))
            base = [20, 0, 0]
            base[1] = snap(base[0] + longest[0] + 20)
            base[2] = snap(base[1] + longest[1] + 20)
            for p in ports:
                side, level = plan[p]
                plan[p] = (side, c.stub.get(p, base[level]))
        return plan

    def term_len(self, c, p):
        n = c.conns[p]
        return label_w(n if isinstance(n, str) else hex(n))

    def rel_box(self, c):
        bx, by, bw, bh = c.g["bounds"]
        x0, y0, x1, y1 = bx, by, bx + bw, by + bh
        c.plan = self.plan_stubs(c)
        for p, (side, L) in c.plan.items():
            dx, dy = c.end(p)[:2]
            sx, sy = STEP[side]
            ex, ey = dx + sx * L, dy + sy * L
            t = self.term_len(c, p)
            tx, ty = ex + sx * t, ey + sy * t
            x0, x1 = min(x0, ex, tx - 11 * abs(sy)), max(x1, ex, tx + 11 * abs(sy))
            y0, y1 = min(y0, ey, ty - 11 * abs(sx)), max(y1, ey, ty + 11 * abs(sx))
        if c.attrs.get("label") and c.kind != "Pin":
            y0 -= 20
        return x0, y0, x1, y1

    def layout(self, x_start=60, y_start=60, gap_x=40, gap_y=20, max_h=1600):
        cols = {}
        for c in self.comps:
            if c.kind in ("Tunnel", "Text"):
                continue
            c.box = self.rel_box(c)
            if c.pos is not None:
                c.x, c.y = c.pos
            else:
                cols.setdefault(c.col, []).append(c)
        x = x_start
        for col in sorted(cols):
            y = y_start
            width = 0
            for c in cols[col]:
                x0, y0, x1, y1 = c.box
                h = y1 - y0
                if y > y_start and y + h > y_start + max_h:
                    x += width + gap_x
                    y = y_start
                    width = 0
                c.x = snap(x - x0)
                c.y = snap(y - y0)
                y = c.y + y1 + gap_y
                width = max(width, c.x + x1 - x)
            x += width + gap_x

    # ------------------------------------------------------------------ checks + emit
    def emit_items(self):
        """Returns (components, wires, points) after expanding stubs into wires+tunnels."""
        items = []
        wires = []
        points = {}   # (x,y) -> net

        def claim(pt, net):
            if pt in points and points[pt] != net:
                raise GenError(f"{self.name}: point {pt} shared by nets {points[pt]} and {net}")
            points[pt] = net

        for c in self.comps:
            if c.kind in ("Tunnel", "Text"):
                continue
            items.append(c)
            for p, (side, L) in c.plan.items():
                net = c.conns[p]
                dx, dy, w = c.end(p)[:3]
                px, py = c.x + dx, c.y + dy
                sx, sy = STEP[side]
                ex, ey = px + sx * L, py + sy * L
                key = net if isinstance(net, str) else f"const:{id(c)}:{p}"
                claim((px, py), key)
                claim((ex, ey), key)
                wires.append(((px, py), (ex, ey), key))
                if isinstance(net, str):
                    t = Comp("Tunnel", {"label": net, "width": w, "facing": OPPOSITE[side]}, {})
                else:
                    t = Comp("Constant", {"value": hex(net & ((1 << w) - 1)), "width": w,
                                          "facing": OPPOSITE[side]}, {})
                t.x, t.y = ex, ey
                items.append(t)
        for (a, b, net) in self.wires:
            claim(a, net)
            claim(b, net)
            wires.append((a, b, net))
        # wires must not run over foreign points
        for (a, b, net) in wires:
            (x1, y1), (x2, y2) = a, b
            if x1 == x2:
                for y in range(min(y1, y2) + 10, max(y1, y2), 10):
                    if (x1, y) in points and points[(x1, y)] != net:
                        raise GenError(f"{self.name}: wire of {net} runs over {points[(x1, y)]} at {(x1, y)}")
            elif y1 == y2:
                for x in range(min(x1, x2) + 10, max(x1, x2), 10):
                    if (x, y1) in points and points[(x, y1)] != net:
                        raise GenError(f"{self.name}: wire of {net} runs over {points[(x, y1)]} at {(x, y1)}")
            else:
                raise GenError(f"{self.name}: diagonal wire {a}-{b}")
        return items, wires

    def check_nets(self):
        """One driver, >= 1 reader, equal widths for every net."""
        nets = {}
        for c in self.comps:
            if c.kind in ("Tunnel", "Text"):
                continue
            for p, n in c.conns.items():
                if not isinstance(n, str):
                    continue
                dx, dy, w, typ, _ = c.end(p)
                nets.setdefault(n, []).append((c, p, w, typ))
        for (a, b, net) in self.wires:
            pass
        errors = []
        for n, ends in nets.items():
            if not NAME_RE.match(n):
                errors.append(f"bad net name {n}")
            widths = {w for _, _, w, _ in ends}
            if len(widths) > 1:
                errors.append(f"net {n}: widths {[(c.kind, p, w) for c, p, w, _ in ends]}")
            drivers = [(c, p) for c, p, w, t in ends if t == "out"]
            readers = [(c, p) for c, p, w, t in ends if t == "in"]
            ios = [(c, p) for c, p, w, t in ends if t == "io"]
            if len(drivers) > 1:
                errors.append(f"net {n}: {len(drivers)} drivers {[(c.kind, c.attrs.get('label'), p) for c, p in drivers]}")
            if not drivers and not ios:
                errors.append(f"net {n}: no driver ({[(c.kind, p) for c, p, _, _ in ends]})")
            if not readers and not ios:
                errors.append(f"net {n}: never read ({[(c.kind, p) for c, p, _, _ in ends]})")
            if not drivers and not readers and len(ios) < 2:
                errors.append(f"net {n}: only one splitter end")
        if errors:
            raise GenError(f"{self.name}:\n  " + "\n  ".join(errors))
        return nets

    def to_xml(self, raw=False):
        out = [f'  <circuit name={quoteattr(self.name)}>']
        out.append('    <a name="appearance" val="logisim_evolution"/>')
        out.append(f'    <a name="circuit" val={quoteattr(self.name)}/>')
        if raw:
            items = [c for c in self.comps]
            wires = []
        else:
            items, wires = self.emit_items()
        for c in items:
            out.append(comp_xml(c))
        for (x, y, s, attrs) in self.texts:
            t = Comp("Text", dict({"text": s}, **attrs), {})
            t.x, t.y = x, y
            out.append(comp_xml(t))
        seen = set()
        for (a, b, _) in wires:
            if a == b:
                continue
            k = (min(a, b), max(a, b))
            if k in seen:
                continue
            seen.add(k)
            out.append(f'    <wire from="({a[0]},{a[1]})" to="({b[0]},{b[1]})"/>')
        out.append("  </circuit>")
        return "\n".join(out)


def comp_xml(c):
    attrs = "".join(f'<a name={quoteattr(k)} val={quoteattr(str(v))}/>'
                    for k, v in c.attrs.items() if k != "contents")
    if "contents" in c.attrs:
        attrs += f'<a name="contents">{escape(c.attrs["contents"])}</a>'
    if c.subname:
        return f'    <comp loc="({c.x},{c.y})" name={quoteattr(c.subname)}>{attrs}</comp>'
    lib = LIB_ID[KIND_LIB[c.kind]]
    return f'    <comp lib="{lib}" loc="({c.x},{c.y})" name={quoteattr(c.kind)}>{attrs}</comp>'


HEADER = """<?xml version="1.0" encoding="UTF-8" standalone="no"?>
<project source="5.1.0" version="1.0">
  This file is intended to be loaded by Logisim-evolution v5.1.0 (https://github.com/logisim-evolution/).
  It was generated by tools/gen_circ.py - edit the generator, not this file.
  <lib desc="#Wiring" name="0"/>
  <lib desc="#Gates" name="1"/>
  <lib desc="#Plexers" name="2"/>
  <lib desc="#Arithmetic" name="3"/>
  <lib desc="#Memory" name="4"/>
  <lib desc="#I/O" name="5"/>
  <lib desc="#Base" name="8"/>
  <main name={main}/>
  <options>
    <a name="gateUndefined" val="ignore"/>
    <a name="simlimit" val="1000"/>
    <a name="simrand" val="0"/>
  </options>
  <mappings>
    <tool lib="8" map="Button2" name="Poke Tool"/>
    <tool lib="8" map="Button3" name="Menu Tool"/>
    <tool lib="8" map="Ctrl Button1" name="Menu Tool"/>
  </mappings>
  <toolbar>
    <tool lib="8" name="Poke Tool"/>
    <tool lib="8" name="Edit Tool"/>
    <tool lib="8" name="Wiring Tool"/>
    <tool lib="8" name="Text Tool"/>
    <sep/>
    <tool lib="0" name="Pin"/>
    <tool lib="0" name="Pin">
      <a name="facing" val="west"/>
      <a name="output" val="true"/>
    </tool>
    <sep/>
    <tool lib="1" name="NOT Gate"/>
    <tool lib="1" name="AND Gate"/>
    <tool lib="1" name="OR Gate"/>
    <tool lib="1" name="XOR Gate"/>
    <sep/>
    <tool lib="4" name="D Flip-Flop"/>
    <tool lib="4" name="Register"/>
  </toolbar>
"""


def project_xml(circuits, main="main", raw=False):
    parts = [HEADER.replace("{main}", quoteattr(main))]
    for c in circuits:
        parts.append(c.to_xml(raw=raw))
    parts.append("</project>\n")
    return "\n".join(parts)


def rom_contents(words, addr_bits, data_bits):
    """Logisim 'contents' attribute text with run-length encoding of repeated values."""
    out = []
    i = 0
    while i < len(words):
        j = i
        while j < len(words) and words[j] == words[i]:
            j += 1
        n = j - i
        v = f"{words[i]:x}"
        out.append(f"{n}*{v}" if n > 3 else " ".join([v] * n))
        i = j
    body = []
    line = []
    for tok in " ".join(out).split():
        line.append(tok)
        if len(line) == 8:
            body.append(" ".join(line))
            line = []
    if line:
        body.append(" ".join(line))
    return f"addr/data: {addr_bits} {data_bits}\n" + "\n".join(body) + "\n"
