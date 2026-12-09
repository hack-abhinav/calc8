# CALC-8: 43 likely viva questions, with short answers

Section numbers (§) refer to `docs/report.md`.

## The system

**1. What does your project do, in one sentence?**
It is a calculator. You click keys in Logisim, and an assembly program running on an 8-bit CPU we built inside the same circuit reads the keys, does the arithmetic, and writes the answer to 7-segment displays. With the `FP` pin set, it is a floating-point calculator: the numbers are IEEE half precision and a gate-level FPU inside the CPU does the arithmetic.

**2. Why is it called a Harvard architecture?**
Program and data are in separate memories with separate buses. Instructions come from a 1024 × 16 ROM (addressed by the PC); data and the stack are in a 256 × 8 RAM. The CPU can therefore fetch an instruction and access data in the same cycle, and instructions can be 16 bits wide while data is 8 bits.

**3. The ROM has 1024 words but the PC is 8 bits. Why?**
The spec fixes the ROM at 1024 × 16 and the PC at 8 bits. The PC is zero-extended to 10 bits (a Bit Extender), so only the first 256 words are reachable. Our largest program, the FP calculator, uses 215 words.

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

**13. Why is integer division in software but multiplication in hardware?**
The spec asks for a hardware Booth multiplier as a taught block, and division as an algorithm. A combinational divider would need 8 cascaded subtract-and-select stages, so a short loop of SUB/SHL instructions is the usual trade-off. For floating point we did build the divider in hardware (`FDIV`, 14 rows, question 36), because the FPU must give a correctly rounded result in one instruction.

## Logic design (Unit I, II, III)

**14. How did you design the 7-segment decoder?**
One K-map per segment over the BCD inputs W X Y Z, with 10–15 as don't cares, minimised by Quine–McCluskey (`tools/qm.py`, exact minimum cover). For example `e = YZ' + X'Z'` and `c = Z + Y' + X`. The don't cares let the groups grow, so the expressions are smaller. A blanking input (port bit 7) ANDs every segment with BI'.

**15. How does the comparator work, and how are two 4-bit comparators cascaded?**
`Xi = Ai ⊙ Bi` (XNOR) means "bit i equal". Then A > B if the first unequal bit from the top has Ai = 1: `GT = A3B3' + X3A2B2' + X3X2A1B1' + X3X2X1A0B0'`. LT is the same with A and B swapped, and `EQ = X3X2X1X0`. For cascading, the low nibble's GT/EQ/LT feed the high nibble's cascade inputs: `GT = GT4 + EQ4·GTI` (7485 style).

**16. Why is the comparator's EQ not minimised further by the K-map?**
EQ's 1s (A = B) are never adjacent on the K-map, so every minterm stays a separate prime implicant. That is why the circuit uses XNOR gates, a multi-level form, instead of a flat SOP.

**17. Where are the encoder, decoders and multiplexers?**
* **Encoders:** the keypad's priority encoder (17 keys → 5-bit code), and the priority encoders that find the leading 1 when the FPU normalises (`FADDSUB`, `ITOF`).
* **Decoders:** the opcode decoder (4 → 16) and sub-op decoders in the control unit; the register-write decoder (3 → 8); the output-port decoder (4 → 16); the FPU's operation and byte decoders; the decimal-point decoder; the 7-segment decoders.
* **Multiplexers:** the ALU result and carry, the write-back source, the next PC, the RAM address and data, the register read ports, the branch condition, the flag source (`FLAGMUX`), the program-ROM select, and the FPU's barrel shifters and result selection.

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
Hardwired. A 4 → 16 opcode decoder and two sub-decoders give one line per instruction, and each control signal is an OR of those lines, for example `MW = ST + CALL + PUSH + INT`. It is fast and small for an ISA this size. We also built the optional microprogrammed unit, `MCONTROL`: a 512 × 26 control ROM holds one microword per instruction, addressed by mapping logic (opcode, sub-op field, IR[0]). A microword bit BR ANDed with the branch condition handles conditional branches, and two multiplexers route the register fields. The `MICRO` pin selects which unit drives the CPU. Both give identical signals, which the tests check on every instruction word, so the calculator works the same either way, even when the switch is flipped in every clock cycle. A microprogrammed unit is easier to change (edit a ROM word) but needs a ROM lookup; ours has no micro-PC because every instruction takes one cycle.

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
* Interrupt build: the CPU sleeps in WAIT between keys, so BUSY only counts key processing (407 of 2020, about 20 %).

The CPU could do other work, or save power, the rest of the time.

**27. Why did you add a STAT instruction?**
The given ISA can read the key code (IN), but IN also clears key-ready, and nothing reads key-ready itself. A polling loop needs to test "has a key arrived?" without consuming it, so `STAT Rd` copies the key-ready bit into Rd. It is the polling build's status register.

## Implementation and testing

**28. How did you build such a large .circ file without drawing it by hand?**
A Python generator (`tools/gen_circ.py`) describes each subcircuit as a netlist and writes the Logisim XML. Nets are connected with named tunnels. Port positions are measured by loading probe circuits into Logisim itself through its Java API, not guessed. The generator checks that every net has one driver and that the widths match. The file is then linted by Logisim's own loader: 0 problems.

**29. How do you know the circuit is correct?**
Every block was tested against an independent Python reference, exhaustively where possible (CLA8 131 072 vectors, Booth multiplier and CMP8 all 65 536 pairs, the control unit all 65 536 instruction words). The FPU blocks were tested against an exact half-precision model (`fp16.py`), for example `FTOI` on every half-precision value. Then the whole CPU was run headless in Logisim and compared, cycle by cycle, with our Python reference model (`sim.py`) on 31 signals. That covers 137 runs and 333 166 cycles, including all demos on the actual `main` circuit with its buttons pressed and its displays read. The `main` runs are repeated with every key held for 390 cycles, so a long click counts once. Finally, the demos were clicked by hand in the Logisim GUI (report §9.5). Any mismatch was treated as a bug and fixed, never by changing the test.

**30. What was the hardest bug?**
`LD R5,[0x20]` returned the byte just stored at 0x21, and a POP returned 0. Logisim's RAM, by default, latches the read data on the clock edge, so a load saw the data from the previous cycle's address. Our design needs a combinational read during the execute phase. Setting the RAM's asynchronous-read attribute fixed it. The trace comparison pointed to the exact cycle and register.

## Floating point

**31. What is the floating-point format, and why half precision?**
IEEE-754 binary16: 1 sign bit, 5 exponent bits (bias 15) and 10 fraction bits. A number is (−1)^s × 1.f × 2^(e−15); the leading 1 is not stored. We chose 16 bits because the CPU is 8-bit: a half is exactly two bytes, so the FPU's significand datapath is only 11 bits wide (the Booth multiplier is 11 × 11, the divider has 14 rows). Single precision would need 24-bit significands and four bytes per number, which is far more hardware for a calculator that shows 5 digits. The cost is precision: about 3 significant decimal digits, and the largest number is 65504.

**32. Walk through 2.5 + 1.25 in the FPU.**
2.5 = 1.01₂ × 2¹ (`0x4100`), 1.25 = 1.01₂ × 2⁰ (`0x3D00`). 2.5 is the larger, so no swap. The exponents differ by 1, so 1.25's significand is shifted one place right (to 0.101₂). Add: 1.01 + 0.101 = 1.111₂. The leading 1 is already in place, so no normalising shift, and the exponent stays 16. The guard, round and sticky bits are 0, so no rounding: `0x4380` = 1.111₂ × 2¹ = 3.75 (report §6.7).

**33. What do the guard, round and sticky bits do?**
They keep enough of the bits that fall off the end to round correctly. G is the first bit below the 11 we keep, R the next, and S (sticky) is the OR of every bit below that, including every bit shifted out while aligning the smaller operand. Round to nearest even is then `round up = G · (R + S + lsb)`: above half (G and R or S) rounds up; exactly half (G = 1, R = S = 0) rounds to the even neighbour. Without the sticky bit, a value just above half would look like an exact tie.

**34. Why does 0.1 + 0.2 show 0.3 here, when many computers print 0.30000000000000004?**
0.1 and 0.2 are not exact in binary here either: as halves they are 0.09998 and 0.19995, and the sum is 0.29980 (`0x34CC`; it was a tie, rounded to even). The difference is the display: the program shows only the digits that half precision holds (k = 3 digits after the point here), so round(0.29980 × 1000) = 300, and the trailing zeros are dropped: `0.3`. A double-precision print shows 17 digits, so the tiny error becomes visible.

**35. Why does `1 2 3 4 5` show 12344?**
Above 8192 a half can only hold multiples of 8 (11 significant bits). Entry does M = M × 10 + d in the FPU: 1234 × 10 = 12340 is a tie between 12336 and 12344 and rounds to the even 12336; 12336 + 5 = 12341 rounds to the nearest multiple of 8, 12344. 12345 itself is not a half-precision number.

**36. How does FDIV work?**
It is a restoring array divider: the shift–subtract loop of our software `div` routine, unrolled into 14 rows of hardware. Each row (`DIVROW`) subtracts the divisor's significand from its partial remainder with a 12-bit CLA subtractor. No borrow means quotient bit 1 and the difference is passed on; a borrow means bit 0 and a multiplexer passes the old remainder on (restore). 14 quotient bits give the 11 kept bits plus guard and round; a non-zero final remainder is the sticky bit. The exponent is eA − eB + 15, or one less when mA < mB (then the quotient is below 1 and needs one normalising shift). The sign is sA ⊕ sB.

**37. What is double rounding? What was the 33.4 bug?**
Rounding a value twice can give a different answer from rounding it once. `100 ÷ 3` is 33.34375 in half precision. The first display code multiplied by 10 in the FPU: 333.4375 is not a half and rounded to 333.5; the conversion to an integer then rounded 333.5 to the even 334, so the display showed `33.4`. The fix was a new block, `FTOI`, that computes round(|x| × 10^k) exactly: m × 5^k by shift-and-add (exact), then one shift with a sticky bit and one rounding. 333.4375 rounds to 333, so it shows `33.3`. The tests caught it because the expected displays were written from decimal arithmetic, not from the model.

**38. Why flush to zero?**
Subnormal numbers (exponent 0) need a different hidden bit and an extra normalising shift on input and on output. We treat exponent 0 as zero on input, and any result below the smallest normal number, 2^−14 (about 0.000061), becomes +0. It saves hardware, and the user almost never sees the difference: a typed number is at least 0.0001, which is normal, and the display shows at most 4 digits after the point, so most results that small would show `0.` anyway. The exception is a result between 0.00005 and 0.000061. With subnormals it would round to `0.0001`; here it shows `0.`. For example, `0 . 0 0 0 1 × 0 . 6 =` (0.00006) shows `0.`.

**39. How is the decimal point placed?**
The program reads the result's exponent from FA's high byte and picks k, the digits after the point: the largest k ≤ 4 that keeps |x| × 10^k below 2048 (what 11 bits hold). It writes k into FB's low byte, and the FPU reads out the five decimal digits of round(|x| × 10^k) (`FTOI` then `BCD5`, double dabble). While the last digit is 0, k is lowered. Port 9 gets "point on, after digit k", a decoder lights that digit's point, and `LZBLANK` blanks the zeros in front.

**40. How does the 8-bit CPU talk to a 16-bit FPU?**
One byte at a time. `FLD x, Rs` writes register Rs into one of four bytes (FA.lo, FA.hi, FB.lo, FB.hi). `FRD Rd, x` reads FA.lo or FA.hi, or one decimal digit, back into a register through input 5 of the write-back multiplexer. `FOP` (FADD, FSUB, FMUL, FDIV, FCMP, ITOF, FMOV) needs no bus at all: the FPU works on FA and FB and writes FA (or FB). The CPU's flags come from the FPU for that instruction (`FLAGMUX`), so the usual branches work after it.

**41. Why only two FPU registers?**
It is an accumulator design: every operation is FA ← FA op FB, so the result is already where the next operation needs it. The program keeps the first operand in RAM (two bytes) while the second is typed. A third register (FR) was planned and dropped, because nothing needed it.

**42. How do the CPU's branches use the FPU flags?**
After FADD…FDIV, Z = "result is zero" and C = "exception" (overflow, x ÷ 0, an inf or NaN operand), so `BLT err` catches every error in one instruction. After FCMP, Z = equal, C = less, G = greater, exactly like CMP, so `BLT`, `BEQ` and `BGT` work unchanged. If an operand is NaN all three are 0 (unordered).

**43. How is a binary number turned into decimal digits in hardware?**
`BCD5` uses double dabble ("shift and add 3"): the 16 bits are shifted into five BCD digits, one bit per step, and before each shift every digit that is 5 or more gets 3 added. Then a digit that reaches 10 carries into the next digit instead of becoming 10–15. In hardware every step is a column of `ADD3` cells (33 in all), each a K-map-minimised 4-bit circuit. The integer programs do the same job in software by repeated subtraction (`dig3`).
