; ---------------------------------------------------------------------------
; calc_phase1.asm - the Phase 1 calculator: polled key input, + and - only.
;
; It uses only the Phase 1 hardware: CLA ALU, register file, PC/ROM/IR, hardwired control,
; LDI/LD/ST/ALU ops, JMP and branches, keypad, polled input (STAT/IN), OUT to the displays.
; It has no stack (no CALL/RET/PUSH/POP), no MUL, no CMP and no interrupts. Each
; "subroutine" ends with a JMP back to the key loop, and comparisons use SUB into a scratch
; register (C = borrow).
; tests/test_acceptance.py checks that the image contains no other opcodes.
;
; It behaves like the full calculator for + and -: the keys x and / do nothing, and '='
; straight after A does nothing (compare mode is Phase 2).
;
; Registers: R4 = A   R5 = B   R6 = operator (10 '+', 11 '-')   R7 = state
;            state 0: entering A   1: entering B   2: result shown.   R0..R3 scratch.
; Ports: 0..2 result hundreds/tens/ones (0x80 = blank), 5 status (bit0 minus, bit1 E).
; ---------------------------------------------------------------------------
        .equ K_ADD, 10
        .equ K_EQ,  14
        .equ K_CLR, 15
        .equ BLANK, 0x80
        .equ ST_MINUS, 0x01
        .equ ST_ERR,   0x02
        .equ HUND, 0x10          ; RAM: hundreds digit while converting to BCD

        .org 0
; clear (C key, and power-on): reset the state machine and the displays, show 0
clear:  LDI R4, #0
        LDI R5, #0
        LDI R6, #0
        LDI R7, #0
        LDI R1, #BLANK
        OUT 3, R1               ; remainder digits stay blank in Phase 1
        OUT 4, R1
        OUT 6, R1
        LDI R1, #0
        OUT 5, R1               ; lamps off
        JMP show                ; show R1 = 0

; key loop: poll the key-ready bit, read the key, dispatch on its code
getkey: STAT R0                 ; R0 <- key-ready status (bit 0)
        LDI R1, #1
        AND R0, R0, R1
        BEQ getkey
        IN R0                   ; R0 <- key code, clears key-ready
        LDI R1, #10
        SUB R2, R0, R1          ; C = 1 when the key is a digit (< 10)
        BLT digit
        LDI R1, #K_CLR
        SUB R2, R0, R1
        BEQ clear
        LDI R1, #K_EQ
        SUB R2, R0, R1
        BEQ equals
        LDI R1, #12             ; + (10) and - (11) are operators; x and / are ignored
        SUB R2, R0, R1
        BGE getkey
        LDI R1, #2
        SUB R2, R7, R1
        BEQ getkey              ; operators are ignored while a result is shown
        MOV R6, R0              ; remember the operator
        LDI R7, #1              ; next: enter B
        JMP getkey

; digit: decimal entry X = X*10 + d (a digit that would make X > 255 is ignored)
digit:  LDI R1, #2
        SUB R2, R7, R1
        BNE dg0
        LDI R4, #0              ; a digit after a result starts a new calculation
        LDI R5, #0
        LDI R6, #0
        LDI R7, #0
        LDI R1, #0
        OUT 5, R1
dg0:    MOV R1, R4              ; X = A in state 0, B in state 1
        LDI R2, #0
        SUB R2, R7, R2
        BEQ dg1
        MOV R1, R5
dg1:    SHL R2, R1              ; 2X   (C = bit shifted out = overflow)
        BLT getkey
        SHL R3, R2              ; 4X
        BLT getkey
        SHL R3, R3              ; 8X
        BLT getkey
        ADD R1, R2, R3          ; 10X = 2X + 8X
        BLT getkey
        ADD R1, R1, R0          ; 10X + d
        BLT getkey
        LDI R2, #0
        SUB R2, R7, R2
        BNE dg2
        MOV R4, R1
        JMP show
dg2:    MOV R5, R1
        JMP show

; equals: compute A op B (only in state 1)
equals: LDI R1, #1
        SUB R2, R7, R1
        BNE getkey
        LDI R7, #2
        LDI R1, #K_ADD
        SUB R2, R6, R1
        BNE do_sub
do_add: ADD R1, R4, R5
        BLT err                 ; carry out of the CLA = overflow
        LDI R0, #0
        OUT 5, R0
        JMP show
do_sub: SUB R1, R4, R5
        BGE sub_ok              ; no borrow: A >= B
        SUB R1, R5, R4          ; negative: show |A - B| with the minus lamp
        LDI R0, #ST_MINUS
        OUT 5, R0
        JMP show
sub_ok: LDI R0, #0
        OUT 5, R0
        JMP show
err:    LDI R0, #ST_ERR         ; E lamp, result display blank
        OUT 5, R0
        LDI R1, #BLANK
        OUT 0, R1
        OUT 1, R1
        OUT 2, R1
        JMP getkey

; show: R1 (0..255) on the result display, leading zeros blanked, then back to the key loop.
;   binary -> BCD by repeated subtraction: subtract until it borrows, then add back once.
show:   LDI R3, #1
        LDI R0, #100
        LDI R2, #0              ; R2 counts hundreds
sh1:    SUB R1, R1, R0
        BLT sh2
        ADD R2, R2, R3
        JMP sh1
sh2:    ADD R1, R1, R0          ; undo the subtraction that borrowed
        ST R2, [HUND]
        LDI R0, #10
        LDI R2, #0              ; R2 counts tens
sh3:    SUB R1, R1, R0
        BLT sh4
        ADD R2, R2, R3
        JMP sh3
sh4:    ADD R1, R1, R0          ; R1 = ones
        OUT 2, R1
        LD R0, [HUND]
        OR R0, R0, R0           ; Z = 1 when the hundreds digit is 0
        BNE sh5
        LDI R0, #BLANK          ; leading zero
        OR R2, R2, R2
        BNE sh5
        LDI R2, #BLANK          ; tens is a leading zero too
sh5:    OUT 0, R0
        OUT 1, R2
        JMP getkey
