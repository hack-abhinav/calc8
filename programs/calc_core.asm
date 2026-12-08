; ---------------------------------------------------------------------------
; calc_core.asm - CALC-8 calculator logic, shared by the interrupt and polling builds.
; The including file must define the subroutine  getkey  (returns a key code in R0).
;
; Persistent registers:  R4 = A   R5 = B   R6 = operator   R7 = state
;   state 0: entering A    state 1: entering B    state 2: result shown
;   operator: 10 '+'  11 '-'  12 'x'  13 '/'  14 compare (entered as  A = B =)
; Scratch registers: R0..R3
; Ports: 0..2 result hundreds/tens/ones, 3..4 remainder tens/ones, 6 remainder hundreds,
;        5 status (bit0 minus, bit1 E, bit2 <, bit3 =, bit4 >).  Digit value 0x80 = blank.
; ---------------------------------------------------------------------------
        .equ K_ADD, 10
        .equ K_SUB, 11
        .equ K_MUL, 12
        .equ K_DIV, 13
        .equ K_EQ,  14
        .equ K_CLR, 15
        .equ OP_CMP, 14
        .equ BLANK, 0x80
        .equ ST_MINUS, 0x01
        .equ ST_ERR,   0x02
        .equ ST_LT,    0x04
        .equ ST_EQ,    0x08
        .equ ST_GT,    0x10

        .org 0
start:  CALL clear
main:   CALL getkey          ; R0 <- key code
        CALL handle
        JMP main

; handle: the input state machine, one key (in R0) per call
handle: LDI R1, #10
        CMP R0, R1
        BLT digit            ; 0..9
        LDI R1, #K_CLR
        CMP R0, R1
        BEQ clear            ; C: clear everything
        LDI R1, #K_EQ
        CMP R0, R1
        BEQ equals
        BGT hret             ; '.' (key code 16) is not used in integer mode
        LDI R1, #2           ; operator key + - x /
        CMP R7, R1
        BEQ hret             ; ignored while a result is shown
        MOV R6, R0           ; remember the operator
        LDI R7, #1           ; next: enter B
hret:   RET

; digit: decimal entry  X = X*10 + d   (a digit that would make X > 255 is ignored)
digit:  LDI R1, #2
        CMP R7, R1
        BNE dg0
        PUSH R0              ; a digit after a result starts a new calculation
        CALL clear
        POP R0
dg0:    LDI R1, #0
        CMP R7, R1
        BEQ dga
        MOV R1, R5           ; state 1: B = B*10 + d
        CALL x10add
        BLT hret
        MOV R5, R1
        JMP showres
dga:    MOV R1, R4           ; state 0: A = A*10 + d
        CALL x10add
        BLT hret
        MOV R4, R1
        JMP showres

; x10add: R1 <- R1*10 + R0, C = 1 on overflow (uses the Booth multiplier)
x10add: LDI R2, #10
        MUL R1, R1, R2
        BLT x10r
        ADD R1, R1, R0
x10r:   RET

; equals: the '=' key
equals: LDI R1, #0
        CMP R7, R1
        BNE eq1
        LDI R6, #OP_CMP      ; '=' straight after A selects compare mode
        LDI R7, #1
        RET
eq1:    LDI R1, #1
        CMP R7, R1
        BNE hret             ; state 2: nothing to do
        LDI R7, #2
        LDI R1, #K_ADD
        CMP R6, R1
        BEQ do_add
        LDI R1, #K_SUB
        CMP R6, R1
        BEQ do_sub
        LDI R1, #K_MUL
        CMP R6, R1
        BEQ do_mul
        LDI R1, #K_DIV
        CMP R6, R1
        BEQ do_div
do_cmp: CMP R4, R5           ; compare mode: one lamp, result display blank
        LDI R0, #ST_LT
        BLT cmpo
        LDI R0, #ST_EQ
        BEQ cmpo
        LDI R0, #ST_GT
cmpo:   OUT 5, R0
        JMP blankr

do_add: ADD R1, R4, R5
        BLT err              ; carry out = overflow
        JMP res0
do_sub: SUB R1, R4, R5
        BGE res0             ; no borrow: positive result
        SUB R1, R5, R4       ; negative: show |A-B| with the minus lamp
        LDI R0, #ST_MINUS
        JMP result
do_mul: MUL R1, R4, R5
        BLT err              ; product > 255
        JMP res0
do_div: LDI R1, #0
        CMP R5, R1
        BEQ err              ; divide by zero
        CALL div             ; R4 <- quotient, R1 <- remainder
        CALL dig3
        OUT 6, R1
        OUT 3, R2
        OUT 4, R3
        MOV R1, R4
res0:   LDI R0, #0
result: OUT 5, R0            ; status lamps
        JMP showres

err:    LDI R0, #ST_ERR
        OUT 5, R0
blankr: LDI R1, #BLANK
        OUT 0, R1
        OUT 1, R1
        OUT 2, R1
        RET

; clear: the C key - reset the state machine and all displays
clear:  LDI R4, #0
        LDI R5, #0
        LDI R6, #0
        LDI R7, #0
        LDI R1, #BLANK
        OUT 3, R1
        OUT 4, R1
        OUT 6, R1
        LDI R1, #0
        OUT 5, R1            ; falls through: show 0
; showres: show R1 (0..255) on the result display
showres: CALL dig3
        OUT 0, R1
        OUT 1, R2
        OUT 2, R3
        RET

; div: restoring division   R4 <- R4 / R5,  R1 <- R4 mod R5   (R5 != 0)
;   R1:R4 is shifted left as one 16-bit register (remainder:quotient). Bit 8 of the
;   shifted remainder is kept in R2 so the 9-bit trial subtraction works with 8-bit SUB.
div:    LDI R1, #0           ; partial remainder
        LDI R3, #8           ; 8 quotient bits
dloop:  LDI R2, #0
        SHL R1, R1           ; remainder << 1, C = bit 8
        BGE dl1
        LDI R2, #1
dl1:    SHL R4, R4           ; quotient << 1, C = next dividend bit
        BGE dl2
        LDI R0, #1
        OR R1, R1, R0        ; dividend bit into the remainder
dl2:    SUB R1, R1, R5       ; trial subtraction
        BGE dok              ; no borrow: quotient bit = 1
        LDI R0, #0
        CMP R2, R0
        BNE dok              ; remainder had bit 8 set, so it was > divisor
        ADD R1, R1, R5       ; restore
        JMP dnext
dok:    LDI R0, #1
        OR R4, R4, R0        ; quotient bit = 1
dnext:  LDI R0, #1
        SUB R3, R3, R0
        BNE dloop
        RET

; dig3: binary -> BCD by repeated subtraction of 100 and 10
;   in: R1    out: R1 = hundreds, R2 = tens, R3 = ones (leading zeros replaced by BLANK)
dig3:   LDI R0, #100
        CALL dv
        PUSH R2              ; hundreds
        LDI R0, #10
        CALL dv              ; R2 = tens, R1 = ones
        MOV R3, R1
        POP R1
        LDI R0, #0
        CMP R1, R0
        BNE d3x
        LDI R1, #BLANK
        CMP R2, R0
        BNE d3x
        LDI R2, #BLANK
d3x:    RET

; dv: R2 <- R1 / R0, R1 <- R1 mod R0 by repeated subtraction (uses R3)
dv:     LDI R2, #0
        LDI R3, #1
dvl:    CMP R1, R0
        BLT dvr
        SUB R1, R1, R0
        ADD R2, R2, R3
        JMP dvl
dvr:    RET
