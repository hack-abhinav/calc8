// LogiHarness: headless helper around the Logisim-evolution 5.1 jar.
//
//   dump  <file.circ>                         list every component, its location and its port ends
//   lint  <file.circ>                         report unconnected ports, dangling wires, width conflicts
//   vec   <file.circ> <circuit> <vectors>     run a test-vector file (same format as Logisim's -w),
//                                             fast path used for exhaustive tests
//   run   <file.circ> <circuit> [options]     clocked run; prints one trace line per clock cycle
//         -l <image> <label>   load a memory image into every ROM/RAM with that label
//         -n <cycles>          max cycles (default 100000)
//         -p a,b,c             nets to print: Pin label or Tunnel label; "Sub/Label" looks inside the
//                              first instance of subcircuit Sub (one level, may be repeated: A/B/Label)
//         -every <k>           print every k-th cycle only (default 1)
//         -changes             print a line only when a probed value changed
//         -set NAME=v          drive input pin NAME of the top circuit before the first cycle
//         -press c:LABEL,...   press Button LABEL in cycle c (0-based), mid-cycle while the clock
//                              is high; it is released -hold cycles later (default 20)
//         -toggle NAME:k       flip 1-bit input pin NAME at the same mid-cycle point in every k-th
//                              cycle, starting from its -set value (or 0)
//         -png <file> [scale]  after the run, draw the top circuit (with its signal values) to PNG
//   png   <file.circ> <circuit> <out.png> [scale]   draw a circuit without running it
//   A -p label that names neither a pin nor a tunnel reads the input ends of that component
//   (e.g. a 7-segment display or LED), packed LSB first in port order.
//   Halts when an output pin or tunnel labelled "halt" reads 1 at the end of a cycle.
//
// Build:  javac -cp <jar> -d build tools/harness/LogiHarness.java
import com.cburch.logisim.circuit.*;
import com.cburch.logisim.comp.*;
import com.cburch.logisim.data.*;
import com.cburch.logisim.file.*;
import com.cburch.logisim.instance.*;
import com.cburch.logisim.proj.Project;
import com.cburch.logisim.std.memory.Mem;
import com.cburch.logisim.std.memory.MemContents;
import com.cburch.logisim.std.wiring.Pin;
import java.io.*;
import java.util.*;

public class LogiHarness {
  // Logisim keeps its GUI preferences (theme colours, recent files, ...) in java.util.prefs.
  // The harness uses this in-memory store instead, so runs never read or change the user's
  // settings and always see Logisim's defaults (images: black on white).
  public static class MemPrefsFactory implements java.util.prefs.PreferencesFactory {
    static final java.util.prefs.Preferences USER = new MemPrefs(null, "");
    static final java.util.prefs.Preferences SYSTEM = new MemPrefs(null, "");
    public java.util.prefs.Preferences userRoot() { return USER; }
    public java.util.prefs.Preferences systemRoot() { return SYSTEM; }
  }

  static class MemPrefs extends java.util.prefs.AbstractPreferences {
    final Map<String, String> map = new HashMap<>();
    final Map<String, MemPrefs> kids = new HashMap<>();
    MemPrefs(MemPrefs parent, String name) { super(parent, name); }
    protected void putSpi(String k, String v) { map.put(k, v); }
    protected String getSpi(String k) { return map.get(k); }
    protected void removeSpi(String k) { map.remove(k); }
    protected void removeNodeSpi() { }
    protected String[] keysSpi() { return map.keySet().toArray(new String[0]); }
    protected String[] childrenNamesSpi() { return kids.keySet().toArray(new String[0]); }
    protected java.util.prefs.AbstractPreferences childSpi(String name) {
      return kids.computeIfAbsent(name, n -> new MemPrefs(this, n));
    }
    protected void syncSpi() { }
    protected void flushSpi() { }
  }

  static LogisimFile file;
  static Project proj;

  static void open(String path) throws Exception {
    Loader loader = new Loader(null);
    file = loader.openLogisimFile(new File(path), new HashMap<>());
    proj = new Project(file);
  }

  static Circuit circuit(String name) {
    Circuit c = file.getCircuit(name);
    if (c == null) throw new RuntimeException("no circuit " + name);
    return c;
  }

  static String attr(Component c, String name) {
    AttributeSet as = c.getAttributeSet();
    for (Attribute<?> a : as.getAttributes()) {
      if (a.getName().equals(name)) {
        Object v = as.getValue(a);
        return v == null ? "" : v.toString();
      }
    }
    return null;
  }

  static String label(Component c) {
    String l = attr(c, "label");
    return l == null ? "" : l;
  }

  // ---------------------------------------------------------------- dump
  static void dump() {
    for (Circuit c : file.getCircuits()) {
      System.out.println("circuit " + c.getName());
      List<Component> comps = new ArrayList<>(c.getNonWires());
      comps.sort(Comparator.comparing((Component x) -> x.getLocation().getX())
          .thenComparing(x -> x.getLocation().getY()));
      for (Component comp : comps) {
        Location L = comp.getLocation();
        StringBuilder sb = new StringBuilder();
        sb.append("  ").append(comp.getFactory().getName()).append(" @").append(L)
            .append(" label=").append(label(comp)).append(" bounds=").append(comp.getBounds());
        System.out.println(sb);
        int i = 0;
        Instance inst = Instance.getInstanceFor(comp);
        List<Port> ports = inst == null ? null : inst.getPorts();
        for (EndData e : comp.getEnds()) {
          Location E = e.getLocation();
          String t = e.isInput() && e.isOutput() ? "io" : e.isInput() ? "in" : "out";
          String tip = "";
          if (ports != null && i < ports.size() && ports.get(i).getToolTip() != null)
            tip = ports.get(i).getToolTip().toString();
          System.out.printf("    end%d %s dx=%d dy=%d w=%d %s%n", i++, t,
              E.getX() - L.getX(), E.getY() - L.getY(), e.getWidth().getWidth(), tip);
        }
      }
    }
  }

  // ---------------------------------------------------------------- lint
  static int lint() {
    int problems = 0;
    for (Circuit c : file.getCircuits()) {
      Map<Location, Integer> count = new HashMap<>();
      for (Wire w : c.getWires()) {
        count.merge(w.getEnd0(), 1, Integer::sum);
        count.merge(w.getEnd1(), 1, Integer::sum);
      }
      for (Component comp : c.getNonWires())
        for (EndData e : comp.getEnds()) count.merge(e.getLocation(), 1, Integer::sum);
      for (Component comp : c.getNonWires()) {
        int i = 0;
        for (EndData e : comp.getEnds()) {
          if (count.get(e.getLocation()) < 2) {
            // an unused output is harmless; a floating input (or splitter end) is an error
            boolean onlyOut = e.isOutput() && !e.isInput();
            System.out.printf("%s %s: %s[%s] @%s end%d%n", onlyOut ? "unused-output" : "UNCONNECTED",
                c.getName(), comp.getFactory().getName(), label(comp), comp.getLocation(), i);
            if (!onlyOut) problems++;
          }
          i++;
        }
      }
      for (Wire w : c.getWires()) {
        for (Location l : new Location[] {w.getEnd0(), w.getEnd1()}) {
          if (count.get(l) < 2) {
            System.out.printf("DANGLING %s: wire end @%s%n", c.getName(), l);
            problems++;
          }
        }
      }
      Set<WidthIncompatibilityData> wid = c.getWidthIncompatibilityData();
      if (wid != null) for (WidthIncompatibilityData d : wid) {
        System.out.printf("WIDTH %s: %s%n", c.getName(), d.toString());
        problems++;
      }
    }
    System.out.println("lint problems: " + problems);
    return problems;
  }

  // ---------------------------------------------------------------- probing
  static class Probe {
    String name;
    CircuitState st;
    Location loc;
    Instance pin; // when it is a Pin
    List<EndData> ends; // when it is any other component: its ends, packed LSB first
  }

  static CircuitState findSub(CircuitState st, String subName) {
    for (CircuitState s : st.getSubstates()) if (s.getCircuit().getName().equals(subName)) return s;
    for (CircuitState s : st.getSubstates()) {
      CircuitState r = findSub(s, subName);
      if (r != null) return r;
    }
    return null;
  }

  static Probe probe(CircuitState root, String spec) {
    String[] parts = spec.split("/");
    CircuitState st = root;
    for (int i = 0; i < parts.length - 1; i++) {
      st = findSub(st, parts[i]);
      if (st == null) throw new RuntimeException("no substate " + parts[i] + " for " + spec);
    }
    String lab = parts[parts.length - 1];
    Probe p = new Probe();
    p.name = spec;
    p.st = st;
    for (Component comp : st.getCircuit().getNonWires()) {
      String f = comp.getFactory().getName();
      if (!label(comp).equals(lab)) continue;
      if (f.equals("Pin")) {
        p.pin = Instance.getInstanceFor(comp);
        return p;
      }
      if (f.equals("Tunnel") || f.equals("Probe")) {
        p.loc = comp.getLocation();
        return p;
      }
    }
    for (Component comp : st.getCircuit().getNonWires()) {
      if (label(comp).equals(lab)) {
        p.ends = comp.getEnds();
        return p;
      }
    }
    throw new RuntimeException("no component labelled " + lab + " in " + st.getCircuit().getName());
  }

  static Value read(Probe p) {
    if (p.pin != null) return Pin.FACTORY.getValue(p.st.getInstanceState(p.pin));
    if (p.ends != null) {
      long v = 0;
      int shift = 0;
      boolean known = true;
      for (EndData e : p.ends) {
        Value x = p.st.getValue(e.getLocation());
        if (x.isFullyDefined()) v |= x.toLongValue() << shift;
        else known = false;
        shift += e.getWidth().getWidth();
      }
      return known ? Value.createKnown(shift, v) : Value.createUnknown(BitWidth.create(shift));
    }
    return p.st.getValue(p.loc);
  }

  static String fmt(Value v) {
    if (v.isFullyDefined()) {
      int digits = (v.getWidth() + 3) / 4;
      return String.format("%0" + Math.max(1, digits) + "x", v.toLongValue());
    }
    return v.toString().replace(" ", "");
  }

  // Strict loader for "v2.0 raw" images (tokens "v" or "count*v", hex). Unlike Logisim's
  // HexFile.open it never opens a dialog: an image that does not fit the memory is an error.
  static void loadImage(MemContents mc, File f) throws IOException {
    List<String> lines = java.nio.file.Files.readAllLines(f.toPath());
    if (lines.isEmpty() || !lines.get(0).trim().equals("v2.0 raw"))
      throw new IOException(f + ": first line must be 'v2.0 raw'");
    long size = 1L << mc.getLogLength();
    int w = mc.getWidth();
    long mask = w >= 63 ? Long.MAX_VALUE : (1L << w) - 1;
    mc.clear();
    long addr = 0;
    for (int li = 1; li < lines.size(); li++) {
      String line = lines.get(li);
      int hash = line.indexOf('#');
      if (hash >= 0) line = line.substring(0, hash);
      for (String tok : line.trim().split("\\s+")) {
        if (tok.isEmpty()) continue;
        long count = 1;
        String v = tok;
        int star = tok.indexOf('*');
        if (star >= 0) {
          count = Long.parseLong(tok.substring(0, star));
          v = tok.substring(star + 1);
        }
        long val = Long.parseLong(v, 16);
        if ((val & ~mask) != 0)
          throw new IOException(f + ": value " + v + " does not fit in " + w + " bits");
        if (addr + count > size)
          throw new IOException(f + ": image is longer than the memory (" + size + " words)");
        if (val != 0) for (long k = 0; k < count; k++) mc.set(addr + k, val);
        addr += count;
      }
    }
  }

  static int loadMemories(CircuitState st, Map<String, File> mem) throws IOException {
    int n = 0;
    for (Component comp : st.getCircuit().getNonWires()) {
      if (comp.getFactory() instanceof Mem m) {
        File f = mem.get(label(comp));
        if (f != null) {
          loadImage(m.getContents(st.getInstanceState(comp)), f);
          st.markComponentAsDirty(comp);
          n++;
        }
      }
    }
    for (CircuitState s : st.getSubstates()) n += loadMemories(s, mem);
    return n;
  }

  // ---------------------------------------------------------------- images
  static void drawPng(Circuit c, CircuitState st, String out, double scale) throws IOException {
    java.awt.Graphics probeG =
        new java.awt.image.BufferedImage(1, 1, java.awt.image.BufferedImage.TYPE_INT_RGB).getGraphics();
    Bounds b = c.getBounds(probeG);   // includes labels
    int pad = 30;
    int w = (int) Math.ceil((b.getWidth() + 2 * pad) * scale);
    int h = (int) Math.ceil((b.getHeight() + 2 * pad) * scale);
    java.awt.image.BufferedImage img =
        new java.awt.image.BufferedImage(w, h, java.awt.image.BufferedImage.TYPE_INT_RGB);
    java.awt.Graphics2D g = img.createGraphics();
    g.setRenderingHint(java.awt.RenderingHints.KEY_ANTIALIASING, java.awt.RenderingHints.VALUE_ANTIALIAS_ON);
    g.setRenderingHint(java.awt.RenderingHints.KEY_TEXT_ANTIALIASING, java.awt.RenderingHints.VALUE_TEXT_ANTIALIAS_ON);
    g.setColor(java.awt.Color.WHITE);
    g.fillRect(0, 0, w, h);
    g.scale(scale, scale);
    g.translate(pad - b.getX(), pad - b.getY());
    ComponentDrawContext ctx = new ComponentDrawContext(null, c, st, g, g, false);
    ctx.setShowState(st != null);
    ctx.setShowColor(true);
    c.draw(ctx, null);
    g.dispose();
    javax.imageio.ImageIO.write(img, "png", new File(out));
    System.out.println("wrote " + out + " (" + w + "x" + h + ")");
  }

  static int png(String circName, String out, double scale) throws Exception {
    Circuit c = circuit(circName);
    CircuitState st = CircuitState.createRootState(proj, c, Thread.currentThread());
    st.getPropagator().propagate();
    drawPng(c, st, out, scale);
    return 0;
  }

  // ---------------------------------------------------------------- run
  static void driveInput(CircuitState st, String label, long v) {
    for (Component comp : st.getCircuit().getNonWires()) {
      if (comp.getFactory().getName().equals("Pin") && label(comp).equals(label)) {
        Instance in = Instance.getInstanceFor(comp);
        int w = Pin.FACTORY.getWidth(in).getWidth();
        Pin.FACTORY.driveInputPin(st.getInstanceState(comp), Value.createKnown(w, v));
        st.markComponentAsDirty(comp);
        return;
      }
    }
    throw new RuntimeException("no input pin " + label);
  }

  static void setButton(CircuitState st, String label, boolean down) {
    for (Component comp : st.getCircuit().getNonWires()) {
      if (comp.getFactory().getName().equals("Button") && label(comp).equals(label)) {
        st.getInstanceState(comp).setData(new InstanceDataSingleton(down ? Value.TRUE : Value.FALSE));
        st.markComponentAsDirty(comp);
        return;
      }
    }
    throw new RuntimeException("no button " + label);
  }

  static int run(String circName, String[] args, int from) throws Exception {
    Map<String, File> mem = new LinkedHashMap<>();
    long maxCycles = 100000;
    int every = 1;
    boolean changes = false;
    List<String> probes = new ArrayList<>();
    Map<Long, List<String>> presses = new HashMap<>();
    Map<String, Long> sets = new LinkedHashMap<>();
    int hold = 20;
    String toggle = null;  // -toggle NAME:k flips input pin NAME every k cycles, mid-cycle
    long togglePeriod = 0;
    String png = null;
    double pngScale = 1.0;
    for (int i = from; i < args.length; i++) {
      switch (args[i]) {
        case "-l" -> { mem.put(args[i + 2], new File(args[i + 1])); i += 2; }
        case "-n" -> maxCycles = Long.parseLong(args[++i]);
        case "-p" -> probes.addAll(Arrays.asList(args[++i].split(",")));
        case "-every" -> every = Integer.parseInt(args[++i]);
        case "-changes" -> changes = true;
        case "-hold" -> hold = Integer.parseInt(args[++i]);
        case "-toggle" -> {
          String[] kv = args[++i].split(":");
          toggle = kv[0];
          togglePeriod = Long.parseLong(kv[1]);
        }
        case "-png" -> {
          png = args[++i];
          if (i + 1 < args.length && args[i + 1].matches("[0-9.]+")) pngScale = Double.parseDouble(args[++i]);
        }
        case "-set" -> {
          String[] kv = args[++i].split("=");
          sets.put(kv[0], parseVal(kv[1]));
        }
        case "-press" -> {
          for (String ev : args[++i].split(",")) {
            String[] kv = ev.split(":");
            presses.computeIfAbsent(Long.parseLong(kv[0]), k -> new ArrayList<>()).add(kv[1]);
          }
        }
        default -> throw new RuntimeException("bad arg " + args[i]);
      }
    }
    Circuit c = circuit(circName);
    CircuitState st = CircuitState.createRootState(proj, c, Thread.currentThread());
    Propagator prop = st.getPropagator();
    prop.propagate();
    int loaded = loadMemories(st, mem);
    if (loaded < mem.size()) {
      System.err.println("only loaded " + loaded + " of " + mem.size() + " memories");
      return 2;
    }
    for (Map.Entry<String, Long> e : sets.entrySet()) driveInput(st, e.getKey(), e.getValue());
    Map<Long, List<String>> releases = new HashMap<>();
    for (Map.Entry<Long, List<String>> e : presses.entrySet())
      releases.computeIfAbsent(e.getKey() + hold, k -> new ArrayList<>()).addAll(e.getValue());
    long toggleVal = toggle == null ? 0 : sets.getOrDefault(toggle, 0L);
    prop.propagate();
    List<Probe> ps = new ArrayList<>();
    for (String s : probes) ps.add(probe(st, s));
    Probe halt = null;
    try { halt = probe(st, "halt"); } catch (RuntimeException e) { /* no halt */ }
    System.out.println("cycle " + String.join(" ", probes));
    String last = null;
    long cyc;
    for (cyc = 0; cyc < maxCycles; cyc++) {
      // one full clock cycle = two clock toggles (rising edge: fetch, falling edge: execute)
      prop.toggleClocks();
      prop.propagate();
      List<String> up = releases.get(cyc), down = presses.get(cyc);
      boolean flip = toggle != null && (cyc + 1) % togglePeriod == 0;
      if (up != null || down != null || flip) {  // mid-cycle, clock high: after fetch, before execute
        if (up != null) for (String b : up) setButton(st, b, false);
        if (down != null) for (String b : down) setButton(st, b, true);
        if (flip) driveInput(st, toggle, toggleVal ^= 1);
        prop.propagate();
      }
      prop.toggleClocks();
      prop.propagate();
      if (prop.isOscillating()) {
        System.out.println("OSCILLATION at cycle " + cyc);
        return 3;
      }
      StringBuilder sb = new StringBuilder();
      for (Probe p : ps) sb.append(' ').append(fmt(read(p)));
      String line = sb.toString();
      boolean isHalt = halt != null && read(halt).isFullyDefined() && read(halt).toLongValue() == 1;
      if ((changes ? !line.equals(last) : (cyc % every == 0)) || isHalt)
        System.out.println((cyc + 1) + line);
      last = line;
      if (isHalt) {
        System.out.println("HALT at cycle " + (cyc + 1));
        if (png != null) drawPng(c, st, png, pngScale);
        return 0;
      }
    }
    System.out.println("MAXCYCLES " + cyc);
    if (png != null) drawPng(c, st, png, pngScale);
    return 0;
  }

  // ---------------------------------------------------------------- vectors
  // Format: header line with names (optional [width]), then rows of values;
  // values are decimal, 0x.., 0b.., or bare binary strings when width>1 like Logisim.
  // "x" in an output column = don't care.
  static long parseVal(String s) {
    s = s.trim();
    if (s.startsWith("0x")) return Long.parseLong(s.substring(2), 16);
    if (s.startsWith("0b")) return Long.parseLong(s.substring(2), 2);
    if (s.startsWith("0d")) return Long.parseLong(s.substring(2));
    return Long.parseLong(s, 2);
  }

  static int vec(String circName, String vecFile) throws Exception {
    Circuit c = circuit(circName);
    CircuitState st = CircuitState.createRootState(proj, c, Thread.currentThread());
    Propagator prop = st.getPropagator();
    Map<String, Instance> pins = new HashMap<>();
    for (Map.Entry<Instance, String> e : Analyze.getPinLabels(c).entrySet()) pins.put(e.getValue(), e.getKey());
    BufferedReader r = new BufferedReader(new FileReader(vecFile));
    String line;
    String[] header = null;
    int rows = 0, fails = 0;
    while ((line = r.readLine()) != null) {
      int h = line.indexOf('#');
      if (h >= 0) line = line.substring(0, h);
      line = line.trim();
      if (line.isEmpty()) continue;
      String[] f = line.split("\\s+");
      if (header == null) {
        header = new String[f.length];
        for (int i = 0; i < f.length; i++) {
          header[i] = f[i].replaceAll("\\[.*\\]", "");
          if (!pins.containsKey(header[i])) throw new RuntimeException("no pin " + header[i]);
        }
        continue;
      }
      for (int i = 0; i < f.length; i++) {
        Instance p = pins.get(header[i]);
        if (Pin.FACTORY.isInputPin(p)) {
          int w = Pin.FACTORY.getWidth(p).getWidth();
          Pin.FACTORY.driveInputPin(st.getInstanceState(p), Value.createKnown(w, parseVal(f[i])));
          st.markComponentAsDirty(p.getComponent());
        }
      }
      prop.propagate();
      rows++;
      StringBuilder bad = new StringBuilder();
      for (int i = 0; i < f.length; i++) {
        Instance p = pins.get(header[i]);
        if (Pin.FACTORY.isInputPin(p) || f[i].equalsIgnoreCase("x")) continue;
        Value v = Pin.FACTORY.getValue(st.getInstanceState(p));
        long want = parseVal(f[i]);
        if (!v.isFullyDefined() || v.toLongValue() != want)
          bad.append(String.format(" %s=%s(want %s)", header[i], fmt(v), Long.toHexString(want)));
      }
      if (bad.length() > 0) {
        if (fails < 20) System.out.println("FAIL row " + rows + ": " + line + " ->" + bad);
        fails++;
      }
    }
    System.out.printf("%s: %d vectors, %d failed%n", circName, rows, fails);
    return fails == 0 ? 0 : 1;
  }

  public static void main(String[] args) throws Exception {
    System.setProperty("java.util.prefs.PreferencesFactory", "LogiHarness$MemPrefsFactory");
    int rc = 0;
    try {
      open(args[1]);
      switch (args[0]) {
        case "dump" -> dump();
        case "lint" -> rc = lint() == 0 ? 0 : 1;
        case "names" -> {
          for (com.cburch.logisim.tools.Library lib : file.getLibraries())
            for (com.cburch.logisim.tools.Tool t : lib.getTools()) System.out.println("NAME " + t.getName());
          for (Circuit c : file.getCircuits()) System.out.println("NAME " + c.getName());
        }
        case "vec" -> rc = vec(args[2], args[3]);
        case "run" -> rc = run(args[2], args, 3);
        case "png" -> rc = png(args[2], args[3], args.length > 4 ? Double.parseDouble(args[4]) : 1.0);
        default -> throw new RuntimeException("unknown command");
      }
    } catch (Throwable t) {
      t.printStackTrace();
      rc = 99;
    }
    System.out.flush();
    Runtime.getRuntime().halt(rc);
  }
}
