# CALC-8: a calculator that runs on a CPU built in Logisim-evolution

Project report for CS234AI, Applied Digital Logic Design and Computer Organization (2nd year CSE).

![The main circuit after the keys 1 2 x 9 = were pressed: the result display shows 108, BUSY = 0x0196](img/main_12x9.png)

*Figure 1. The `main` circuit in integer mode after the keys `1 2 × 9 =` were clicked. Logisim's own renderer drew it from a headless run of the file. The keypad is on the left, the CPU and program ROMs are in the middle, and the displays and lamps are on the right.*

## Contents

1. [Aim](#1-aim)
2. [What was built](#2-what-was-built)
3. [Block diagram](#3-block-diagram)
4. [Instruction set](#4-instruction-set)
5. [CPU hardware](#5-cpu-hardware)
6. [Gate-level blocks](#6-gate-level-blocks)
7. [Software](#7-software)
8. [Interrupts vs polling: measurement](#8-interrupts-vs-polling-measurement)
9. [Verification and results](#9-verification-and-results)
10. [Syllabus coverage](#10-syllabus-coverage)
11. [Changes to the given ISA and spec](#11-changes-to-the-given-isa-and-spec)
12. [Limitations and what is not done](#12-limitations-and-what-is-not-done)
13. [Reproducing everything](#13-reproducing-everything)

---

## 1. Aim

Build a working calculator in which **all arithmetic and key handling are done by a program running on an 8-bit CPU that is itself part of the circuit**. The CPU is built in Logisim-evolution. The parts taught in the course are built from gates and flip-flops: carry-look-ahead adder, Booth multiplier, magnitude comparator, K-map-minimised 7-segment decoder, and an up/down counter used as the stack pointer. The project then uses the calculator to compare interrupt-driven input with polled (programmed) I/O.

After the integer version was finished, the evaluator asked for floating point. The calculator now has a second mode, chosen by an `FP` pin. In FP mode the numbers are IEEE-754 half precision (binary16), with a decimal-point key and a five-digit display with a decimal point. All FP arithmetic (+ − × ÷ and compare) is done by a floating-point unit (FPU) inside the CPU, built at gate level like the other blocks. Integer mode is unchanged.

## 2. What was built

| Deliverable | Where | Notes |
|---|---|---|
| The circuit | `calc8.circ` | 39 circuits. `main` is the calculator; `TESTBENCH` and `TB_SP` are for the headless tests |
| CPU | `CPU` subcircuit | 8-bit, Harvard, 8 registers, flags Z/C/G, two-phase clock, hardwired control and a microprogrammed control unit chosen by a switch, interrupts, WAIT, stack, and a half-precision FPU |
| Gate-level blocks | `CLA4 CLA8 ADD16 BOOTH8 BREC PPROW CMP4 CMP8 SEG7DEC SPCOUNTER KEYLATCH` | Gates and flip-flops only |
| Floating-point unit | `FPU` and its blocks `FADDSUB FMUL FDIV FCMP FROUND ITOF FTOI BCD5 ADD3 BOOTH11 PPROW11 DIVROW ADD24 AS16 AS12 CMP16`, plus `LZBLANK` on `main` | IEEE-754 binary16. Gates, multiplexers, decoders and priority encoders, plus the CLA, Booth and comparator designs; FA and FB are Logisim registers (§6.7) |
| Microprogrammed control (optional stretch goal) | `MCONTROL` subcircuit, microcode from `tools/control_ref.py` | control ROM 512 × 26; the `MICRO` pin on `main` selects it (§5.4) |
| Assembler | `tools/asm.py` | labels, `.org .equ .db .dw .include`, expressions, listing |
| Reference models | `tools/sim.py`, `tools/fp16.py` | cycle-accurate golden model, same trace format as the circuit; exact half-precision arithmetic for the FPU |
| Circuit generator | `tools/gen_circ.py`, `tools/gen_fpu.py`, `tools/circlib.py` | writes `calc8.circ` from Python netlists |
| Programs | `programs/calc_int.asm`, `calc_poll.asm` (both include `calc_core.asm`), `calc_phase1.asm`, `calc_fp.asm`, `phase1_test.asm`, `phase2_test.asm`, `fpu_test.asm` | interrupt build, polling build, Phase 1 calculator, FP calculator, instruction tests |
| ROM images | `rom/calc_int.txt`, `rom/calc_poll.txt`, `rom/calc_phase1.txt`, `rom/calc_fp.txt` | Logisim `v2.0 raw` |
| Tests | `tests/` | unit tests, block tests, integration traces, one-command runner `tests/run_all.py` |
| Documents | `docs/report.md` (this), `docs/demo.md`, `docs/viva.md`, `README.md` | |

Program sizes: interrupt build 182 words (code up to 0xF6, including the handler at 0xF0), polling build 171 words, Phase 1 calculator 120 words, FP calculator 215 words (up to 0xD6). All fit in the 256 addresses the 8-bit PC can reach.

## 3. Block diagram

```mermaid
flowchart LR
  subgraph MAIN["main circuit"]
    KEYS["17 Buttons<br/>0–9 + − × ÷ = C ."] --> KP["KEYPAD<br/>priority encoder 17→5"]
    KP -- "KEY[4:0], KSTB" --> CPU
    CLK["Clock SYSCLK"] --> CPU
    POLLPIN["POLL pin"] --> PSEL["PROGSEL<br/>4:1 mux on {FP, POLL}"]
    FPPIN["FP pin"] --> PSEL
    MICROPIN["MICRO pin"] --> CPU
    ROMI["ROM_INT 1024×16<br/>interrupt program"] --> PSEL
    ROMP["ROM_POLL 1024×16<br/>polling program"] --> PSEL
    ROMF["ROM_FP 1024×16<br/>FP program"] --> PSEL
    PSEL -- "ROMD[15:0]" --> CPU
    CPU -- "PC[7:0]" --> EXT["Bit Extender 8→10"] --> ROMI & ROMP & ROMF
    CPU -- "P8 P7 P0 P1 P2, P9" --> LZB["LZBLANK<br/>leading-zero blanking,<br/>decimal point"]
    LZB --> RES["5 × SEG7DEC → result digits with DP"]
    CPU -- "P6 P3 P4" --> REM["3 × SEG7DEC → remainder digits"]
    CPU -- "P5" --> ST["lamps − E < = >"]
    CPU -- "BUSY, PC, IE, SLEEP, HALTED" --> MON["hex displays + lamps"]
    CPU -- "FA, FB" --> FMON["8 hex displays:<br/>FPU registers"]
  end
```

```mermaid
flowchart LR
  subgraph CPUI["CPU subcircuit"]
    ROMD["ROMD"] --> IRM["IR source:<br/>ROM word / NOP (stall) / INT word E7F0"]
    IRM --> IR["IR register<br/>(CLK ↑ = fetch)"]
    IR --> CTRL["CONTROL (hardwired) or<br/>MCONTROL (microprogrammed)"]
    FLAGS["FLAGS Z C G"] --> CTRL
    CTRL --> RF["REGFILE 8 × 8"]
    RF -- "RA, RB" --> ALU["ALU: CLA8, BOOTH8, CMP8,<br/>AND OR XOR NOT SHL SHR MOV"]
    RF -- "RA" --> FPU["FPU<br/>FA, FB, FADDSUB, FMUL, FDIV,<br/>FCMP, ITOF, FTOI, BCD5"]
    ALU -- "ALU flags" --> FM["FLAGMUX<br/>(FOPW)"]
    FPU -- "FPU flags" --> FM
    FM --> FLAGS
    ALU --> WB["write-back mux"]
    FPU -- "FRB" --> WB
    IR -- "imm8" --> WB
    RAM["DATARAM 256 × 8"] --> WB
    KL["KEYLATCH<br/>5-bit key code + key-ready"] --> WB
    WB --> RF
    SP["SPCOUNTER<br/>up/down, D flip-flops"] --> AM["RAM address mux:<br/>imm8 / SP / SP+1"]
    IR -- "imm8" --> AM
    AM --> RAM
    PC["PC register"] --> INC["+1"] --> PCM["next-PC mux:<br/>PC+1 / imm8 / RAM"]
    IR -- "imm8" --> PCM
    RAM --> PCM
    PCM --> PC
    RF -- "RA" --> IOP["IOPORTS<br/>10 output registers"]
    FF["JK flip-flops IE, SLEEP, HALTED"] --> IRM
    BUSY["BUSY counter 16-bit"]
  end
```

Execute-phase state elements are clocked by `NCLK = NOT CLK` (§5.1). The subcircuits are drawn in `docs/img/` (for example [CPU](img/CPU.png), [CONTROL](img/CONTROL.png), [ALU](img/ALU.png), [CLA4](img/CLA4.png), [BOOTH8](img/BOOTH8.png), [CMP4](img/CMP4.png), [SEG7DEC](img/SEG7DEC.png), [SPCOUNTER](img/SPCOUNTER.png), and for the FPU [FPU](img/FPU.png), [FADDSUB](img/FADDSUB.png), [FMUL](img/FMUL.png), [FDIV](img/FDIV.png), [FROUND](img/FROUND.png), [FTOI](img/FTOI.png), [BCD5](img/BCD5.png), [LZBLANK](img/LZBLANK.png)). Nets are connected by named tunnels, so every signal on a drawing carries its name.

## 4. Instruction set

16-bit instruction words, destination first, register fields use the low 3 bits of a nibble. **Bold** rows are additions to the given ISA (see §11).

| Word | Mnemonic | Operation | Flags written |
|---|---|---|---|
| `0000` | NOP | none | none |
| `1 d i i` | LDI Rd, #imm8 | Rd ← imm8 | none |
| `2 d a a` | LD Rd, [a8] | Rd ← RAM[a8] | none |
| `3 s a a` | ST Rs, [a8] | RAM[a8] ← Rs | none |
| `4 d a b` | ADD Rd, Ra, Rb | Rd ← Ra + Rb | Z, C = carry out, G = 0 |
| `5 d a b` | SUB Rd, Ra, Rb | Rd ← Ra − Rb | Z, C = borrow (Ra < Rb), G = 0 |
| `6 d a b` | AND Rd, Ra, Rb | Rd ← Ra AND Rb | Z, C = 0, G = 0 |
| `7 d a b` | OR Rd, Ra, Rb | Rd ← Ra OR Rb | Z, C = 0, G = 0 |
| `8 d a b` | XOR Rd, Ra, Rb | Rd ← Ra XOR Rb | Z, C = 0, G = 0 |
| `9 d a 0` | NOT Rd, Ra | Rd ← NOT Ra | Z, C = 0, G = 0 |
| `9 d a 1` | SHL Rd, Ra | Rd ← Ra << 1 | Z, C = Ra7 (bit shifted out), G = 0 |
| `9 d a 2` | SHR Rd, Ra | Rd ← Ra >> 1 | Z, C = Ra0 (bit shifted out), G = 0 |
| `9 d a 3` | MOV Rd, Ra | Rd ← Ra | Z, C = 0, G = 0 |
| `A d a b` | MUL Rd, Ra, Rb | Rd ← low 8 bits of Ra × Rb (Booth unit) | Z, C = 1 if product > 255, G = 0 |
| `B 0 a b` | CMP Ra, Rb | (comparator only) | Z = (Ra = Rb), C = (Ra < Rb), G = (Ra > Rb) |
| `C 0 a a` | JMP a8 | PC ← a8 | none |
| `D c a a` | BEQ / BNE / BLT / BGE / BGT a8 (c = 0..4) | if Z / not Z / C / not C / G: PC ← a8 | none |
| `E 0 a a` | CALL a8 | RAM[SP] ← PC+1, SP ← SP−1, PC ← a8 | none |
| `E 1 0 0` | RET | SP ← SP+1, PC ← RAM[SP] | none |
| `E 2 0 0` | RETI | RET, and IE ← 1 | none |
| `E 3 s 0` | PUSH Rs | RAM[SP] ← Rs, SP ← SP−1 | none |
| `E 4 d 0` | POP Rd | SP ← SP+1, Rd ← RAM[SP] | none |
| `E 5 0 0` | EI | IE ← 1 | none |
| `E 6 0 0` | DI | IE ← 0 | none |
| `E 7 F 0` | (INT, made by the hardware) | RAM[SP] ← PC, SP ← SP−1, PC ← F0, IE ← 0, SLEEP ← 0 | none |
| `F d 0 0` | IN Rd | Rd ← key code, key-ready ← 0 | none |
| `F s 1 p` | OUT p, Rs | port p ← Rs | none |
| **`F d 2 0`** | **STAT Rd** | **Rd ← key-ready status in bit 0 (bits 7..1 = 0)** | none |
| **`F s 3 x`** | **FLD x, Rs** | **one byte of the FPU ← Rs: x = 0 FA.lo, 1 FA.hi, 2 FB.lo, 3 FB.hi** | none |
| **`F d 4 x`** | **FRD Rd, x** | **Rd ← x = 0 FA.lo, 1 FA.hi; x = 2..6: decimal digit 0..4 of round(\|FA\| × 10^k), k = FB bits 2..0 (0 if k ≥ 5); x = 7 reads 0** | none |
| **`F 0 5 0`** | **FADD** | **FA ← FA + FB** | **Z = result is zero, C = exception, G = 0** |
| **`F 0 5 1`** | **FSUB** | **FA ← FA − FB** | **Z = result is zero, C = exception, G = 0** |
| **`F 0 5 2`** | **FMUL** | **FA ← FA × FB** | **Z = result is zero, C = exception, G = 0** |
| **`F 0 5 3`** | **FDIV** | **FA ← FA ÷ FB** | **Z = result is zero, C = exception, G = 0** |
| **`F 0 5 4`** | **FCMP** | **(compare only)** | **Z = (FA = FB), C = (FA < FB), G = (FA > FB); all 0 if unordered (NaN)** |
| **`F 0 5 5`** | **ITOF** | **FB ← FB.lo as a half (unsigned 8-bit integer, exact)** | **Z, C, G = 0** |
| **`F 0 5 6`** | **FMOV** | **FB ← FA** | **Z, C, G = 0** |
| **`F 0 5 7`** | **(no mnemonic)** | **nothing** | **Z, C, G = 0** |
| `F 0 F E` | WAIT | **IE ← 1** and SLEEP ← 1: stall until an interrupt (BUSY stops) | none |
| `F 0 F F` | HALT | stop (HALTED ← 1) | none |

**Addressing modes.** Register (ALU operands), immediate (`LDI`), direct/absolute (`LD`, `ST`, `JMP`, `CALL`, branches), register-indirect through SP (`PUSH`, `POP`, `CALL`, `RET`, the interrupt), and implied (`EI`, `DI`, `WAIT`, `HALT`, and the FPU operations, which always work on FA and FB). Branches are absolute (8-bit target), as in the given ISA.

**Flags.** Every ALU opcode 4 to B writes all three flags. Z means "result is zero" (for CMP: "equal"). C means carry / borrow / bit shifted out / multiply overflow (for CMP: "less"). G is set only by CMP. This makes `BLT`/`BGE` (which test C) work after both `SUB` and `CMP`, and `BEQ` work after both.

**FPU flags.** A `FOP` instruction writes the same three flags, but from the FPU: a 3-bit 2:1 multiplexer `FLAGMUX` in front of the `FLAGS` register picks the FPU's Z/C/G when the control line `FOPW` is 1, and the ALU's otherwise. So after `FADD`…`FDIV`, `BEQ` tests "result is zero" and `BLT` tests "exception" (overflow, division by zero, or an inf/NaN operand). After `FCMP`, `BLT`/`BEQ`/`BGT` work exactly as after `CMP`. `FLD` and `FRD` do not touch the flags, and the next ALU instruction writes the ALU's flags again (`fpu_test` checks this).

**Interrupts.** The key-ready latch requests an interrupt when `IE = 1`. At a fetch with `key-ready AND IE`, the IR is loaded with the internal word `E7F0` instead of `ROM[PC]`, and the PC is not advanced. Executing that word pushes the PC (the address of the instruction that was not executed), jumps to the handler at `0xF0`, and clears IE and SLEEP. The handler does `IN` (which clears key-ready), stores the key, and returns with `RETI`, which sets IE again.

## 5. CPU hardware

### 5.1 Clocking and the instruction cycle

One instruction completes in each clock cycle. One Logisim clock drives two phases:

| Edge | Elements clocked | What happens |
|---|---|---|
| `CLK` rising: **fetch** | `IRREG` (16-bit IR), `STALLFF` | IR ← INT word if `INTREQ` (and not halted), else NOP if stalled, else `ROM[PC]`. `STALLFF` records whether this cycle is a stall. |
| `CLK` falling: **execute** | everything else, clocked by `NCLK = NOT CLK` rising: register file, FLAGS, PC, RAM, SP counter, IE/SLEEP/HALTED, output ports, BUSY counter | register/RAM/SP/PC writes |

Because every execute-phase element is triggered by the same `NCLK` rising edge, they all see the same signal values: there is no race between, for example, the PC update and a RAM write that uses the PC.

The PC is written once per cycle, at the execute edge, with `PC+1` (adder), `imm8` (JMP, taken branch, CALL, INT) or `RAM` (RET, RETI). The IR has already captured `ROM[PC]` at the rising edge, so this is equivalent to "PC ← PC+1 at fetch". The single write avoids two writers to the PC in one cycle (§11).

Fetch logic (in the `CPU` subcircuit):

```
INTREQ  = KR · IE
TAKEINT = INTREQ · HALTED'
STALL   = HALTED + SLEEP · INTREQ'          (registered in STALLFF at the fetch edge)
IRNEXT  = TAKEINT ? E7F0 : (STALL ? 0000 : ROMD)
PC.EN   = BUSY.EN = NOT STALLFF
```

While the CPU is asleep in `WAIT` it executes NOPs: the PC and the BUSY counter stand still. A key press sets KR, so `INTREQ = 1` at the next fetch. That fetch loads the INT word, and its execution clears SLEEP.

### 5.2 Datapath

| Part | Built from | Function |
|---|---|---|
| `REGFILE` | 8 Logisim Registers (8-bit), 3→8 write decoder (enabled by RW), two 8:1 read multiplexers | R0..R7, two read ports (RA, RB), one write port |
| `ALU` | CLA8, BOOTH8, CMP8 (gate level) + 8-bit AND/OR/XOR/NOT gates, shift wiring, result mux (by opcode), carry mux, NOR zero detect | all ALU ops and the Z/C/G flags |
| `FPU` | FA, FB (four 8-bit registers), operation units, result / flag / read multiplexers (§6.7) | half-precision arithmetic. Input: read port RA (for `FLD`). Output: the byte `FRB` (for `FRD`) and the FPU flags |
| `FLAGMUX` | 3-bit 2:1 multiplexer, select = FOPW | flags from the ALU, or from the FPU for `FOP` |
| `FLAGS` | 3-bit register, enabled by FW | Z, C, G |
| PC | 8-bit register (enable = not stall), +1 adder, 4:1 next-PC mux | program counter |
| `DATARAM` | Logisim RAM 256×8, asynchronous read, write on NCLK | data and stack |
| RAM address / data muxes | 4:1 multiplexers | address = imm8 / SP / SP+1; data = Rs / PC+1 (CALL) / PC (INT) |
| `SPCOUNTER` | 8 D flip-flops + gates (§6.5) | stack pointer, starts at 0xFF, grows down |
| `KEYLATCH` | 5-bit register + D flip-flop + delay buffers (§6.6) | key code (0–16) and key-ready |
| write-back mux `WBMUX` | 8:1 multiplexer | Rd ← ALU (0) / imm8 (1) / RAM (2) / key code zero-extended to 8 bits (3) / key-ready status (4) / FPU byte `FRB` (5) |
| `IOPORTS` | 10 Registers (8-bit) + 4→16 decoder | output ports 0–9 (latched); the port number is IR[3:0] |
| IE, SLEEP, HALTED | J-K flip-flops | interrupt enable, WAIT state, halt |
| BUSY counter | Logisim 16-bit Counter, enable = not stall | counts the cycles in which the CPU is not waiting |
| Program ROM | on `main`: 3 × ROM 1024×16, address = PC zero-extended to 10 bits | interrupt, polling and FP programs, selected by the POLL and FP pins (`PROGSEL`) |

Output ports. 0–2 are result hundreds/tens/ones, 3–4 remainder tens/ones, 5 the status lamps (bit0 minus, bit1 E, bit2 <, bit3 =, bit4 >), 6 remainder hundreds, 7–8 result thousands / ten-thousands, and 9 the decimal point: bit 3 = on, bits 2..0 = the digit it follows, 0 = ones (§11). A digit value with bit 7 set is blank (`0x80`). On `main`, the five result digits (ports 8 7 0 1 2) pass through `LZBLANK` (§6.7), which also blanks leading zeros. So the integer programs, which write only ports 0–2, still show a right-aligned number.

### 5.3 Hardwired control unit

`CONTROL` has three decoders, three multiplexers and 21 gates:

* `OPDEC`, a 4→16 decoder on the opcode IR[15:12], gives one line `Dk` per opcode.
* `EDEC`, a 3→8 decoder on IR[10:8] enabled by `D14`, gives `E0`..`E7` = CALL, RET, RETI, PUSH, POP, EI, DI, INT.
* `FDEC`, a 4→16 decoder on IR[7:4] enabled by `D15`, gives `F0` = IN, `F1` = OUT, `F2` = STAT, `F3` = FLD, `F4` = FRD, `F5` = FOP, `F15` = WAIT/HALT (IR[0] selects between them).
* `CONDMUX` is an 8:1 multiplexer that picks the branch condition (Z, Z', C, C', G, 0, 0, 0) by IR[10:8]. Two 2:1 multiplexers choose WSEL (IR[6:4] for POP) and RSA (IR[10:8] for ST, OUT and FLD).
* The remaining gates are sums of these lines, for example `RW = D1 + D2 + (D4+…+D10) + E4 + F0 + F2 + F4`, `FW = (D4+…+D10) + D11 + F5`, `MW = D3 + E0 + E3 + E7`, `PCSEL0 = D12 + D13·COND + E0 + E7`.
* The two FPU lines are decoder outputs directly: `FLDW = F3`, `FOPW = F5`.

Control lines:

* **RW**: register write. **WSEL**: destination register, d = IR[10:8], or IR[6:4] for POP.
* **RSA**: read port A select, a = IR[6:4], or d for ST/OUT. RB is always b = IR[2:0].
* **WB**: write-back source.
* **FW**: flags write.
* **MW**: RAM write. **MADDR**: RAM address. **MDATA**: RAM write data.
* **SPEN, SPPUSH**: SP count enable and direction.
* **PCSEL**: next-PC source.
* **SETIE, CLRIE, SETSLEEP, CLRSLEEP, SETHALT**: J and K inputs of the state flip-flops.
* **INOP**: IN executing; clears key-ready.
* **OUTW**: output-port write.
* **FLDW**: FPU byte write (`FLD`): the byte on read port A goes into the FA/FB byte chosen by IR[1:0].
* **FOPW**: FPU operation (`FOP`): the result goes into FA (or FB for ITOF/FMOV), and `FLAGMUX` passes the FPU flags.

That is 21 lines, 32 bits in all (WSEL, RSA, RSB and WB are 3 bits; MADDR, MDATA and PCSEL are 2). Inside the CPU they travel as one 32-bit bus `CW`, the widest bus Logisim allows.

Control-signal table, every opcode × every control line. It is printed by `tools/control_ref.py`, the same model the `CONTROL` subcircuit was tested against for all 65 536 instruction words. "." = 0, "-" = don't care.

| Instruction | RW | WB | WSEL | RSA | FW | MW | MADDR | MDATA | SPEN | SPPUSH | PCSEL | SETIE | CLRIE | SETSLEEP | CLRSLEEP | SETHALT | INOP | OUTW | FLDW | FOPW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| NOP | . | - | - | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| LDI | 1 | imm8 | d | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| LD | 1 | RAM | d | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| ST | . | - | - | d | . | 1 | imm8 | Rs | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| ADD | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| SUB | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| AND | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| OR | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| XOR | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| NOT/SHL/SHR/MOV | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| MUL | 1 | ALU | d | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| CMP | . | - | - | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| JMP | . | - | - | a | . | . | - | - | . | . | imm8 | . | . | . | . | . | . | . | . | . |
| Bcc taken | . | - | - | a | . | . | - | - | . | . | imm8 | . | . | . | . | . | . | . | . | . |
| Bcc not taken | . | - | - | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| CALL | . | - | - | a | . | 1 | SP | PC+1 | 1 | 1 | imm8 | . | . | . | . | . | . | . | . | . |
| RET | . | - | - | a | . | . | SP+1 | - | 1 | . | RAM | . | . | . | . | . | . | . | . | . |
| RETI | . | - | - | a | . | . | SP+1 | - | 1 | . | RAM | 1 | . | . | . | . | . | . | . | . |
| PUSH | . | - | - | a | . | 1 | SP | Rs | 1 | 1 | PC+1 | . | . | . | . | . | . | . | . | . |
| POP | 1 | RAM | a | a | . | . | SP+1 | - | 1 | . | PC+1 | . | . | . | . | . | . | . | . | . |
| EI | . | - | - | a | . | . | - | - | . | . | PC+1 | 1 | . | . | . | . | . | . | . | . |
| DI | . | - | - | a | . | . | - | - | . | . | PC+1 | . | 1 | . | . | . | . | . | . | . |
| INT (internal) | . | - | - | a | . | 1 | SP | PC | 1 | 1 | imm8 | . | 1 | . | 1 | . | . | . | . | . |
| IN | 1 | key | d | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | 1 | . | . | . |
| OUT | . | - | - | d | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | 1 | . | . |
| STAT | 1 | status | d | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| FLD | . | - | - | d | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | 1 | . |
| FRD | 1 | FPU | d | a | . | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | . |
| FOP (FADD...) | . | - | - | a | 1 | . | - | - | . | . | PC+1 | . | . | . | . | . | . | . | . | 1 |
| WAIT | . | - | - | a | . | . | - | - | . | . | PC+1 | 1 | . | 1 | . | . | . | . | . | . |
| HALT | . | - | - | a | . | . | - | - | . | . | PC+1 | . | . | . | . | 1 | . | . | . | . |

Encodings: WB 0 = ALU, 1 = imm8, 2 = RAM, 3 = key code, 4 = key-ready status, 5 = FPU byte. MADDR 0 = imm8, 1 = SP, 2 = SP+1. MDATA 0 = Rs, 1 = PC+1, 2 = PC. PCSEL 0 = PC+1, 1 = imm8, 2 = RAM.

### 5.4 Microprogrammed control unit (`MCONTROL`, optional stretch goal)

`MCONTROL` produces the same 21 control lines (32 bits) as `CONTROL`, but from a **control store** (a ROM) instead of decoders and gates. The CPU contains both units. A 32-bit 2:1 multiplexer (`CTRLSEL`) passes one unit's control word to the datapath, chosen by the CPU input `UCODE`, which is wired to the **`MICRO`** pin on `main`: 0 = hardwired, 1 = microprogrammed. The two units give identical signals for every instruction word and flag value, so `MICRO` may even be poked while a program runs.

![MCONTROL](img/MCONTROL.png)

Because every CALC-8 instruction takes one clock cycle, each instruction is **one microinstruction**. There is no micro-program counter: the mapping logic turns the instruction straight into a control-store address (a "dispatch" ROM).

* **Mapping (9-bit address):** bits 8–5 = opcode IR[15:12]; bits 4–1 = SUB, which is IR[7:4] for opcode F (IN/OUT/STAT/FLD/FRD/FOP/WAIT/HALT) and IR[11:8] otherwise (`MAPMUX`, selected by a 4-input AND that detects opcode F); bit 0 = IR[0] (WAIT vs HALT).
* **Control store `CSTORE`:** ROM 512 × 26. Only 24 different microwords occur.
* **Outside the ROM** (it holds no register numbers or flags):
  * register-field routing: `WSEL = d` or `a` (microword bit WSELA, used by POP) and `RSA = a` or `d` (bit RSAD, used by ST and OUT); `RSB = b` always;
  * the branch test: `PCSEL0 = PCSEL0(field) + BR · COND`, where `COND` is the same 8:1 condition multiplexer as in §5.3 (Z, Z', C, C', G, 0, 0, 0 by IR[10:8]).

Microword format, bit 0 first: RW, WSELA, RSAD, WB(3), FW, MW, MADDR(2), MDATA(2), SPEN, SPPUSH, PCSEL(2), BR, SETIE, CLRIE, SETSLEEP, CLRSLEEP, SETHALT, INOP, OUTW, FLDW, FOPW (26 bits). The FP extension only added the last two fields; the address format did not change, because FLD, FRD and FOP are new sub-codes of opcode F.

The microcode is not typed by hand. `tools/control_ref.py` derives every microword from the reference control-signal function of §5.3 and checks, for all 65 536 instruction words × 8 flag values, that mapping + microword + routing gives exactly the reference signals (`tests/test_control.py`). The ROM contents in `calc8.circ` are generated from it. The microcode (`python3 tools/control_ref.py micro`; addresses and words in hex, other instructions of a group share the word):

| Instruction | address | microword | RW | WSELA | RSAD | WB | FW | MW | MADDR | MDATA | SPEN | SPPUSH | PCSEL | BR | SETIE | CLRIE | SETSLEEP | CLRSLEEP | SETHALT | INOP | OUTW | FLDW | FOPW |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| NOP | 000 | 000000 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| LDI | 020 | 000009 | 1 | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| LD | 040 | 000011 | 1 | . | . | 2 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| ST | 060 | 000084 | . | . | 1 | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| ADD | 080 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| SUB | 0a0 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| AND | 0c0 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| OR | 0e0 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| XOR | 100 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| NOT/SHL/SHR/MOV | 120 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| MUL | 140 | 000041 | 1 | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| CMP | 160 | 000040 | . | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| JMP | 180 | 004000 | . | . | . | . | . | . | . | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . |
| Bcc (BEQ) | 1a0 | 010000 | . | . | . | . | . | . | . | . | . | . | . | 1 | . | . | . | . | . | . | . | . | . |
| CALL | 1c0 | 007580 | . | . | . | . | . | 1 | 1 | 1 | 1 | 1 | 1 | . | . | . | . | . | . | . | . | . | . |
| RET | 1c2 | 009200 | . | . | . | . | . | . | 2 | . | 1 | . | 2 | . | . | . | . | . | . | . | . | . | . |
| RETI | 1c4 | 029200 | . | . | . | . | . | . | 2 | . | 1 | . | 2 | . | 1 | . | . | . | . | . | . | . | . |
| PUSH | 1c6 | 003180 | . | . | . | . | . | 1 | 1 | . | 1 | 1 | . | . | . | . | . | . | . | . | . | . | . |
| POP | 1c8 | 001213 | 1 | 1 | . | 2 | . | . | 2 | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . |
| EI | 1ca | 020000 | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . | . | . | . | . | . | . | . |
| DI | 1cc | 040000 | . | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . | . | . | . | . | . | . |
| INT (internal) | 1ce | 147980 | . | . | . | . | . | 1 | 1 | 2 | 1 | 1 | 1 | . | . | 1 | . | 1 | . | . | . | . | . |
| IN | 1e0 | 400019 | 1 | . | . | 3 | . | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . | . | . |
| OUT | 1e2 | 800004 | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . | . |
| STAT | 1e4 | 000021 | 1 | . | . | 4 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| FLD | 1e6 | 1000004 | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . |
| FRD | 1e8 | 000029 | 1 | . | . | 5 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . |
| FOP (FADD...) | 1ea | 2000040 | . | . | . | . | 1 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | 1 |
| WAIT | 1fe | 0a0000 | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . | 1 | . | . | . | . | . | . |
| HALT | 1ff | 200000 | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | . | 1 | . | . | . | . |

How it was tested: `MCONTROL` alone against the hardwired reference on 94 208 vectors (§9.2). The whole CPU is then run on it for all 137 integration traces, which must again equal `sim.py` on every cycle. Finally, all 137 traces are run once more with the unit switched in the middle of every clock cycle (after the fetch edge, while the control word is in use), so the units alternate from one instruction to the next. They still equal `sim.py`, so `MICRO` may be poked while a program runs. Before the FP extension, three deliberate faults were tried once, to show that these tests can fail: one flipped microcode bit made the block test fail (128 vectors); corrupting every ADD microword made the `main` overflow demo fail with `MICRO` = 1 and still pass with `MICRO` = 0, so the switch really selects the unit; and with that corrupted microcode the switched-every-cycle run failed at the first affected ADD, so it really exercises both units. By hand in the Logisim GUI, `MICRO` was poked to 1 and back to 0 while the calculator ran, and every result was right (§9.5).

Hardwired vs microprogrammed, in this design: the hardwired unit uses 3 decoders, 3 multiplexers and 21 gates and is fastest; the microprogrammed unit replaces most of that with a 13 312-bit ROM (512 × 26). Changing an instruction's behaviour then means changing a ROM word, not rewiring gates.

## 6. Gate-level blocks

The gate counts below are taken from the generated file.

### 6.1 Carry-look-ahead adder/subtractor: `CLA4`, `CLA8`, `ADD16`

`CLA4` (26 gates). With `Pi = Ai ⊕ Bi` (propagate) and `Gi = Ai·Bi` (generate):

```
C1 = G0 + P0·C0
C2 = G1 + P1·G0 + P1·P0·C0
C3 = G2 + P2·G1 + P2·P1·G0 + P2·P1·P0·C0
Si = Pi ⊕ Ci
PG = P3·P2·P1·P0                                  (group propagate)
GG = G3 + P3·G2 + P3·P2·G1 + P3·P2·P1·G0          (group generate)
```

Every carry is a two-level AND-OR of the inputs, so no carry ripples inside a group.

`CLA8` is two `CLA4` groups plus a second-level look-ahead unit on the group signals:

```
B' = B ⊕ SUB (each bit),   C0 = SUB            (SUB = 1: A + B' + 1 = A − B)
C4   = G0g + P0g·C0
COUT = G1g + P1g·G0g + P1g·P0g·C0
```

For SUB the ALU uses `C = NOT COUT` (borrow), so after `SUB`, `C = 1` exactly when `Ra < Rb`.

`ADD16` (used by the multiplier) has four `CLA4` groups and a look-ahead unit with `C4 = GG0`, `C8 = GG1 + PG1·GG0`, `C12 = GG2 + PG2·GG1 + PG2·PG1·GG0`.

### 6.2 Radix-4 Booth (bit-pair recoded) multiplier: `BREC`, `PPROW`, `BOOTH8`

The multiplier Y is cut into overlapping triplets (y2i+1, y2i, y2i−1). Each triplet becomes a digit in {−2, −1, 0, +1, +2}, so an 8-bit multiplier needs only 5 partial products instead of 8. The operands are unsigned, so y−1 = 0 and the multiplier is zero-extended (y8 = y9 = 0); the fifth group (0, 0, y7) covers the top bit.

Recoding table and the `BREC` equations (8 gates):

| y2i+1 y2i y2i−1 | digit | ONE | TWO | NEG |
|---|---|---|---|---|
| 0 0 0 | 0 | 0 | 0 | 0 |
| 0 0 1 | +1 | 1 | 0 | 0 |
| 0 1 0 | +1 | 1 | 0 | 0 |
| 0 1 1 | +2 | 0 | 1 | 0 |
| 1 0 0 | −2 | 0 | 1 | 1 |
| 1 0 1 | −1 | 1 | 0 | 1 |
| 1 1 0 | −1 | 1 | 0 | 1 |
| 1 1 1 | 0 | 0 | 0 | 1 (harmless: −0 = 0) |

```
ONE = y2i ⊕ y2i−1        TWO = y2i+1·y2i'·y2i−1' + y2i+1'·y2i·y2i−1        NEG = y2i+1
```

`PPROW` (32 gates) makes one 10-bit partial product: `Vj = (ONE·Xj + TWO·Xj−1) ⊕ NEG` for j = 0..8, and `V9 = NEG` (sign). XOR with NEG gives the one's complement. The `+1` that completes the two's complement of row i is not added separately: it is wired into the empty bit 2i of row i+1. Row i+1 is shifted 2 places left, so its bits 2i and 2i+1 are free.

`BOOTH8` has 5 `BREC`, 5 `PPROW` and 4 `ADD16`. Row i is shifted left by 2i and sign-extended to 16 bits, and the rows are summed by the CLA adders. The ALU takes the low 8 bits, and `C = P8 + … + P15` (product > 255).

**Worked example: 12 × 9** (printed by `tools/report_tables.py booth`, which mirrors the circuit):

X (multiplicand) = 12 = 00001100, Y (multiplier) = 9 = 00001001.

| group i | y(2i+1) y(2i) y(2i−1) | digit | ONE TWO NEG | row value | 10-bit row V = (ONE?X:TWO?2X:0) xor NEG |
|---|---|---|---|---|---|
| 0 | 0 1 0 | +1 | 1 0 0 | +1 × 12 × 4⁰ = +12 | 0000001100 |
| 1 | 1 0 0 | −2 | 0 1 1 | −2 × 12 × 4¹ = −96 | 1111100111 |
| 2 | 0 0 1 | +1 | 1 0 0 | +1 × 12 × 4² = +192 | 0000001100 |
| 3 | 0 0 0 | 0 | 0 0 0 | 0 | 0000000000 |
| 4 | 0 0 0 | 0 | 0 0 0 | 0 | 0000000000 |

Sum of row values = 12 − 96 + 192 = 108. The rows as the 16-bit adder operands (row 1's `+1` correction appears in OP2 at bit 2):

```
OP0  0000000000001100   (+12)    row 0: +1 x X
OP1  1111111110011100   (-100)   row 1: one's complement of 2X (= -25), shifted 2 left
OP2  0000000011000100   (+196)   row 2: X shifted 4 left (= 192), plus bit 2 = NEG1 = the +1
                                 that completes row 1's two's complement (worth 4)
OP3  0000000000000000   (+0)
OP4  0000000000000000   (+0)
sum  0000000001101100   = 108   (low 8 bits 0x6c, C = 0)
```

Row 1 is therefore worth −100 + 4 = −96 = −2 × 12 × 4, as the recoding says.

The multiplier is tested exhaustively: all 65 536 operand pairs, with the product and C compared to Python.

### 6.3 Magnitude comparator: `CMP4`, `CMP8`

K-map minimisation of a 2-bit comparator (A1A0 vs B1B0), printed by `tools/qm.py` (Quine–McCluskey with exact minimum cover):

```
GT: minterms [4, 8, 9, 12, 13, 14]
A1A0\B1B0  00  01  11  10
  00    0   0   0   0
  01    1   0   0   0
  11    1   1   0   1
  10    1   1   0   0
  GT = A1B1' + A0B1'B0' + A1A0B0'

EQ: minterms [0, 5, 10, 15]
A1A0\B1B0  00  01  11  10
  00    1   0   0   0
  01    0   1   0   0
  11    0   0   1   0
  10    0   0   0   1
  EQ = A1'A0'B1'B0' + A1'A0B1'B0 + A1A0'B1B0' + A1A0B1B0

LT: minterms [1, 2, 3, 6, 7, 11]
A1A0\B1B0  00  01  11  10
  00    0   1   1   1
  01    0   0   1   1
  11    0   0   0   0
  10    0   0   1   0
  LT = A1'B1 + A0'B1B0 + A1'A0'B0
```

EQ has no adjacent 1s, so it cannot be simplified in SOP form; it is really `(A1 ⊙ B1)(A0 ⊙ B0)`. A 4-bit SOP would have far more terms, so `CMP4` (28 gates) uses the same idea with equality signals `Xi = Ai ⊙ Bi` (XNOR). The 2-bit `GT` above equals `A1B1' + X1·A0B0'` (expand `X1` and absorb).

```
GT4 = A3B3' + X3·A2B2' + X3X2·A1B1' + X3X2X1·A0B0'
LT4 = A3'B3 + X3·A2'B2 + X3X2·A1'B1 + X3X2X1·A0'B0
EQ4 = X3X2X1X0
GT = GT4 + EQ4·GTI      LT = LT4 + EQ4·LTI      EQ = EQ4·EQI     (cascade inputs, 7485 style)
```

`CMP8` cascades two `CMP4`s. The low nibble gets `GTI, EQI, LTI = 0, 1, 0` and feeds its outputs into the high nibble's cascade inputs. It is tested on all 65 536 pairs.

### 6.4 BCD → 7-segment decoder: `SEG7DEC`

Inputs W X Y Z (W = MSB) of the BCD digit; 10–15 are don't cares. K-maps and minimised SOPs from `tools/qm.py`. The generator takes these equations directly from `qm.py`, so the circuit and the report cannot disagree.

```
segment a: minterms [0, 2, 3, 5, 6, 7, 8, 9]       segment b: minterms [0, 1, 2, 3, 4, 7, 8, 9]
WX\YZ  00  01  11  10                               WX\YZ  00  01  11  10
  00    1   0   1   1                                 00    1   1   1   1
  01    0   1   1   1                                 01    1   0   1   0
  11    x   x   x   x                                 11    x   x   x   x
  10    1   1   x   x                                 10    1   1   x   x
  a = Y + W + X'Z' + XZ                               b = X' + Y'Z' + YZ

segment c: minterms [0, 1, 3, 4, 5, 6, 7, 8, 9]    segment d: minterms [0, 2, 3, 5, 6, 8, 9]
  00    1   1   1   0                                 00    1   0   1   1
  01    1   1   1   1                                 01    0   1   0   1
  11    x   x   x   x                                 11    x   x   x   x
  10    1   1   x   x                                 10    1   1   x   x
  c = Z + Y' + X                                      d = W + YZ' + X'Z' + X'Y + XY'Z

segment e: minterms [0, 2, 6, 8]                    segment f: minterms [0, 4, 5, 6, 8, 9]
  00    1   0   0   1                                 00    1   0   0   0
  01    0   0   0   1                                 01    1   1   0   1
  11    x   x   x   x                                 11    x   x   x   x
  10    1   0   x   x                                 10    1   1   x   x
  e = YZ' + X'Z'                                      f = W + Y'Z' + XZ' + XY'

segment g: minterms [2, 3, 4, 5, 6, 8, 9]
  00    0   0   1   1
  01    1   1   0   1
  11    x   x   x   x
  10    1   1   x   x
  g = W + YZ' + X'Y + XY'
```

(Rows are WX = 00, 01, 11, 10 and columns YZ = 00, 01, 11, 10, in Gray-code order.) The decoder input is a whole output-port byte. Bit 7 is a blanking input BI, and each segment is `seg_on · BI'` (34 gates in total). The program blanks leading zeros and error results by writing `0x80`. Tested on all 256 port values.

### 6.5 Stack pointer: synchronous up/down counter from D flip-flops (`SPCOUNTER`)

Requirements: 8 bits, SP = 0xFF after reset, decrement on push (`EN = 1, PUSH = 1`), increment on pop (`EN = 1, PUSH = 0`), hold otherwise. It must also provide `SPN`, the value SP will have after the clock, because POP and RET read `RAM[SP+1]` in the same cycle.

Design decision: the flip-flops store **Q = NOT SP**. Logisim flip-flops power up as 0, so Q = 00 reads as SP = FF without a preset network. With Q = SP', a push (SP − 1) is **Q + 1** and a pop (SP + 1) is **Q − 1**.

State table (3-bit slice shown; the 8-bit counter has the same structure):

| SP | Q2 Q1 Q0 | PUSH (EN=1, PUSH=1): next SP / next Q | POP (EN=1, PUSH=0): next SP / next Q | hold (EN=0) |
|---|---|---|---|---|
| 7 | 000 | 6 / 001 | 0 / 111 | 7 / 000 |
| 6 | 001 | 5 / 010 | 7 / 000 | 6 / 001 |
| 5 | 010 | 4 / 011 | 6 / 001 | 5 / 010 |
| 4 | 011 | 3 / 100 | 5 / 010 | 4 / 011 |
| 3 | 100 | 2 / 101 | 4 / 011 | 3 / 100 |
| 2 | 101 | 1 / 110 | 3 / 100 | 2 / 101 |
| 1 | 110 | 0 / 111 | 2 / 101 | 1 / 110 |
| 0 | 111 | 7 / 000 | 1 / 110 | 0 / 111 |

D flip-flop excitation table (D = next state). The design uses the toggle condition T = Q(t) ⊕ Q(t+1), because it has a simple pattern:

| Q(t) | Q(t+1) | D | T |
|---|---|---|---|
| 0 | 0 | 0 | 0 |
| 0 | 1 | 1 | 1 |
| 1 | 0 | 0 | 1 |
| 1 | 1 | 1 | 0 |

Excitation table of the 3-bit slice (D inputs = next Q):

| Q2 Q1 Q0 | EN PUSH | D2 D1 D0 | T2 T1 T0 |
|---|---|---|---|
| 000 | 1 1 | 001 | 001 |
| 000 | 1 0 | 111 | 111 |
| 001 | 1 1 | 010 | 011 |
| 001 | 1 0 | 000 | 001 |
| 010 | 1 1 | 011 | 001 |
| 010 | 1 0 | 001 | 011 |
| 011 | 1 1 | 100 | 111 |
| 011 | 1 0 | 010 | 001 |
| 100 | 1 1 | 101 | 001 |
| 100 | 1 0 | 011 | 111 |
| 101 | 1 1 | 110 | 011 |
| 101 | 1 0 | 100 | 001 |
| 110 | 1 1 | 111 | 001 |
| 110 | 1 0 | 101 | 011 |
| 111 | 1 1 | 000 | 111 |
| 111 | 1 0 | 110 | 001 |
| any | 0 x | = Q | 000 |

Reading the T columns: counting up, bit i toggles when all lower bits are 1; counting down, when all lower bits are 0. Equations (8 bits, i = 0..7), implemented with 41 gates and 8 D flip-flops:

```
UP0 = EN·PUSH          UP(i+1) = UPi·Qi         (Q counts up   = SP decrements: push)
DN0 = EN·PUSH'         DN(i+1) = DNi·Qi'        (Q counts down = SP increments: pop)
Ti  = UPi + DNi
Di  = Qi ⊕ Ti
SPi  = Qi'      (the flip-flop's inverted output)
SPNi = Di'      (the next SP value: the pop/return address)
```

All flip-flops share one clock (NCLK), so the counter is synchronous. Tested in Logisim by `TB_SP`, which runs a 250-cycle random push/pop/hold sequence against Python: 0 mismatches.

### 6.6 Keypad encoder and key-ready latch: `KEYPAD`, `KEYLATCH`

`KEYPAD` encodes 17 keys: codes 0–9 are the digits, 10–15 are `+ − × ÷ = C`, and 16 is the decimal point `.`, added for FP mode. Seventeen inputs need a 5-bit code, so `KEYPAD` is a Logisim Priority Encoder with a 5-bit select: inputs 0–16 are the keys and inputs 17–31 are tied to 0. Its output is the key code; its group-select output is the key strobe `KSTB` (any key pressed). The integer programs ignore code 16: in `calc_core.asm`, a `BGT hret` after the `CMP` with 14 (`=`) returns at once for any larger code, and C (15) has already been handled by then. This one instruction is the only change to the integer programs.

`KEYLATCH` stores the code and remembers that a key is waiting. The rising edge of the strobe clocks a 5-bit register (`KEYREG`) and a D flip-flop `KRFF` with D = 1, so key-ready is set. Three buffers delay the strobe (`KCLK`), so the code is already stable when it is clocked in. The `IN` instruction clears key-ready through the flip-flop's asynchronous clear: `CLRKR = INOP · NCLK`, active in the execute half of the IN cycle, after the register write at the NCLK edge. Key-ready feeds `STAT` (polling) and `INTREQ = KR · IE` (interrupts).

### 6.7 Floating-point unit: `FPU` and its blocks

**Format.** IEEE-754 binary16: `s eeeee ffffffffff`. A normal number is (−1)^s × 1.f × 2^(e−15). The 11-bit significand `m = 1.f` (the hidden 1 plus 10 fraction bits) gives about 3 significant decimal digits; the largest number is 65504. Simplifications (decided after rounding): e = 0 reads as 0 and a result below 2^−14 becomes +0 (**flush to zero**, no subnormals); e = 31 (inf or NaN) as an input gives NaN `0x7E00`; every zero result is +0. One rounding mode: to nearest, ties to even. Overflow gives ±inf, x ÷ 0 gives ±inf, 0 ÷ 0 gives NaN, each with the exception flag C.

The algorithms are written twice in `tools/fp16.py`: an exact reference (Python fractions, then one rounding) and `hw_*` functions that follow the circuit step by step. The expected values of every test come from the reference.

![FPU](img/FPU.png)

*Figure 2. The `FPU` subcircuit: the byte decoders and the four FA/FB byte registers on the left, the operation units in the middle, the result, flag and `FRD` multiplexers on the right. The other FPU drawings: [FADDSUB](img/FADDSUB.png), [FMUL](img/FMUL.png), [BOOTH11](img/BOOTH11.png), [FDIV](img/FDIV.png), [DIVROW](img/DIVROW.png), [FROUND](img/FROUND.png), [FCMP](img/FCMP.png), [ITOF](img/ITOF.png), [FTOI](img/FTOI.png), [BCD5](img/BCD5.png), [ADD3](img/ADD3.png), [LZBLANK](img/LZBLANK.png).*

| Block | Built from | Job |
|---|---|---|
| `ADD24`, `AS16`, `AS12` | 6, 4, 3 `CLA4` groups + group-carry gates (`AS`: B ⊕ SUB, carry in = SUB, as in §6.1) | adders, adder/subtractors |
| `CMP16` | 4 cascaded `CMP4` (§6.3) | magnitude comparison |
| `BOOTH11` | 6 `BREC`, 6 `PPROW11` (44 gates each), 5 `ADD24` | 11 × 11 significand product |
| `DIVROW` | `AS12` + 11-bit 2:1 multiplexer | one row of the array divider |
| `FROUND` | 48 gates + 4 multiplexers | round, pack, special cases |
| `FADDSUB`, `FMUL`, `FDIV`, `FCMP`, `ITOF`, `FTOI` | the blocks above, priority encoders, barrel shifters | one operation each |
| `BCD5` | 33 `ADD3` cells (18 gates each) | 16-bit binary → 5 BCD digits |
| `FPU` | 4 × 8-bit registers, 2 decoders, multiplexers | FA, FB, result and flag selection |
| `LZBLANK` (on `main`) | 16 gates + a 3→8 decoder | leading-zero blanking and decimal point |

**FADDSUB** ([drawing](img/FADDSUB.png)). (1) Unpack; for FSUB flip B's sign. (2) Swap: `CMP16` compares |A| and |B| as 15-bit numbers (e above f, so integer order is magnitude order), and two multiplexers put the larger one in X. (3) Align: Y's significand, extended by guard, round and sticky bits (14 bits), is shifted right by d = eX − eY in a 5-stage barrel shifter (1, 2, 4, 8, 16 places). Each stage ORs the bits it shifts out into bit 0, the sticky bit. (4) `AS16` adds, or subtracts when the signs differ; since |X| ≥ |Y| the result is never negative. (5) Normalise: a priority encoder finds the leading 1, and a 4-stage left barrel shifter moves it to the top. (6) Exponent = eX − 14 + (leading-1 position + 1), with two `CLA8`. (7) `FROUND`.

Worked example **2.5 + 1.25** (from `fp16.hw_addsub`):

```
A = 2.5  = 0x4100 = 0 10000 0100000000   e = 16, m = 1.0100000000
B = 1.25 = 0x3D00 = 0 01111 0100000000   e = 15, m = 1.0100000000
swap?  no, |A| >= |B|.  d = 16 - 15 = 1
                     m (11 bits)   g r s
X aligned            10100000000   0 0 0
Y >> 1               01010000000   0 0 0
sum              0   11110000000   0 0 0      (bit 14 = carry out: 0)
normalise: leading 1 at bit 13, PE = 14, shift left 15 - 14 = 1, exponent 16 - 14 + 14 = 16
round: G = 0, so no increment.  pack: 0 10000 1110000000 = 0x4380 = 3.75
```

**FMUL.** Sign = sA ⊕ sB, exponent eA + eB − 15. `BOOTH11` is the `BOOTH8` design of §6.2 made wider: an 11-bit multiplier gives 6 radix-4 digits, so 6 partial products of 13 bits, summed by 5 `ADD24`. The 22-bit product of two significands in [1, 2) is in [1, 4): if bit 21 is set, the top 11 bits start at bit 21 and the exponent gets +1, else they start at bit 20. The next two bits are G and R, and the OR of the rest is the sticky bit.

**FDIV: restoring array divider.** It is the shift–subtract loop of the software `div` routine (§7.3), unrolled into hardware: 14 `DIVROW`s, one per quotient bit. Each row subtracts the divisor from its partial remainder with `AS12`. No borrow means quotient bit 1 and the difference goes on; a borrow means bit 0, and the row's multiplexer passes the old remainder on (restore). The quotient is floor(mA × 2^13 / mB). For 1 ÷ 3 it is `1010101010101`: m = `10101010101`, G = 0, R = 1, sticky = 1 (remainder ≠ 0), so 0x3555 = 0.33325.

**FROUND: guard, round, sticky.** G is the first bit below the kept 11, R the second, and ST the OR of all lower bits (in FADDSUB, of the bits shifted out during alignment). Round to nearest even is one AND-OR: `RND = G · (R + ST + m0)`. G = 1 with R or ST set means "more than half": round up. G = 1 with R = ST = 0 is an exact tie: round up only if m is odd. `0.1 + 0.2` is such a tie: m = `10011001100`, G = 1, R = ST = 0, m even, so no increment (0x34CC). A half-adder incrementer adds RND. A carry out of it (m was 2047) adds 1 to the exponent through a second incrementer. Then E ≤ 0 gives +0 (flush to zero), E ≥ 31 gives ±inf with the exception flag, and three multiplexers apply ZR (exact zero), INF and NaN.

**FCMP** compares the 15-bit magnitudes in `CMP16`, then fixes the order by the signs (both negative: reversed; different signs: the positive one is greater; +0 = −0). An inf/NaN operand makes all three outputs 0 (unordered). **ITOF** uses an 8→3 priority encoder to find the leading 1, a barrel shifter to normalise and a `CLA4` to add the bias.

**FTOI and the double-rounding bug.** The display needs round(|x| × 10^k), k digits after the point. The first program computed it as FMUL by 10 and then a conversion to integer: two roundings. For `1 0 0 ÷ 3 =`, 100/3 = 33.34375 in half precision; × 10 = 333.4375 is not a half and rounded to 333.5; 333.5 then rounded to the even 334, so the display showed `33.4`. `FTOI` rounds only once: |x| × 10^k = m × 5^k × 2^(e+k−25). It computes m × 5^k exactly with four shift-and-add stages (×5 = ×4 + ×1, one `ADD24` each), places it 8 bits up and shifts it right by 31 − (e + k) with a sticky barrel shifter. Bits 17..2 are then the integer and bit 1 the guard bit, and it rounds to nearest even. For 33.34375 (m = 1067, e = 20) and k = 1: 1067 × 5 = 5335; 8 bits up and shifted right by 31 − 21 = 10, the integer bits are 333, G = 0, ST = 1, so 333 and the display shows `33.3`.

**BCD5** turns that 16-bit integer into five BCD digits by double dabble ("shift and add 3"): 16 shift steps, and before each shift every BCD digit that is ≥ 5 gets 3 added, so that the shift carries into the next digit at 10 instead of 16. Cells are placed only where a digit can reach 5 at that step: 33 `ADD3` cells. The `ADD3` equations are K-map minimised by `tools/qm.py`, like `SEG7DEC`. **FPU** ([drawing](img/FPU.png)): FA and FB are each two 8-bit registers, so `FLD` writes one byte (a 2→4 decoder enabled by FLDW). All operation units work at the same time on FA and FB. A 3→8 decoder on IR[2:0], enabled by FOPW, decodes the operation: ops 0–3 write FA, ops 5–6 write FB. A multiplexer on IR[1:0] picks the FADDSUB, FMUL or FDIV result, and two 8:1 multiplexers pick the flags. `FRDMUX` returns FA.lo, FA.hi or one BCD digit.

**LZBLANK** blanks leading zeros on the result display, like the RBI/RBO chain of 7447 decoders: digit j is blanked if it is 0, has no decimal point, and every digit to its left is blanked: `BLj = Zj · DPj' · BL(j+1)`. Digit 0 is never blanked. A 3→8 decoder on port 9 bits 2..0, enabled by bit 3, lights one decimal point. So `00333` with the point after digit 1 shows `33.3`, and with the point after digit 3 shows `0.333`.

All FPU blocks are block-tested against `fp16.py` (§9.2): `ITOF`, `BCD5`, `ADD3` and `PPROW11` exhaustively, `FTOI` on every half for k = 0–4, and the others on edge cases plus random values.

## 7. Software

### 7.1 Assembler (`tools/asm.py`)

Two passes. It supports labels, `;` comments, `.org`, `.equ`, `.db`, `.dw`, `.include`, and constant expressions (`+ - * // % & | ^ << >>`, unary `-` and `~`, parentheses) through a safe expression evaluator (Python's `ast`, numbers and symbols only). Every mnemonic of §4 is supported, including `STAT` and the FPU instructions: `FLD x, Rs` (x = 0..3), `FRD Rd, x` (x = 0..6), and `FADD FSUB FMUL FDIV FCMP ITOF FMOV` without operands. It reports, with file and line: unknown mnemonics, wrong operand counts, bad registers, undefined or duplicate symbols, values that do not fit their field, code beyond 0xFF (the PC is 8 bits), and two pieces of code at the same address. Output is a Logisim `v2.0 raw` image (8 hex words per line) and a listing (address, hex word, source).

```
python3 tools/asm.py programs/calc_int.asm -o rom/calc_int.txt -l build/calc_int.lst
```

### 7.2 Reference model (`tools/sim.py`)

Cycle-accurate: one `step()` is one clock cycle with the same fetch-then-execute order, interrupt rule, stall rule and BUSY behaviour as the circuit. Its `trace_line()` prints exactly the columns the circuit harness prints (PC IR R0..R7 FZ FC FG SP IE SLEEP KR P0..P9 BUSY HALTED FA FB, 31 columns). This lets the integration test compare the two traces as text.

The FPU in `sim.py` is two 16-bit variables, FA and FB. `FLD` and `FRD` move bytes, and `FOP` calls `fp16.fop`, which uses the exact reference of `tools/fp16.py` (not the `hw_*` functions). So the model and the circuit compute every FP result in two independent ways. `tests/test_fp16.py` checks the reference's rounding against Python's own half-precision packing (`struct` format `'e'`) and checks every `hw_*` function against the reference.

```
python3 tools/sim.py rom/calc_int.txt --keys "1 2 * 9 =" [--trace]
python3 tools/sim.py rom/calc_fp.txt --keys "1 / 3 ="
python3 tools/fp16.py 2.5 0x3555        # fields and value of halves
```

### 7.3 The calculator program (`programs/calc_core.asm`)

Registers: R4 = A, R5 = B, R6 = operator (10 `+`, 11 `−`, 12 `×`, 13 `÷`, 14 compare), R7 = state. R0..R3 are scratch.

**Input state machine.** State is kept in R7 (0, 1, 2).

```mermaid
stateDiagram-v2
    [*] --> S0: power-on (clear)
    S0: S0 entering A
    S1: S1 entering B
    S2: S2 result shown
    S0 --> S0: digit / A ← 10A + d
    S0 --> S1: + − × ÷ / OP ← key
    S0 --> S1: = / OP ← compare
    S1 --> S1: digit / B ← 10B + d
    S1 --> S1: + − × ÷ / OP ← key
    S1 --> S2: = / compute, show result and lamps
    S2 --> S0: digit / clear, A ← d
    S2 --> S2: operator or = / ignored
    S0 --> S0: C / clear
    S1 --> S0: C / clear
    S2 --> S0: C / clear
```

State table (next state / action):

| Present state | digit d | `+ − × ÷` | `=` | `C` |
|---|---|---|---|---|
| S0 (R7=0) entering A | S0 / A ← 10A+d (ignored if > 255), show A | S1 / OP ← key | S1 / OP ← compare | S0 / clear, show 0 |
| S1 (R7=1) entering B | S1 / B ← 10B+d (ignored if > 255), show B | S1 / OP ← key | S2 / compute, show result, lamps | S0 / clear, show 0 |
| S2 (R7=2) result shown | S0 / clear, A ← d, show A | S2 / ignored | S2 / ignored | S0 / clear, show 0 |

**Routines.**

* `digit`: decimal entry `X ← X×10 + d` through `x10add`, which uses MUL and then ADD. A digit that would take the number over 255 is ignored (C = 1 from either operation).
* `do_add`: ADD; carry out turns on the E lamp and blanks the display.
* `do_sub`: SUB. On a borrow it computes `B − A` and turns on the minus lamp.
* `do_mul`: MUL; C (product > 255) turns on the E lamp.
* `do_div`: B = 0 is an error. Otherwise it calls `div`, then shows the quotient, and converts the remainder with `dig3` onto ports 6, 3, 4.
* `do_cmp`: CMP; then BLT/BEQ select the `<`, `=` or `>` lamp.
* `dig3`: binary → BCD by repeated subtraction of 100 and then 10 (`dv`), with leading-zero blanking.
* `showres`: writes the three digits to ports 0–2.
* `clear`: resets the registers, all displays and the lamps.

**Restoring division (`div`).** Shift–subtract on the 16-bit pair R1:R4 (partial remainder : dividend/quotient). Each step shifts the pair left, subtracts B from the remainder, and on a borrow restores it (quotient bit 0); otherwise the quotient bit is 1. The shifted-out bit 8 of the remainder is kept in R2, so the 9-bit trial subtraction works with 8-bit `SUB`: if bit 8 was set the remainder is certainly ≥ B. Worked example **100 ÷ 7** (printed by `tools/report_tables.py div`, which follows the routine step by step):

A = 100 = 01100100, B = 7 = 00000111.

| step | R (remainder) after shift-in | R − B | borrow? | action | Q register (dividend bits still to come, then quotient bits) |
|---|---|---|---|---|---|
| 1 | 0 (000000000) | −7 | yes | restore, q=0 | 11001000 |
| 2 | 1 (000000001) | −6 | yes | restore, q=0 | 10010000 |
| 3 | 3 (000000011) | −4 | yes | restore, q=0 | 00100000 |
| 4 | 6 (000000110) | −1 | yes | restore, q=0 | 01000000 |
| 5 | 12 (000001100) | 5 | no | keep, q=1 | 10000001 |
| 6 | 11 (000001011) | 4 | no | keep, q=1 | 00000011 |
| 7 | 8 (000001000) | 1 | no | keep, q=1 | 00000111 |
| 8 | 2 (000000010) | −5 | yes | restore, q=0 | 00001110 |

Quotient = 00001110 = 14, remainder = 2 (100 = 7 × 14 + 2). The calculator shows ` 14` and remainder `  2`.

### 7.4 Interrupt build and polling build

Both builds include `calc_core.asm` and differ only in `getkey`:

```asm
; calc_int.asm: sleep until the key interrupt (KEYV = RAM 0x00 key code, KEYF = 0x01 flag)
getkey: DI                   ; no interrupt between testing the flag and sleeping
        LD R0, [KEYF]
        LDI R1, #0
        CMP R0, R1
        BNE gk1              ; a key is already waiting
        WAIT                 ; IE <- 1 and sleep until the key interrupt: BUSY stops
        JMP getkey
gk1:    ST R1, [KEYF]        ; consume the key (R1 = 0)
        LD R0, [KEYV]
        RET

        .org 0xF0            ; interrupt handler: entered through the INT word
isr:    PUSH R0
        IN R0                ; key code -> R0, clears key-ready
        ST R0, [KEYV]
        LDI R0, #1
        ST R0, [KEYF]
        POP R0
        RETI

; calc_poll.asm: programmed I/O
getkey: STAT R0              ; key-ready -> bit 0
        LDI  R1, #1
        AND  R0, R0, R1
        BEQ  getkey          ; spin: BUSY counts every cycle
        IN   R0
        RET
```

### 7.5 The Phase 1 calculator (`programs/calc_phase1.asm`)

For the Phase 1 evaluation (+ and − on screen with polled input), this program uses **only Phase 1 instructions**: no stack, no MUL, no CMP, no interrupts. `test_only_phase1_instructions` checks this on the assembled image. Without CALL, each routine ends by jumping back to the key loop. `×10` is `2X + 8X` with SHL and ADD, and comparisons are `SUB` into a scratch register (C = borrow). It handles the same + and − cases as the full calculator (overflow E lamp, minus lamp, clear, entry limit, a new calculation after a result). It runs on the same circuit after loading `rom/calc_phase1.txt` into `ROM_POLL` (see `docs/demo.md`).

### 7.6 The floating-point calculator (`programs/calc_fp.asm`)

Selected by the `FP` pin (215 words, up to 0xD6). It polls for keys with `STAT`, like the polling build, and never enables interrupts. All arithmetic is done by the FPU; the CPU only moves bytes, runs the state machine and drives the display.

Registers: R4 = 0 and R5 = 1 (constants), R6 = operator (codes as in §7.3), R7 = state. RAM holds the entry M (2 bytes), the first operand A (2 bytes), f and a "point typed" flag.

**Input state machine.** The same three states as §7.3 (S0 entering A, S1 entering B, S2 result shown), with the same handling of operators, `=` (compare mode is `A = B =`) and `C`. Two things are new:

* **Entry.** The digits typed are kept as a whole number M, a half: each digit does `M ← M × 10 + d` with `ITOF` (to make 10 and d), `FMUL` and `FADD`. f counts the digits typed after the `.` key, at most 4; a fifth is ignored, and so is a digit that would overflow. The value typed is **M / 10^f**, computed by one `FDIV` when the number is used (`pow10` loads 10^f as an exact half: 0x3C00, 0x4900, 0x5640, 0x63D0 or 0x70E2). One division gives one rounding, so `0 . 1` is the half nearest to 0.1. While typing, the display shows M with the decimal point f digits from the right.
* **`.`** sets the point flag; after a result it starts a new number, like a digit.

**Result.** After `FADD`…`FDIV`, `BLT` (C = exception) lights E and blanks the display. Otherwise the sign bit (`FRD` of FA.hi, `SHL`, carry) lights the minus lamp, and the magnitude is shown. The program picks k, the number of digits after the point, from the exponent, so that |x| × 10^k stays below 2048 (11 bits, what half precision holds):

| exponent e | \|x\| | k |
|---|---|---|
| < 12 | < 0.125 | 4 |
| 12–15 | 0.125 to < 2 | 3 |
| 16–18 | 2 to < 16 | 2 |
| 19–21 | 16 to < 128 | 1 |
| ≥ 22 | ≥ 128 | 0 |

`FLD 2, R3` puts k into FB.lo, and `FRD Rd, 2..6` then reads the five decimal digits of round(|x| × 10^k), computed by `FTOI` and `BCD5`. While k > 0 and the last digit is 0, k is lowered (trailing zeros are dropped). The digits go to ports 8 7 0 1 2, and port 9 gets `0x08 + k` (point on, after digit k). `LZBLANK` blanks the leading zeros. The point is always shown in FP mode, so a whole number shows as `4.`.

**Compare mode** uses `FCMP` and the same lamps as integer mode. After `=` the result display is blank.

## 8. Interrupts vs polling: measurement

The BUSY counter counts the clock cycles in which the CPU is not stalled. Each demo was run on both builds with identical key timing: first key at cycle 20, then one key every 400 cycles. The same numbers appear in the headless circuit runs (§9), where the circuit's BUSY column equals the model's on every cycle.

| demo | keys | cycles | BUSY interrupt build | BUSY polling build | CPU busy (interrupt) |
|---|---|---|---|---|---|
| mul_12x9 | `1 2 * 9 =` | 2020 | 407 | 2020 | 20 % |
| div_100by7 | `1 0 0 / 7 =` | 2420 | 640 | 2420 | 26 % |
| add_overflow | `2 0 0 + 1 0 0 =` | 3220 | 614 | 3220 | 19 % |
| sub_negative | `5 - 9 =` | 1620 | 325 | 1620 | 20 % |
| cmp_less | `3 7 = 5 2 =` | 2420 | 491 | 2420 | 20 % |
| cmp_equal | `4 4 = 4 4 =` | 2420 | 493 | 2420 | 20 % |
| cmp_greater | `5 2 = 3 7 =` | 2420 | 494 | 2420 | 20 % |
| clear | `1 2 * 9 = C` | 2420 | 479 | 2420 | 20 % |
| add_25p17 | `2 5 + 1 7 =` | 2420 | 503 | 2420 | 21 % |
| div_by_zero | `5 / 0 =` | 1620 | 304 | 1620 | 19 % |
| div_255by16 | `2 5 5 / 1 6 =` | 2820 | 765 | 2820 | 27 % |
| div_rem_3dig | `2 5 4 / 1 2 7 =` | 3220 | 850 | 3220 | 26 % |
| div_rem_big | `2 5 3 / 1 2 7 =` | 3220 | 861 | 3220 | 27 % |
| mul_overflow | `1 6 * 1 6 =` | 2420 | 458 | 2420 | 19 % |
| sub_zero | `7 - 7 =` | 1620 | 323 | 1620 | 20 % |
| entry_limit | `2 5 6 =` | 1620 | 292 | 1620 | 18 % |
| new_after_res | `1 + 1 = 3 + 4 =` | 3220 | 637 | 3220 | 20 % |
| **all** | | 41140 | 8936 | 41140 | 22 % |

BUSY over time for `1 2 × 9 =` (sampled every 100 cycles):

| cycle | key pressed in this interval | BUSY interrupt | BUSY polling |
|---|---|---|---|
| 100 | 1 | 100 | 100 |
| 200 | - | 123 | 200 |
| 300 | - | 123 | 300 |
| 400 | - | 123 | 400 |
| 500 | 2 | 202 | 500 |
| 600 | - | 202 | 600 |
| 700 | - | 202 | 700 |
| 800 | - | 202 | 800 |
| 900 | C (×) | 244 | 900 |
| 1000 | - | 244 | 1000 |
| 1100 | - | 244 | 1100 |
| 1200 | - | 244 | 1200 |
| 1300 | 9 | 319 | 1300 |
| 1400 | - | 319 | 1400 |
| 1500 | - | 319 | 1500 |
| 1600 | - | 319 | 1600 |
| 1700 | E (=) | 398 | 1700 |
| 1800 | - | 407 | 1800 |
| 1900 | - | 407 | 1900 |
| 2000 | - | 407 | 2000 |

**Interpretation.** With polling, the CPU executes the `STAT / LDI / AND / BEQ` loop all the time, so BUSY equals the cycle count. In the interrupt build, BUSY climbs only while a key is being processed. In the table above that is 42 to 88 cycles per key: the interrupt, the handler, the state machine and the BCD display. The longest in any demo is 266 cycles, the `=` of 253 ÷ 127, which divides and converts a three-digit remainder. BUSY is frozen while the CPU sleeps in WAIT. The first interval also includes the start-up `clear` routine. Over all demos the CPU is busy 22 % of the time; the rest of the time it is free (in real hardware it could be powered down). The test uses one key every 400 cycles. On real hardware clocked at a few MHz, human key presses would be about a million cycles apart, so the interrupt-driven CPU would be idle almost all the time, while the polling CPU would still be 100 % busy.

These numbers are from the current programs. The `.` key added one instruction (`BGT hret`, §6.6) to the integer state machine, so each operator key (+ − × ÷) costs one cycle more than before the FP extension: for example `1 2 × 9 =` now takes 407 busy cycles instead of 406, and the compare demos, which have no operator key, are unchanged. The FP program polls, so in FP mode BUSY counts every cycle, as in the polling build.

## 9. Verification and results

### 9.1 How it was tested

Each layer was checked on its own before the next was built on it:

1. **Primitive geometry.** Port positions of every Logisim primitive used were measured by loading a probe circuit into Logisim itself through its Java API (`tools/harness/LogiHarness.java`), not guessed.
2. **Static checks while generating.** Every net has exactly one driver and at least one reader, all ports on a net have the same bit width, no two nets share a point, labels follow Logisim's rules (§9.4). After generation, Logisim's own loader is used to lint the file for unconnected inputs, dangling wires and width conflicts: **0 problems**.
3. **Block tests.** Test vectors are applied to each subcircuit headless, exhaustively where cheap. All expected values come from independent Python references (`sim.py`'s ALU, `qm.py`, `control_ref.py`, `fp16.py`), never from the circuit. The FPU blocks are tested against `fp16.py`, which computes each result exactly with fractions and rounds once. Its rounding is itself checked against Python's own half-precision packing (`struct` format `'e'`) on 20 000 random values; flush-to-zero is applied on top.
4. **Cross-check with Logisim's own test-vector runner** (`Logisim-evolution -w`) on four circuits.
5. **Sequential tests.** The SP counter in `TB_SP`, 250 random push/pop/hold cycles.
6. **CPU integration (TESTBENCH).** The assembled ROM image and a scripted key sequence are loaded, the CPU runs headless, and **all 31 trace columns are compared with `sim.py` on every cycle**: PC, IR, R0–R7, Z, C, G, SP, IE, SLEEP, KR, P0–P9, BUSY, HALTED and the FPU registers FA and FB. This covers the three instruction-test programs (`phase1_test`, `phase2_test`, `fpu_test`), every acceptance demo in both integer builds, the Phase 1 calculator and the floating-point calculator.
7. **Whole system (`main`)**, the circuit a user clicks. The POLL and FP pins are set and the keypad Buttons are pressed (their state is set exactly as the Poke Tool sets it). The 31 columns are again compared on every cycle. In addition, on every cycle, every 7-segment display (with its decimal point and leading-zero blanking), status lamp, BUSY/PC hex digit, FA/FB hex digit and mode lamp is read at its input pins and must show what its port or signal holds. At the end, the decoded digits must read the expected answer.
8. **The checks themselves were checked.** A deliberately broken copy of the circuit (the LESS and GREATER lamp labels swapped) must fail, and it does, at the first cycle where the `<` lamp should light.
9. **Long key presses.** A person's click holds a Button down for many clock cycles. The 67 `main` runs are repeated with every key held for 390 cycles (keys are 400 cycles apart), and every trace must still equal the model. It does, so a held key is read once: the key-ready flip-flop is set by the rising edge of the key strobe, not by its level.
10. **By hand in the Logisim GUI** (§9.5): the demos were clicked with the mouse in Logisim-evolution itself.
11. **Microprogrammed control.** `MCONTROL` is block-tested like `CONTROL`. All 137 integration traces are run again with the CPU on `MCONTROL`, and once more with the control unit switched in the middle of every cycle (§5.4).

### 9.2 Test summary

From `python3 tests/run_all.py --regen` (excerpt of the log; the comments in brackets were added):

```
lint problems: 0
Ran 62 tests in 2.807s
OK
CLA4: 512 vectors, 0 failed                [exhaustive]
CLA8: 131072 vectors, 0 failed             [exhaustive: A, B, SUB]
ADD16: 4007 vectors, 0 failed              [edge cases + random]
CMP4: 1024 vectors, 0 failed               [exhaustive incl. cascade inputs]
CMP8: 65536 vectors, 0 failed              [exhaustive]
SEG7DEC: 256 vectors, 0 failed             [exhaustive]
BREC: 8 vectors, 0 failed                  [exhaustive]
PPROW: 1536 vectors, 0 failed              [exhaustive]
BOOTH8: 65536 vectors, 0 failed            [exhaustive]
ALU: 14611 vectors, 0 failed               [769 operand pairs x every operation]
CONTROL: 94208 vectors, 0 failed           [all 65536 instruction words; branches x all flag values]
MCONTROL: 94208 vectors, 0 failed          [the same vectors on the microprogrammed unit]
KEYPAD: 21 vectors, 0 failed               [17 keys incl. '.']
ADD24: 6006 vectors, 0 failed              [FPU blocks from here on]
AS16: 10072 vectors, 0 failed
AS12: 10072 vectors, 0 failed
CMP16: 6049 vectors, 0 failed
PPROW11: 12288 vectors, 0 failed           [exhaustive]
BOOTH11: 14169 vectors, 0 failed           [11 x 11-bit mantissa product]
DIVROW: 10006 vectors, 0 failed
FROUND: 12000 vectors, 0 failed
FADDSUB: 45200 vectors, 0 failed           [edge cases + random + close pairs, add and subtract]
FMUL: 29600 vectors, 0 failed
FDIV: 10350 vectors, 0 failed              [a one-off run of 29600 vectors also passed]
FCMP: 23276 vectors, 0 failed
ITOF: 256 vectors, 0 failed                [exhaustive]
FTOI: 333680 vectors, 0 failed             [every half x k = 0..4, samples for k = 5..7]
ADD3: 16 vectors, 0 failed                 [exhaustive]
BCD5: 65536 vectors, 0 failed              [exhaustive]
LZBLANK: 6000 vectors, 0 failed
FPU: 8000 vectors, 0 failed                [clocked: loads, every operation, reads, flags]
TB_SP: 250 cycles, 0 mismatches
official -w SEG7DEC: exit 0; Passed: 256, Failed: 0
official -w CMP4: exit 0; Passed: 1024, Failed: 0
official -w BREC: exit 0; Passed: 8, Failed: 0
official -w CLA4: exit 0; Passed: 512, Failed: 0
CIRCUIT BLOCK TESTS: PASS
INTEGRATION: 137/137 traces identical to the model, 333166 cycles compared, 92s
INTEGRATION: 67/67 traces identical to the model, 166140 cycles compared, keys held 390 cycles on main, 46s
INTEGRATION: 137/137 traces identical to the model, 333166 cycles compared, microprogrammed control, 88s
INTEGRATION: 137/137 traces identical to the model, 333166 cycles compared, control unit switched every cycle, 91s

SUMMARY
  PASS  ROM images (rom/*.txt)         4 programs assembled
  PASS  calc8.circ generated + lint    lint problems: 0
  PASS  Python unit tests              62 tests, OK (3s)
  PASS  Circuit block tests            31 subcircuits, 1075111 vectors, 0 failed; Logisim -w: 4 circuits; SP counter: 250 cycles, 0 mismatches (249s)
  PASS  Integration traces             137/137 traces identical, 333166 cycles compared (92s)
  PASS  Long key presses (390 cycles)  67/67 main traces identical, 166140 cycles compared (46s)
  PASS  Microprogrammed control        137/137 traces identical, 333166 cycles compared (88s)
  PASS  MICRO switched every cycle     137/137 traces identical, 333166 cycles compared (91s)
ALL TESTS PASS
```

The 137 integration traces:

| Group | Runs | What |
|---|---|---|
| `phase1`, `phase2`, `fpu` | 3 | instruction tests: every ALU op and flag, LD/ST, branches taken and not taken, STAT/IN polling (Phase 1); MUL with overflow, nested CALL/RET, PUSH/POP, three key interrupts with RETI, WAIT, EI/DI (Phase 2); every FPU instruction: FLD, FRD of bytes and decimal digits, every FOP with its flags, inf and NaN, overflow, and the flags switching back to the ALU (`fpu_test`) |
| `int:*`, `poll:*` | 34 | every acceptance demo, both integer builds, on TESTBENCH |
| `p1:*` | 12 | Phase 1 calculator on TESTBENCH |
| `fp:*` | 21 | floating-point calculator on TESTBENCH |
| `main:int:*`, `main:poll:*`, `main:p1:*`, `main:fp:*` | 67 | the same demos on the `main` circuit, keypad buttons pressed, displays and lamps checked each cycle |

### 9.3 Acceptance demos

All pass in `sim.py`, in the headless TESTBENCH run (identical traces), and on the `main` circuit with the Buttons pressed (identical traces, and the decoded displays shown here). The result display now has five digits with leading zeros blanked, so a result is shown right-aligned. The last column is the check by hand in the Logisim GUI (§9.5):

| Demo | Keys | Result display | Remainder | Lamps | sim | TESTBENCH | main | GUI |
|---|---|---|---|---|---|---|---|---|
| 12 × 9 = 108 | `1 2 × 9 =` | `108` | | | ✔ | ✔ | ✔ | ✔ |
| 100 ÷ 7 = 14 r 2 | `1 0 0 ÷ 7 =` | `14` | `  2` | | ✔ | ✔ | ✔ | ✔ |
| 200 + 100 → overflow | `2 0 0 + 1 0 0 =` | blank | | E | ✔ | ✔ | ✔ | ✔ |
| 5 − 9 → −4 | `5 − 9 =` | `4` | | − | ✔ | ✔ | ✔ | ✔ |
| compare 37 vs 52 | `3 7 = 5 2 =` | blank | | < | ✔ | ✔ | ✔ | ✔ |
| compare 44 vs 44 | `4 4 = 4 4 =` | blank | | = | ✔ | ✔ | ✔ | ✔ |
| compare 52 vs 37 | `5 2 = 3 7 =` | blank | | > | ✔ | ✔ | ✔ | ✔ |
| C clears | `1 2 × 9 = C` | `0` | | | ✔ | ✔ | ✔ | ✔ |
| BUSY: polling vs interrupt | any | | | | ✔ | ✔ | ✔ | ✔ |

Each is checked in both builds. Extra cases: 25+17, ÷0 (E), 255÷16 = 15 r 15, 254÷127 = 2 r 0, 253÷127 = 1 r 126 (three-digit remainder), 16×16 (E), 7−7 = 0, the 0–255 entry limit, and a new calculation straight after a result. Display images from headless runs: [12 × 9](img/main_12x9.png) (interrupt build), [5 − 9](img/main_5minus9_poll.png) (polling build).

**Floating-point mode** (`FP` pin = 1, program `calc_fp.asm` in `ROM_FP`). The numbers are IEEE-754 half precision (1 sign, 5 exponent and 10 fraction bits, about 3 significant decimal digits); the expected displays were written from ordinary decimal arithmetic, not from the model. The decimal point is always shown in FP mode, and leading zeros are blanked. The GUI column marks the ten FP demos that were clicked by hand (§9.5); the others were checked only in the headless runs.

| Demo | Keys | Result display | Lamps | sim | TESTBENCH | main | GUI |
|---|---|---|---|---|---|---|---|
| 2.5 + 1.25 | `2 . 5 + 1 . 2 5 =` | `3.75` | | ✔ | ✔ | ✔ | ✔ |
| 1.5 × 2.5 | `1 . 5 × 2 . 5 =` | `3.75` | | ✔ | ✔ | ✔ | |
| 7 ÷ 2 | `7 ÷ 2 =` | `3.5` | | ✔ | ✔ | ✔ | |
| 1 ÷ 3 | `1 ÷ 3 =` | `0.333` | | ✔ | ✔ | ✔ | ✔ |
| 100 ÷ 3 | `1 0 0 ÷ 3 =` | `33.3` | | ✔ | ✔ | ✔ | ✔ |
| 22 ÷ 7 | `2 2 ÷ 7 =` | `3.14` | | ✔ | ✔ | ✔ | ✔ |
| 0.1 + 0.2 | `0 . 1 + 0 . 2 =` | `0.3` | | ✔ | ✔ | ✔ | |
| 1 − 2.5 | `1 − 2 . 5 =` | `1.5` | − | ✔ | ✔ | ✔ | ✔ |
| 2 + 2 | `2 + 2 =` | `4.` | | ✔ | ✔ | ✔ | |
| 0.5 − 0.5 | `0 . 5 − 0 . 5 =` | `0.` | | ✔ | ✔ | ✔ | |
| 200 × 300 | `2 0 0 × 3 0 0 =` | `60000.` | | ✔ | ✔ | ✔ | ✔ |
| 30000 × 3 → overflow | `3 0 0 0 0 × 3 =` | blank | E | ✔ | ✔ | ✔ | |
| 5 ÷ 0 | `5 ÷ 0 =` | blank | E | ✔ | ✔ | ✔ | ✔ |
| compare 3.5 vs 2 | `3 . 5 = 2 =` | blank | > | ✔ | ✔ | ✔ | ✔ |
| compare 2 vs 2.0 | `2 = 2 . 0 =` | blank | = | ✔ | ✔ | ✔ | |
| compare 0.5 vs .75 | `0 . 5 = . 7 5 =` | blank | < | ✔ | ✔ | ✔ | |
| entry with a point | `1 2 . 3 4` | `12.34` | | ✔ | ✔ | ✔ | |
| a fifth digit after the point is ignored | `0 . 0 0 0 1 2` | `0.0001` | | ✔ | ✔ | ✔ | |
| 12345 is not a half-precision number | `1 2 3 4 5` | `12344.` | | ✔ | ✔ | ✔ | ✔ |
| C clears | `1 2 . 3 4 C` | `0.` | | ✔ | ✔ | ✔ | ✔ |
| new calculation after a result | `1 . 5 × 2 . 5 = 4` | `4.` | | ✔ | ✔ | ✔ | |

![The main circuit in FP mode after 2 2 / 7 =: the result display shows 3.14, FA = 4249](img/main_fp_22by7.png)

*Figure 3. `main` in FP mode after `2 2 ÷ 7 =`, drawn by Logisim's renderer from a headless run: the result shows `3.14`, and the FPU register displays show FA = `4249` (3.1426, the half nearest to 22/7) and FB = `4702` (FB's low byte holds k = 2). Also drawn: [1 − 2.5 = 1.5 with the minus lamp](img/main_fp_1minus2p5.png).*

### 9.4 Bugs found by the tests (and fixed in the circuit, not in the tests)

| Symptom | Cause | Fix |
|---|---|---|
| `LD R5,[0x20]` returned the byte just stored to 0x21; `POP` returned 0 | Logisim's RAM latches its read data on the clock edge by default, but the design needs a combinational read in the execute phase | RAM attribute `asyncread = true`; writes stay on the NCLK edge |
| The test bench's program/key ROMs held only 256 words | Without an explicit `contents` attribute Logisim falls back to 256×8 contents, whatever the address width says | the generator always writes contents of the right size |
| GUI removed the labels `Clock` and `RAM` with a warning | a label may not equal a component name (case-insensitive) | renamed (SYSCLK, DATARAM); the generator now checks every label against all Logisim tool and circuit names |
| A pin label `d` clashed with `D` | labels are unique case-insensitively | renamed |
| Two display wires touched | routing | each segment wire has its own track; the generator rejects shared points |
| `1 0 0 ÷ 3 =` showed `33.4` instead of `33.3` | the display path rounded twice: 100 ÷ 3 is 33.34375 in half precision; FMUL by 10 rounded 333.4375 to 333.5, and the conversion to an integer rounded 333.5 to the even 334 | `FTOI` computes round(\|FA\| × 10^k) exactly (mantissa × 5^k with shift-and-add, then one shift with a sticky bit), so there is a single rounding. The `FTOI` block test covers every half-precision value with k = 0–4, the values the display uses |

### 9.5 Check by hand in the Logisim GUI

The integer checks were made before the floating-point extension, when the result display had three digits. The FP demos were clicked later, on the extended circuit (the end of this section).

`calc8.circ` was opened in the Logisim-evolution 5.1.0 GUI on macOS, and the keys were clicked with the mouse, following `docs/demo.md`: Auto-Tick Frequency 4.0 kHz, Auto-Tick Enabled, Poke Tool. The file opened with no dialog or warning. Before any key, the result showed `0` and the interrupts-enabled and WAIT lamps were on.

| Program | Clicked | Shown |
|---|---|---|
| interrupt build (POLL reset value `0x0`) | `1 2 x 9 =` | `108` |
| | `C 1 0 0 / 7 =` | ` 14`, remainder `  2` |
| | `C 5 - 9 =` | `  4`, − lamp |
| | `C 3 7 = 5 2 =` | `<` lamp |
| | `C 2 0 0 + 1 0 0 =` | blank, E lamp |
| | `C` | `  0`, lamps off |
| | `4 4 = 4 4 =` | `=` lamp |
| | `C 5 2 = 3 7 =` | `>` lamp |
| | no key for 4 s | BUSY did not change; interrupts-enabled and WAIT lamps on |
| polling build (POLL **Reset value** set to `0x1`, then **Simulate > Reset Simulation**) | no key | BUSY kept climbing, about 2 000 cycles per second (the full 4.0 kHz tick rate, two ticks per cycle); interrupts-enabled and WAIT lamps off |
| | `1 2 x 9 =` | `108` |
| | `C 5 - 9 =` | `  4`, − lamp |
| Phase 1 calculator (`rom/calc_phase1.txt` loaded into `ROM_POLL` with **Load Image…**, then Reset Simulation) | `1 2 + 3 4 =` | ` 46` |
| | `C 9 9 - 1 0 0 =` | `  1`, − lamp |

Load Image… read the file without asking for its format. The extra cases of §9.3 (÷0, three-digit remainders and so on) were not repeated by hand; the headless runs of `main` cover them.

**Microprogrammed control.** After `MCONTROL` was added, a copy of the generated `calc8.circ` was opened the same way (interrupt build, 4.0 kHz, Poke Tool) and the `MICRO` pin was poked by hand while the clock ran:

| Step | Clicked | Shown |
|---|---|---|
| `MICRO` poked from 0 to 1 while the CPU slept | | `MICRO` pin shows `1`; result still `0`, interrupts-enabled and WAIT lamps still on |
| on `MCONTROL` (`MICRO` = 1) | `1 2 x 9 =` | `108`; BUSY `0196` (406 cycles, the same count as `sim.py` gave for the program of that time; the `.` key later added one cycle, §8) |
| | `C 1 0 0 / 7 =` | ` 14`, remainder `  2` |
| | `C 5 - 9 =` | `  4`, − lamp |
| | `C 3 7 = 5 2 =` | `<` lamp |
| `MICRO` poked back to 0 in the middle of a calculation | `C 2 5 3 /`, poke `MICRO`, `1 2 7 =` | `  1`, remainder `126`; `MICRO` pin shows `0` |
| `MCONTROL` double-clicked in the circuit list | | the mapping logic, `CSTORE` (then ROM 512 × 24; 512 × 26 since FLDW and FOPW were added) and the microword fields |

![Logisim GUI after clicking 1 2 x 9 =: the result displays show 108](img/gui_12x9.jpg)

*Figure 4. Part of the Logisim-evolution window (dark theme, zoom 100 %) after `1 2 x 9 =` was clicked by hand in the interrupt build.*

**Floating-point mode.** After the FP extension, a scratch copy of the generated `calc8.circ` was opened in the same GUI (Logisim-evolution 5.1.0, macOS, dark theme), following `docs/demo.md` §5: Auto-Tick Frequency 4.0 kHz, the `FP` pin's **Reset value** set to `0x1` with the Select Tool, **Simulate > Reset Simulation**, Auto-Tick Enabled, Poke Tool. Each key was pressed with the mouse. At 80 % zoom the decimal point is small, so it was read on the `DP` outputs of `LZBLANK` (the lit one is bright green) and for the first two demos also read at 100 % or 200 % zoom. FA was read on its hex display. For every row, the display, the lamps and FA are what `sim.py` gives for the same keys. FB matched too, as far as it could be read (Logisim's navigation button covers its last digit).

| Clicked | Shown | FA |
|---|---|---|
| `2 . 5 + 1 . 2 5 =` | `3.75` | `4380` |
| `C 2 2 / 7 =` | `3.14` | `4249` |
| `C 1 / 3 =` | `0.333` | `3555` |
| `C 1 - 2 . 5 =` | `1.5`, − lamp | `be00` |
| `C 2 0 0 x 3 0 0 =` | `60000.` | `7b53` |
| `C 5 / 0 =` | blank, E lamp | `7c00` (+inf) |
| `C 3 . 5 = 2 =` | blank, `>` lamp | `4300` |
| `C 1 0 0 / 3 =` | `33.3` | `502b` |
| `C 1 2 3 4 5` | `12344.` | `7207` |
| `C` | `0.` | `0000` |

The `interrupts enabled` and `WAIT` lamps stayed off and BUSY kept counting between key presses, because the FP program polls (§8). The other FP cases of §9.3 were not clicked by hand.

![Logisim GUI in FP mode after clicking 1 0 0 / 3 =: the result displays show 33.3 and FA = 502b](img/gui_fp_100by3.jpg)

*Figure 5. Part of the Logisim-evolution window (dark theme, zoom 80 %) after `1 0 0 / 3 =` was clicked by hand in FP mode. The result shows `33.3`; on the left, the `DP1` output of `LZBLANK` is the bright one. FA (bottom right) is `502b`, 33.34375 in half precision.*

## 10. Syllabus coverage

| Unit | Topic | Where in the build | Where in this report |
|---|---|---|---|
| I | Booth / bit-pair recoded multiplication | `BREC`, `PPROW`, `BOOTH8` (radix-4, 5 partial products), MUL | §6.2 (table, worked example 12 × 9) |
| I | Integer division (restoring) | `div` routine in `calc_core.asm` (shift–subtract with 9-bit trial) | §7.3 (worked example 100 ÷ 7) |
| I | Restoring division in hardware (array divider) | `FDIV`: 14 `DIVROW`s, trial subtraction + restore multiplexer per row | §6.7 (1 ÷ 3) |
| I | IEEE-754 floating point: add / subtract / multiply / divide, normalisation, rounding | `FPU`: `FADDSUB`, `FMUL` (Booth 11 × 11), `FDIV`, `FROUND` (guard, round, sticky; round to nearest even), `FCMP`; the FP calculator | §6.7 (worked example 2.5 + 1.25), §7.6 |
| I | Binary → BCD conversion | `BCD5` (double dabble, 33 `ADD3` cells); `dig3` (repeated subtraction, software) | §6.7, §7.3 |
| I | K-map / Quine–McCluskey minimisation | `SEG7DEC` (equations generated by `tools/qm.py`), comparator, `ADD3` | §6.3, §6.4, §6.7 |
| II | Carry-look-ahead adder | `CLA4`, `CLA8` (two-level look-ahead), `ADD16`; in the FPU `ADD24`, `AS16`, `AS12` | §6.1, §6.7 |
| II | Magnitude comparator | `CMP4` (7485-style), `CMP8` cascade, CMP instruction, compare mode; `CMP16` in `FADDSUB` and `FCMP` | §6.3, §6.7 |
| II | Encoder | `KEYPAD` priority encoder (17 keys → 5-bit code) | §6.6 |
| II | Priority encoder for normalisation | leading-1 detection in `FADDSUB` (16 → 4) and `ITOF` (8 → 3) | §6.7 |
| II | Barrel shifter (multiplexer stages) | `FADDSUB` alignment (with sticky bit) and normalisation, `ITOF`, `FTOI` | §6.7 |
| II | Decoder | `OPDEC`, `EDEC`, `FDEC` (control), register-write decoder, port decoder (4 → 16), FPU operation and byte decoders, decimal-point decoder, `SEG7DEC` | §5.3, §6.4, §6.7 |
| II | Multiplexer | ALU result/carry, write-back, PC, RAM address/data, register read ports, flag source (`FLAGMUX`), program select (`PROGSEL`, 4:1), FPU result and read multiplexers | §5.2, §6.7 |
| II | Registers | register file, IR, FLAGS, PC, output ports, key register, FA and FB | §5.2 |
| III | Synchronous up/down counter from flip-flops | `SPCOUNTER` (8 D flip-flops) | §6.5 (state, excitation tables, equations) |
| III | State machine with diagram + table | calculator input FSM (R7), also used by the FP calculator | §7.3, §7.6 |
| IV | ISA, addressing modes, branches | 42 instructions (33 integer + 9 FPU), 5 addressing modes, 5 branch conditions | §4 |
| IV | Stack, CALL/RET, subroutines | SP counter, CALL/RET/PUSH/POP, nested subroutines in `calc_core.asm` | §4, §6.5, §7.3 |
| IV | Assembler | `tools/asm.py` | §7.1 |
| V | Fetch/execute, control signals | two-phase clock, fetch logic | §5.1 |
| V | Hardwired control | `CONTROL` | §5.3 (full control-signal table) |
| V | Microprogrammed control | `MCONTROL` (control ROM 512 × 26, mapping logic, `MICRO` switch) | §5.4 (microword format, microcode) |
| V | ROM/RAM | three program ROMs 1024×16, data RAM 256×8 | §5.2 |
| V | Interrupts vs programmed I/O | key interrupt, INT word, WAIT, RETI; polling build; BUSY counter | §4, §5.1, §7.4, §8 |

## 11. Changes to the given ISA and spec

All of these are implemented identically in `sim.py`, `asm.py`, `control_ref.py` and the circuit (the integration tests would fail otherwise).

1. **New instruction `STAT Rd` (`F d 2 0`)**: Rd ← key-ready in bit 0. The given ISA has no way to read the key-ready status, which the polling build needs ("loop on a status bit").
2. **`WAIT` also sets IE.** If the program did `EI` then `WAIT`, a key arriving between them would be handled before the WAIT, and the CPU would then sleep with that key already stored (a lost wake-up). The program checks for a key with interrupts disabled, then `WAIT` enables interrupts and sleeps in one step.
3. **The INT word also clears SLEEP** (it is what wakes the CPU from WAIT). It pushes the PC of the instruction that was not executed, so RETI resumes exactly there. The assembler accepts `INT a8` (`E7aa`) for completeness, but it is meant for the hardware only: executed from ROM it would return to itself.
4. **Flags are fully defined** (§4): every ALU op writes Z, C and G. Logic ops, NOT and MOV clear C; G is set only by CMP; for CMP, Z = equal, C = less, G = greater.
5. **PC timing.** The PC is written once per cycle on the execute edge (PC+1, a jump target or a return address) instead of "PC ← PC+1 at fetch" plus a second write for jumps. The visible behaviour is identical, and CALL pushes PC+1.
6. **Sub-operation fields.** E-group operation in IR[10:8]. F group decoded by IR[7:4]: 0 IN, 1 OUT, 2 STAT, F = WAIT/HALT selected by IR[0]. These match the given encodings; the spec did not say which bits are decoded. Branch conditions 5–7 are never taken.
7. **Third remainder digit (port 6).** A remainder can be up to 254, so the remainder display has three digits (port 6 = hundreds), not two.
8. **Blank digit.** A port value with bit 7 set (`0x80`) blanks its display. Used for leading zeros and errors.
9. **Calculator conventions.** Compare mode is entered as `A = B =`, because the keypad has no separate compare key. Numbers are entered in 0–255 (a digit that would exceed 255 is ignored). Operator keys are ignored while a result is shown (no chaining). A digit after a result starts a new calculation.
10. **Program ROMs on `main`.** The ROMs live on `main`, outside the CPU subcircuit, so the same CPU is used by the test bench. `main` has both builds preloaded (`ROM_INT`, `ROM_POLL`), and the `POLL` pin selects one, so the two can be compared without reloading.
11. **Halt stops BUSY too.** BUSY counts cycles in which the CPU is neither waiting nor halted.
12. **SP stored complemented** in its flip-flops, so it resets to 0xFF with plain clear-to-0 flip-flops (§6.5).

Added for floating point (after the evaluator asked for it):

13. **FPU instructions in free F-group sub-codes**: `FLD` (`F s 3 x`), `FRD` (`F d 4 x`) and `FOP` (`F 0 5 op`), §4. No old encoding changed. A `FOP` writes the flags from the FPU through `FLAGMUX`; every other flag-writing instruction still writes the ALU's flags. The FPU is an accumulator unit with only two registers, FA and FB, because every result goes back into FA. The CPU bus is 8 bits, so FA and FB are loaded and read one byte at a time.
14. **17 keys, 5-bit key code.** The `.` key has code 16. `KEYPAD`, `KEYLATCH` and the `IN` path carry 5 bits; `IN` zero-extends the code to 8 bits. The integer programs ignore code 16.
15. **Ports 7–9.** 10 output ports, numbered by IR[3:0]. Ports 7 and 8 are the result thousands and ten-thousands digits; port 9 is the decimal point (bit 3 = on, bits 2..0 = the digit it follows). Bit 7 still blanks a digit.
16. **`FP` pin and `ROM_FP`.** `main` has a third program ROM with `calc_fp.asm`. `PROGSEL`, a 4:1 multiplexer selected by {FP, POLL}, picks the ROM: with FP = 1 it picks `ROM_FP` whatever POLL is.
17. **Five result digits with hardware leading-zero blanking** (`LZBLANK`, §6.7) and a decimal point on each digit.
18. **FP calculator conventions.** The decimal point is always shown in FP mode. At most 4 digits after the point. A negative result is shown as its magnitude with the minus lamp, as in integer mode. Compare is `A = B =`. Results are not chained. Overflow, ÷ 0 and 0 ÷ 0 light E.

## 12. Limitations and what is not done

* **Microprogrammed unit is one microinstruction per instruction.** The CPU is single-cycle, so `MCONTROL` has no micro-program counter or multi-step microroutines (§5.4).
* **GUI checked on one computer.** The integer acceptance demos and ten of the 21 FP demos were clicked by hand in Logisim-evolution 5.1.0 on macOS (§9.5). Other Logisim versions and operating systems were not tried. The other cases of §9.3 were checked only in the headless runs of `main`.
* **Integer range.** In integer mode operands are 0–255 and there is no sign entry: a negative result is shown as its magnitude with the minus lamp. A result cannot be used as the next operand (no chaining). The `.` key does nothing in integer mode.
* **Half precision is not very precise.** FP mode keeps 11 significant bits, about 3 significant decimal digits, and the display shows at most 4 digits after the point. Some consequences:
  * a typed number above 2048 may be rounded: `1 2 3 4 5` shows `12344.`, because 12345 is not a half (the nearest half to 1234 × 10 = 12340 is 12336, and 12336 + 5 = 12341 rounds to 12344);
  * a fifth digit after the point is ignored;
  * results of 65520 or more overflow (E lamp); the largest result is 65504;
  * flush to zero: there are no subnormal numbers, so a result below 2^−14 (about 0.000061) becomes 0. A typed number is at least 0.0001, and most results that small would show `0.` anyway, but a result between 0.00005 and 0.000061 shows `0.` where subnormals would give `0.0001` (for example `0 . 0 0 0 1 × 0 . 6 =`);
  * no sign entry, no chaining of results, the same as integer mode;
  * inf and NaN are never shown: an exception lights E and blanks the display.
* **One-key buffer.** The key latch holds one key. A key pressed while the CPU is still busy is not lost: it waits in the latch, and is read as soon as the CPU asks for the next key. But if two keys are pressed before the CPU reads the first of them, only the second is kept. The longest key action takes 266 clock cycles in integer mode (115 in FP mode, counted in `sim.py` over the FP demos), about 0.5 s at a 1 kHz tick rate (one clock cycle = two ticks), so this needs very fast clicking.
* **Speed in the GUI** depends on the computer: Logisim's auto-tick runs as fast as it can up to the chosen frequency.

## 13. Reproducing everything

The requirements are Python 3 (standard library only), Logisim-evolution 5.1.0 (`/Applications/Logisim-evolution.app`; elsewhere, set `LOGISIM_JAR` to `logisim-evolution-5.1.0-all.jar` and `LOGISIM_APP` to the launcher), and a JDK (`javac`) to compile the test harness. The project was built with Python 3.15. The whole suite was also run on a second Mac with Python 3.12 and JDK 21: `calc8.circ` and the ROM images came out byte-identical, and every number in §9.2 was the same.

```bash
python3 tests/run_all.py --regen        # regenerate calc8.circ, assemble the ROMs, run every test (about 10 min)
python3 tools/report_tables.py all      # every computed table in this report
python3 tools/qm.py                     # K-maps and minimised equations
python3 tools/control_ref.py micro      # the microcode of MCONTROL (§5.4)
python3 tools/fp16.py 2.5 0x3555        # half-precision fields and values (§6.7)
python3 tools/sim.py rom/calc_fp.txt --keys "1 / 3 ="   # an FP demo in the model
python3 tools/render_images.py          # the drawings in docs/img
```
