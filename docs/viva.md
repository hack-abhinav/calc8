# CALC-8: 30 likely viva questions, with short answers

Section numbers (§) refer to `docs/report.md`.

## The system

**1. What does your project do, in one sentence?**
It is a calculator. You click keys in Logisim, and an assembly program running on an 8-bit CPU we built inside the same circuit reads the keys, does the arithmetic, and writes the answer to 7-segment displays.

**2. Why is it called a Harvard architecture?**
Program and data are in separate memories with separate buses. Instructions come from a 1024 × 16 ROM (addressed by the PC); data and the stack are in a 256 × 8 RAM. The CPU can therefore fetch an instruction and access data in the same cycle, and instructions can be 16 bits wide while data is 8 bits.

**3. The ROM has 1024 words but the PC is 8 bits. Why?**
The spec fixes the ROM at 1024 × 16 and the PC at 8 bits. The PC is zero-extended to 10 bits (a Bit Extender), so only the first 256 words are reachable. Our largest program uses 181 words.

**4. How does one instruction execute? (fetch/execute)**
One instruction per clock cycle. On the rising edge of CLK (fetch), the IR loads `ROM[PC]`, or the INT word on an interrupt, or a NOP while sleeping. During the cycle the hardwired control decodes the IR into control signals. On the falling edge (execute), the register file, flags, RAM, SP, PC and output ports are written. They are all clocked by `NCLK = NOT CLK`, so they see the same edge.

**5. Why use a two-phase clock instead of one edge?**
The IR must be stable before the control signals are used. Loading the IR on one edge and doing all writes on the other gives the decoder and ALU half a cycle to settle, and nothing is read and written on the same edge. It is the classic lab-CPU scheme.

**6. Where does "PC ← PC + 1" happen?**
The PC register is written once per cycle, at the execute edge, through a 4:1 mux: PC+1 (from an adder), imm8 (JMP, taken branch, CALL, INT) or RAM (RET/RETI). Because the IR already captured `ROM[PC]` at the fetch edge, this behaves like "PC+1 at fetch", and the PC never has two writers in one cycle.

## Arithmetic (Unit I and II)

**7. Explain the carry-look-ahead adder.**
`Pi = Ai ⊕ Bi` (propagate) and `Gi = Ai·Bi` (generate). Every carry is expanded into a two-level SOP of the inputs, for example `C2 = G1 + P1·G0 + P1·P0·C0`, so no carry ripples through the bits. Each 4-bit block also gives group signals `PG = P3P2P1P0` and `GG = G3 + P3G2 + P3P2G1 + P3P2P1G0`. A second look-ahead level then computes the carry into the next group: `C4 = GG0 + PG0·C0`.

**8. How does the same adder subtract?**
B is XORed with SUB (one's complement when SUB = 1), and SUB is also the carry-in, so `A + B' + 1 = A − B`. Carry-out = 1 means no borrow, so our C flag for SUB is `NOT COUT`. That gives `C = 1` exactly when `Ra < Rb`.

**9. What is Booth (bit-pair) recoding and why use radix 4?**
The multiplier is scanned in overlapping triplets (y2i+1, y2i, y2i−1), and each triplet becomes a digit in {−2, −1, 0, +1, +2}. Each digit selects 0, ±X or ±2X, which a shift and an XOR can produce. An 8-bit multiplier needs only 5 partial products instead of 8, so there are fewer adders.

**10. Walk through 12 × 9 on your multiplier.**
9 = 00001001. The triplets give digits +1, −2, +1, 0, 0 (weights 1, 4, 16, …): 1 − 8 + 16 = 9. The partial products are +12, −96 and +192, and their sum is 108. The −96 row is made as the one's complement of 2X shifted left; its "+1" is wired into an empty low bit of the next row (§6.2).

**11. Your operands are unsigned. How does Booth handle that?**
The multiplier is zero-extended: y−1 = 0, y8 = y9 = 0. A fifth group (0, 0, y7) adds +X·4⁴ when the top bit is set, so values 128–255 are not treated as negative. The product is 16 bits; we keep the low 8 bits and set C = 1 if any of bits 8–15 is 1.

**12. How does your division work?**
In software, by restoring division: 8 steps of shift–subtract. The remainder:quotient pair is shifted left; if `remainder − B` does not borrow, the quotient bit is 1, otherwise the subtraction is undone (restored) and the bit is 0. A 9th remainder bit is kept in a register so the trial subtraction is correct when the shifted remainder is ≥ 256. 100 ÷ 7 gives 14 remainder 2 (§7.3).

**13. Why is division in software but multiplication in hardware?**
The spec asks for a hardware Booth multiplier as a taught block, and division as an algorithm. A combinational divider would need 8 cascaded subtract-and-select stages, so a short loop of SUB/SHL instructions is the usual trade-off.

## Logic design (Unit I, II, III)

**14. How did you design the 7-segment decoder?**
One K-map per segment over the BCD inputs W X Y Z, with 10–15 as don't cares, minimised by Quine–McCluskey (`tools/qm.py`, exact minimum cover). For example `e = YZ' + X'Z'` and `c = Z + Y' + X`. The don't cares let the groups grow, so the expressions are smaller. A blanking input (port bit 7) ANDs every segment with BI'.

**15. How does the comparator work, and how are two 4-bit comparators cascaded?**
`Xi = Ai ⊙ Bi` (XNOR) means "bit i equal". Then A > B if the first unequal bit from the top has Ai = 1: `GT = A3B3' + X3A2B2' + X3X2A1B1' + X3X2X1A0B0'`. LT is the same with A and B swapped, and `EQ = X3X2X1X0`. For cascading, the low nibble's GT/EQ/LT feed the high nibble's cascade inputs: `GT = GT4 + EQ4·GTI` (7485 style).

**16. Why is the comparator's EQ not minimised further by the K-map?**
EQ's 1s (A = B) are never adjacent on the K-map, so every minterm stays a separate prime implicant. That is why the circuit uses XNOR gates, a multi-level form, instead of a flat SOP.

**17. Where are the encoder, decoders and multiplexers?**
* **Encoder:** the keypad's priority encoder, 16 → 4.
* **Decoders:** the opcode decoder (4 → 16) and sub-op decoders in the control unit; the register-write decoder (3 → 8); the output-port decoder; the 7-segment decoders.
* **Multiplexers:** the ALU result and carry, the write-back source, the next PC, the RAM address and data, the register read ports, the branch condition, and the program-ROM select.

**18. How did you design the stack pointer counter?**
It is an 8-bit synchronous up/down counter from D flip-flops. From the excitation table, bit i must toggle (`T = Q ⊕ Q+`) when all lower bits are 1 (counting up) or all 0 (counting down):
* `UP0 = EN·PUSH`, `UP(i+1) = UPi·Qi`
* `DN0 = EN·PUSH'`, `DN(i+1) = DNi·Qi'`
* `Di = Qi ⊕ (UPi + DNi)`

The flip-flops store NOT SP, so their power-up state 00 reads as SP = FF.

**19. Why does the SP counter also output SPN?**
POP and RET must read `RAM[SP+1]` in the same cycle in which SP is incremented. SPN is the counter's next state (the D inputs, inverted), which is exactly SP+1 during a pop, so no extra adder is needed.

**20. Draw the calculator's state machine.**
Three states in R7: S0 entering A, S1 entering B, S2 result shown.
* S0: a digit gives A = 10A + d; an operator goes to S1; `=` selects compare mode and goes to S1.
* S1: a digit gives B = 10B + d; `=` computes and goes to S2.
* S2: a digit clears and starts a new A in S0; operators and `=` are ignored.
* `C`: clear and go to S0 from any state.

(Diagram and state table in §7.3.)

## Processor design (Unit IV and V)

**21. Hardwired vs microprogrammed control: which did you build, and why?**
Hardwired. A 4 → 16 opcode decoder and two sub-decoders give one line per instruction, and each control signal is an OR of those lines, for example `MW = ST + CALL + PUSH + INT`. It is fast and small for an ISA this size. We also built the optional microprogrammed unit, `MCONTROL`: a 512 × 24 control ROM holds one microword per instruction, addressed by mapping logic (opcode, sub-op field, IR[0]). A microword bit BR ANDed with the branch condition handles conditional branches, and two multiplexers route the register fields. The `MICRO` pin selects which unit drives the CPU. Both give identical signals, which the tests check on every instruction word, so the calculator works the same either way, even when the switch is flipped in every clock cycle. A microprogrammed unit is easier to change (edit a ROM word) but needs a ROM lookup; ours has no micro-PC because every instruction takes one cycle.

**22. Name your addressing modes.**
Register (ALU operands), immediate (LDI), direct (LD/ST/JMP/CALL/branches), register-indirect through SP (PUSH/POP/CALL/RET/interrupt), and implied (EI/DI/WAIT/HALT).

**23. What happens on CALL and RET?**
CALL writes PC+1 to `RAM[SP]`, decrements SP, and loads the PC with the target, all on one execute edge. RET increments SP and loads the PC from `RAM[SP+1]` (the SPN output). Subroutines nest because each return address has its own stack slot. The calculator nests CALLs up to 4 levels deep (handle → clear → dig3 → dv), and uses at most 6 stack bytes (SP goes down to 0xF9).

**24. Walk through an interrupt.**
1. A key press sets key-ready (KR).
2. At the next fetch, if `KR AND IE`, the IR gets the internal word `E7F0` instead of `ROM[PC]`, and the PC is not advanced.
3. Executing it pushes the PC (the instruction that did not run), jumps to the handler at `0xF0`, and clears IE (so the handler is not interrupted) and SLEEP.
4. The handler pushes R0, reads the key with `IN` (which clears KR), stores it in RAM, and returns with `RETI` (RET + IE ← 1).

**25. Why does WAIT also enable interrupts?**
To avoid a lost wake-up. The program checks "is a key waiting?" with interrupts disabled. With a separate `EI` before `WAIT`, a key arriving between them would be handled first, and the CPU would then fall asleep with that key already stored. Making WAIT set IE and sleep in the same instruction closes that gap. This is our documented ISA change.

**26. Interrupts vs polling: what does the BUSY counter show?**
BUSY counts the cycles in which the CPU is not asleep.
* Polling: the CPU loops on `STAT` all the time, so BUSY = every cycle (2020 of 2020 for `12 × 9 =`).
* Interrupt build: the CPU sleeps in WAIT between keys, so BUSY only counts key processing (406 of 2020, about 20 %).

The CPU could do other work, or save power, the rest of the time.

**27. Why did you add a STAT instruction?**
The given ISA can read the key code (IN), but IN also clears key-ready, and nothing reads key-ready itself. A polling loop needs to test "has a key arrived?" without consuming it, so `STAT Rd` copies the key-ready bit into Rd. It is the polling build's status register.

## Implementation and testing

**28. How did you build such a large .circ file without drawing it by hand?**
A Python generator (`tools/gen_circ.py`) describes each subcircuit as a netlist and writes the Logisim XML. Nets are connected with named tunnels. Port positions are measured by loading probe circuits into Logisim itself through its Java API, not guessed. The generator checks that every net has one driver and that the widths match. The file is then linted by Logisim's own loader: 0 problems.

**29. How do you know the circuit is correct?**
Every block was tested against an independent Python reference, exhaustively where possible (CLA8 131 072 vectors, Booth multiplier and CMP8 all 65 536 pairs, the control unit all 65 536 instruction words). Then the whole CPU was run headless in Logisim and compared, cycle by cycle, with our Python reference model (`sim.py`) on 26 signals. That covers 94 runs and 225 066 cycles, including all demos on the actual `main` circuit with its buttons pressed and its displays read. The `main` runs are repeated with every key held for 390 cycles, so a long click counts once. Finally, the demos were clicked by hand in the Logisim GUI. Any mismatch was treated as a bug and fixed, never by changing the test.

**30. What was the hardest bug?**
`LD R5,[0x20]` returned the byte just stored at 0x21, and a POP returned 0. Logisim's RAM, by default, latches the read data on the clock edge, so a load saw the data from the previous cycle's address. Our design needs a combinational read during the execute phase. Setting the RAM's asynchronous-read attribute fixed it. The trace comparison pointed to the exact cycle and register.
