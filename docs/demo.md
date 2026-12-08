# CALC-8: click-by-click demo script

For the evaluation, using Logisim-evolution 5.1. Menu names are Logisim's own. Allow about 15 minutes (10 for integer mode, 5 for FP mode).

The keypad on the screen is laid out like a calculator:

```
 7   8   9   /          / = divide        x = multiply
 4   5   6   x          - = subtract      + = add
 1   2   3   -          = = equals        C = clear
 C   0   =   +          . = decimal point (FP mode only)
     .
```

## 0. Set up (before the examiners arrive)

1. Start Logisim-evolution. Choose **File > Open…** and open `calc8/calc8.circ`. The `main` circuit appears: keypad on the left, CPU and program ROMs in the middle, displays and lamps on the right.
2. Check that **Simulate > Auto-Propagate** is ticked (it is by default).
3. Choose **Simulate > Auto-Tick Frequency > 4.0 kHz**. Use 1.0 kHz on a slow computer; at 1 kHz the slowest key (a division) takes about half a second.
4. Click the **Poke Tool** (the hand) in the toolbar. Buttons and pins only react to the Poke Tool; with the arrow tool a click selects the button instead of pressing it.
5. Choose **Simulate > Auto-Tick Enabled**.

You should now see:
* RESULT shows `0`, and REMAINDER is blank.
* The `interrupts enabled` and `WAIT (asleep)` lamps are on. This is the interrupt program sleeping in `WAIT`.
* `BUSY cycles (hex)` stands still, and `PC (hex)` stands still at `AB`, the instruction after the WAIT.

Which program runs is chosen by the **POLL** and **FP** pins: POLL 0 = interrupt program (`ROM_INT`), POLL 1 = polling program (`ROM_POLL`), and FP 1 = floating-point program (`ROM_FP`, whatever POLL is). **Simulate > Reset Simulation** puts every pin back to its *Reset value*, so set POLL and FP through that attribute:

* **To switch program:** choose the **Select Tool** (arrow), click the POLL or FP pin, and in the attribute table set **Reset value** to `0x0` or `0x1`. Then choose **Simulate > Reset Simulation** and select the **Poke Tool** again.

(Poking POLL or FP with the hand while the CPU runs would switch ROMs in the middle of a program. A reset afterwards would also undo the change.)

## 1. Tour of the circuit (1 minute)

| On the screen | What to say |
|---|---|
| KEYPAD (17 Buttons) and the `priority encoder` box | 17 keys → 5-bit key code + key strobe (Unit II: encoder). The `.` key is code 16 |
| `CPU` box | the 8-bit CPU, with the FPU inside. Right-click it and choose **View CPU** to look inside, then go back with the circuit name `main` in the Simulate tab's hierarchy |
| `SYSCLK`, `POLL`, `FP`, `MICRO` | the clock (two-phase inside the CPU), the program select pins, and the control-unit select |
| PROGRAM ROMs 1024 × 16, `PROGSEL` | interrupt build, polling build and FP calculator, all preloaded, address = PC zero-extended to 10 bits |
| RESULT / REMAINDER | each digit is a `SEG7DEC` (K-map-minimised BCD → 7-segment decoder) driving a 7-segment display. The five result digits pass through `LZBLANK` (leading-zero blanking and the decimal point) |
| STATUS lamps `- E < = >` | output port 5 |
| BUSY cycles, PC | the 16-bit BUSY counter and the program counter |
| `interrupts enabled`, `WAIT (asleep)`, `halted` | the IE, SLEEP and HALTED flip-flops |
| `FPU register FA (hex)`, `FB` | the two 16-bit FPU registers, in IEEE half precision |

## 2. Phase 1 demo: + and − with polled input

This program (`rom/calc_phase1.txt`) uses only the Phase 1 parts: the CLA ALU, register file, PC/ROM/IR, hardwired control, LDI/LD/ST/ALU ops, JMP/branches, keypad, displays and polling. It uses no stack, no multiplier, no comparator and no interrupts.

1. Choose the Select Tool (arrow) and right-click **ROM_POLL** (the lower ROM). Choose **Load Image…** and pick `calc8/rom/calc_phase1.txt`. If Logisim asks for the format, keep **v2.0 raw** and click **OK**.
2. Click the POLL pin and set **Reset value** to `0x1`. Choose **Simulate > Reset Simulation**, then select the **Poke Tool**.
   The result shows `0`. The `interrupts enabled` and `WAIT` lamps stay off, and BUSY counts all the time: the CPU is polling.

| Click | Expected |
|---|---|
| `1` `2` `+` `3` `4` `=` | ` 46` |
| `5` `-` `9` `=` | `  4` and the **−** lamp |
| `2` `0` `0` `+` `1` `0` `0` `=` | display blank, **E** lamp (overflow) |
| `C` | `  0`, lamps off |
| `2` `5` `5` `+` `0` `=` | `255` |
| `9` `9` `-` `1` `0` `0` `=` | `  1` and the **−** lamp |

3. When done, put the normal program back: right-click **ROM_POLL**, choose **Load Image…** and pick `calc8/rom/calc_poll.txt`. Alternatively, close the file without saving.

## 3. Phase 2 demos: the full calculator (interrupt build)

1. Click the POLL pin with the Select Tool and set **Reset value** to `0x0`. Choose **Simulate > Reset Simulation**, then select the **Poke Tool**.
2. Click the keys below. Pressing `C` first between demos is clearest. A digit typed after a result also starts a new calculation.

| Click | Expected | What it shows |
|---|---|---|
| `1` `2` `x` `9` `=` | `108` | MUL on the radix-4 Booth multiplier |
| `C` `1` `0` `0` `/` `7` `=` | ` 14`, remainder `  2` | restoring division in software |
| `C` `2` `0` `0` `+` `1` `0` `0` `=` | blank, **E** lamp | carry out of the CLA = overflow |
| `C` `5` `-` `9` `=` | `  4`, **−** lamp | borrow → B − A and the minus lamp |
| `C` `3` `7` `=` `5` `2` `=` | **<** lamp | compare mode: `A = B =`, CMP on the gate-level comparator |
| `C` `4` `4` `=` `4` `4` `=` | **=** lamp | |
| `C` `5` `2` `=` `3` `7` `=` | **>** lamp | |
| `1` `2` `x` `9` `=` then `C` | `108`, then `  0` | C clears everything |
| `2` `5` `3` `/` `1` `2` `7` `=` | `  1`, remainder `126` | three-digit remainder |

While doing this, point at the `interrupts enabled` and `WAIT` lamps. After each key, WAIT goes off for a fraction of a second while the key is processed, then comes back on.

## 4. Polling vs interrupt: the BUSY counter

1. **Interrupt build** (POLL reset value `0x0`). Read the BUSY digits and wait 10 seconds: they do not change. The CPU is asleep in `WAIT`, with the clock still running. Click a key: BUSY jumps by a few dozen (hex) and stops again.
2. **Polling build** (POLL reset value `0x1`, then **Simulate > Reset Simulation**, then the Poke Tool). BUSY climbs continuously, even when no key is pressed: the CPU spins in its `STAT / AND / BEQ` loop. The `WAIT` and `interrupts enabled` lamps stay off.
3. The numbers, from the report §8: for `1 2 x 9 =` with one key every 400 cycles, BUSY is **407** for the interrupt build and **2020** (= every cycle) for the polling build. Over all demos the interrupt-driven CPU was busy 22 % of the time.

## 5. FP mode demo: floating point (half precision)

1. Choose the **Select Tool** (arrow), click the **FP** pin and set **Reset value** to `0x1`. Choose **Simulate > Reset Simulation**, then select the **Poke Tool** again.
   The result shows `0.` (the decimal point is always on in FP mode). The `interrupts enabled` and `WAIT` lamps stay off and BUSY counts all the time: the FP program polls.
2. Click the keys below. Press `C` first between demos. Under BUSY and PC, `FPU register FA (hex)` and `FB` show the FPU's two registers. FB's low byte holds k, the number of digits after the point that the program chose.

| Click | Expected | FA | What to say |
|---|---|---|---|
| `2` `.` `5` `+` `1` `.` `2` `5` `=` | `3.75` | `4380` | `FADDSUB`: 1.25 is shifted one place right to line up with 2.5 (exponents 15 and 16), the significands are added, no rounding is needed. `0x4380` = 0 10000 1110000000 = 1.111₂ × 2¹ |
| `C` `1` `/` `3` `=` | `0.333` | `3555` | `FDIV`: a 14-row restoring array divider, the hardware version of the `div` routine. 1/3 is not exact in binary: `0x3555` = 0.33325…, shown to 3 digits |
| `C` `1` `0` `0` `/` `3` `=` | `33.3` | `502B` | 100/3 = 33.34375 in half precision. The display needs round(33.34375 × 10) = 333. Doing ×10 in the FPU first would round twice and show `33.4`; the `FTOI` block rounds once |
| `C` `0` `.` `1` `+` `0` `.` `2` `=` | `0.3` | `34CC` | 0.1 and 0.2 are not exact in binary; the sum is 0.29980…, but the display rounds to what half precision holds, so it shows `0.3` |
| `C` `1` `-` `2` `.` `5` `=` | `1.5`, **−** lamp | `BE00` | FSUB; the sign bit of FA (B…) lights the minus lamp, the display shows the magnitude |
| `C` `5` `/` `0` `=` | blank, **E** lamp | `7C00` | x ÷ 0 gives +inf (`7C00`) and the exception flag C; the program tests it with `BLT` |
| `C` `3` `.` `5` `=` `2` `=` | **>** lamp | `4300` | compare mode, `A = B =`, with `FCMP`; FA still holds 3.5 |

If asked about precision: `1 2 3 4 5` shows `12344.`, because half precision has 11 significant bits and 12345 is not a half-precision number. A fifth digit after the point is ignored. Results of 65520 or more light **E**.

3. When done, set FP's **Reset value** back to `0x0` and choose **Simulate > Reset Simulation**.

## 6. Inside the CPU (if the examiners ask)

* Right-click the CPU box and choose **View CPU**. The tunnels are named after the signals (`IR`, `PC`, `SP`, `FZ FC FG`, `KR`, `IE`, …). With the Poke Tool, click on a wire to see its value.
* **Single-step an interrupt.** Turn **Simulate > Auto-Tick Enabled** off. Go back to `main` and click a key. Then use **Simulate > Manual Tick Full Cycle** a few times and watch:
  * `IR` becomes `E7F0` (the internal INT word);
  * `PC` becomes `F0` (the handler);
  * `SP` goes down by one (the return address was pushed);
  * the IE lamp goes off.
* **Gate-level blocks.** Double-click `CLA4`, `BOOTH8`, `CMP4`, `SEG7DEC` or `SPCOUNTER` in the circuit list (Design tab) to show the gates.
* **FPU.** Double-click `FPU` to show FA, FB and the operation units, then `FADDSUB` (swap, align, add, normalise, round), `FDIV` (the 14 `DIVROW`s), `FROUND`, `FTOI` or `BCD5`.

* **Microprogrammed control.** The `MICRO` pin (under POLL) selects the control unit: 0 = hardwired (`CONTROL`), 1 = microprogrammed (`MCONTROL`, a control ROM). Poke it with the hand while the calculator runs: nothing changes, because both units give the same control signals (the tests switch it in every clock cycle, report §5.4). Then do a demo, for example `1 2 x 9 =`, with MICRO = 1. Double-click `MCONTROL` in the circuit list to show the control-store ROM and the mapping logic.

## 7. If something goes wrong

| Problem | Fix |
|---|---|
| Nothing happens, displays show `0 0 0` | **Simulate > Auto-Tick Enabled** is off |
| Clicking a key selects it instead of pressing it | choose the **Poke Tool** (hand) |
| Garbage after switching POLL or FP | set the pin's **Reset value** (not by poking) and choose **Simulate > Reset Simulation** |
| The `.` key does nothing, results have no decimal point | the integer program is running: set FP's **Reset value** to `0x1` and reset |
| FP mode shows `0.` but the integer demos are expected | FP's **Reset value** is still `0x1`: set it to `0x0` and reset |
| Very slow | **Simulate > Auto-Tick Frequency**: try a higher value |
| The decimal point is hard to see | zoom in (zoom menu at the top right, or the **×1** button under the attribute table). The lit `DP` output of the `LZBLANK` box ("leading-zero blanking, decimal point") is bright green |
| A box "Edit/specify a components label" opens when you click the POLL or FP pin | click **Cancel**; it only renames the pin |
| On quitting, Logisim asks what to do with unsaved changes | choose **Discard**. Setting the tick frequency or loading a ROM image marks the file as changed; discarding keeps `calc8.circ` exactly as generated (the tests read the built-in ROMs from it) |
| Anything else | **Simulate > Reset Simulation** and start again |

The same demos are checked automatically, without the GUI, by `python3 tests/run_all.py`. This script was also followed by hand in Logisim-evolution 5.1.0 on macOS (report §9.5): all the integer demos, and every FP demo of §5 except `0.1 + 0.2`.
