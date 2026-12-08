; ---------------------------------------------------------------------------
; calc_fp.asm - CALC-8 floating-point calculator (main circuit: FP pin = 1).
; Numbers are IEEE-754 half precision (1 sign, 5 exponent, 10 fraction bits) and all
; arithmetic is done by the FPU:  FLD x,Rs  loads a byte into FA / FB,  FRD Rd,x  reads a
; byte of FA or a decimal digit of round(|FA|),  FADD FSUB FMUL FDIV FCMP ITOF FMOV.
;
; Keys: 0..9, '.', + - x /, '=', C.  A = B =  compares A and B (one lamp lights).
; Entry: the digits typed are kept as a whole number M (a half, M = M*10 + d) and f counts
;   the digits after the point (at most 4); the value is M / 10^f. The display shows M with
;   the decimal point f digits from the right (half precision keeps 11 significant bits,
;   so above 2048 a typed number may be rounded, e.g. 12345 shows 12344).
;   FRD reads the digits of round(|FA| * 10^k), k = FB bits 2..0 (the FPU's FTOI block
;   computes it exactly); the display puts the decimal point k digits from the right.
; Result: the largest k <= 4 that keeps |x| * 10^k below 2048 is chosen from the exponent
;   (about 3-4 significant digits, what half precision holds), then trailing zeros after
;   the point are dropped (k is lowered while the last digit is 0).
;
; Registers: R4 = 0 and R5 = 1 (constants)   R6 = operator   R7 = state
;   state 0: entering A    state 1: entering B    state 2: result shown
;   operator: 10 '+'  11 '-'  12 'x'  13 '/'  14 compare
; Scratch registers: R0..R3
; Ports: 8 7 0 1 2 result digits (ten-thousands .. ones), 9 decimal point (bit 3 on,
;   bits 2..0 = digit it follows), 5 status lamps, 3 4 6 remainder (always blank here).
;   The display blanks leading zeros by itself (left of the decimal point).
; ---------------------------------------------------------------------------
        .equ K_ADD, 10
        .equ K_SUB, 11
        .equ K_MUL, 12
        .equ K_DIV, 13
        .equ K_EQ,  14
        .equ K_CLR, 15
        .equ K_DOT, 16
        .equ OP_CMP, 14
        .equ BLANK, 0x80
        .equ DPON, 0x08
        .equ ST_MINUS, 0x01
        .equ ST_ERR,   0x02
        .equ ST_LT,    0x04
        .equ ST_EQ,    0x08
        .equ ST_GT,    0x10
        ; RAM
        .equ ML, 0x10        ; entry M (half), low byte
        .equ MH, 0x11        ;                 high byte
        .equ AL, 0x12        ; first operand A (half)
        .equ AH, 0x13
        .equ FD, 0x14        ; f = digits typed after the point
        .equ PT, 0x15        ; 1 after '.'

        .org 0
start:  LDI R4, #0
        LDI R5, #1
        CALL clear
main:   CALL getkey          ; R0 <- key code
        CALL handle
        JMP main

; getkey: polls the key-ready status bit, returns the key code in R0
getkey: STAT R0
        AND R0, R0, R5
        BEQ getkey
        IN R0                ; key code -> R0, clears key-ready
        RET

; handle: the input state machine, one key (in R0) per call
handle: LDI R1, #10
        CMP R0, R1
        BLT digit            ; 0..9
        LDI R1, #K_DOT
        CMP R0, R1
        BEQ dot
        LDI R1, #K_CLR
        CMP R0, R1
        BEQ clear
        LDI R1, #K_EQ
        CMP R0, R1
        BEQ equals
        LDI R1, #2           ; operator key + - x /
        CMP R7, R1
        BEQ hret             ; ignored while a result is shown
        MOV R6, R0           ; remember the operator
        CMP R7, R4
        BEQ takea            ; state 0: A <- entry, next: enter B
hret:   RET                  ; state 1: only the operator changes

; equals: the '=' key
equals: CMP R7, R4
        BNE eq1
        LDI R6, #OP_CMP      ; '=' straight after A selects compare mode
takea:  CALL value           ; FA <- entry value
        FRD R0, 0
        ST R0, [AL]
        FRD R0, 1
        ST R0, [AH]          ; A <- FA
        MOV R7, R5           ; state 1
        JMP newent           ; B starts empty (the display keeps A)
eq1:    CMP R7, R5
        BNE hret             ; state 2: nothing to do
        LDI R7, #2
        CALL value           ; FA <- B
        FMOV                 ; FB <- B
        LD R0, [AL]
        FLD 0, R0
        LD R0, [AH]
        FLD 1, R0            ; FA <- A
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
do_cmp: FCMP                 ; compare mode: one lamp, result display blank
        LDI R0, #ST_LT
        BLT cmpo
        LDI R0, #ST_EQ
        BEQ cmpo
        LDI R0, #ST_GT
cmpo:   OUT 5, R0
        JMP blankr
do_add: FADD
        JMP fres
do_sub: FSUB
        JMP fres
do_mul: FMUL
        JMP fres
do_div: FDIV
fres:   BLT err              ; C = exception: overflow, divide by zero
        FRD R1, 1            ; FA.hi = s eeeee ff
        MOV R0, R4
        SHL R1, R1           ; C = sign, R1 = eeeee ff 0
        BGE fr1
        LDI R0, #ST_MINUS
fr1:    OUT 5, R0
        LDI R3, #4           ; k = 4: |x| < 0.125  (e < 12)
        LDI R2, #96
        CMP R1, R2
        BLT scale
        LDI R3, #3           ; k = 3: |x| < 2      (e < 16)
        LDI R2, #128
        CMP R1, R2
        BLT scale
        LDI R3, #2           ; k = 2: |x| < 16     (e < 19)
        LDI R2, #152
        CMP R1, R2
        BLT scale
        LDI R3, #1           ; k = 1: |x| < 128    (e < 22)
        LDI R2, #176
        CMP R1, R2
        BLT scale
        MOV R3, R4           ; k = 0
scale:  FLD 2, R3            ; FB.lo <- k: FRD reads the digits of round(|x| * 10^k)
        CMP R3, R4           ; drop trailing zeros after the point
        BEQ show
        FRD R0, 2            ; last digit
        CMP R0, R4
        BNE show
        SUB R3, R3, R5       ; k <- k - 1
        JMP scale

; show: show the digits FRD reads (5 digits) with the decimal point after digit R3
show:   LDI R0, #DPON
        OR R0, R0, R3
        OUT 9, R0
        FRD R0, 6
        OUT 8, R0
        FRD R0, 5
        OUT 7, R0
        FRD R0, 4
        OUT 0, R0
        FRD R0, 3
        OUT 1, R0
        FRD R0, 2
        OUT 2, R0
        RET

err:    LDI R0, #ST_ERR
        OUT 5, R0
blankr: LDI R1, #BLANK       ; result display blank, no decimal point
        OUT 8, R1
        OUT 7, R1
        OUT 0, R1
        OUT 1, R1
        OUT 2, R1
        OUT 9, R4
        RET

; digit: M = M*10 + d (a digit that would overflow, or a 5th digit after the point, is
; ignored), then show the entry
digit:  LDI R1, #2
        CMP R7, R1
        BNE dg0
        PUSH R0              ; a digit after a result starts a new calculation
        CALL clear
        POP R0
dg0:    CALL loadm           ; FA <- M, R3 <- f
        LD R1, [PT]
        CMP R1, R4
        BEQ dg1              ; no point yet
        LDI R2, #4
        CMP R3, R2
        BEQ hret             ; 4 digits after the point already
dg1:    LDI R2, #10
        FLD 2, R2
        ITOF                 ; FB <- 10
        FMUL                 ; FA <- M * 10
        BLT hret             ; too big: ignored
        FLD 2, R0
        ITOF                 ; FB <- d
        FADD                 ; FA <- M * 10 + d
        BLT hret
        FRD R2, 0
        ST R2, [ML]
        FRD R2, 1
        ST R2, [MH]          ; M <- FA
        ADD R3, R3, R1       ; f <- f + 1 after the point
        ST R3, [FD]
        JMP showm

; dot: the '.' key
dot:    LDI R1, #2
        CMP R7, R1
        BNE dt1
        CALL clear           ; '.' after a result starts a new calculation
dt1:    ST R5, [PT]
        JMP showm            ; show the entry (0. when nothing was typed yet)

; clear: the C key - reset the state machine and all displays, show 0.
clear:  MOV R6, R4
        MOV R7, R4
        LDI R1, #BLANK
        OUT 3, R1
        OUT 4, R1
        OUT 6, R1
        OUT 5, R4
        CALL newent
showm:  CALL loadm           ; show the entry M with the point after digit f
        FLD 2, R4            ; k = 0: the digits of M itself
        JMP show
; newent: empty entry (M = 0, no point)
newent: ST R4, [ML]
        ST R4, [MH]
        ST R4, [FD]
        ST R4, [PT]
        RET

; value: FA <- M / 10^f   (uses R0..R3)
value:  CALL loadm
        CALL pow10
        FDIV
        RET

; loadm: FA <- M, R3 <- f   (uses R2)
loadm:  LD R2, [ML]
        FLD 0, R2
        LD R2, [MH]
        FLD 1, R2
        LD R3, [FD]
        RET

; pow10: FB <- 10^R3 for R3 = 0..4 (exact halves)   (uses R0..R2)
pow10:  LDI R0, #0x00        ; 1     = 0x3C00
        LDI R1, #0x3C
        CMP R3, R4
        BEQ p10
        LDI R1, #0x49        ; 10    = 0x4900
        CMP R3, R5
        BEQ p10
        LDI R0, #0x40        ; 100   = 0x5640
        LDI R1, #0x56
        LDI R2, #2
        CMP R3, R2
        BEQ p10
        LDI R0, #0xD0        ; 1000  = 0x63D0
        LDI R1, #0x63
        LDI R2, #3
        CMP R3, R2
        BEQ p10
        LDI R0, #0xE2        ; 10000 = 0x70E2
        LDI R1, #0x70
p10:    FLD 2, R0
        FLD 3, R1
        RET
