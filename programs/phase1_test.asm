; phase1_test.asm - exercises the Phase 1 instructions; ends with HALT.
; LDI LD ST, ALU (ADD SUB AND OR XOR NOT SHL SHR MOV CMP), JMP, branches,
; OUT, STAT / IN polling. Traces are compared cycle by cycle with tools/sim.py.
        .org 0
        LDI R1, #200
        LDI R2, #100
        ADD R3, R1, R2        ; 44, C=1
        OUT 0, R3
        SUB R4, R2, R1        ; 156, C=1 (borrow)
        SUB R5, R1, R2        ; 100, C=0
        AND R6, R1, R2        ; 0x40
        OR  R7, R1, R2        ; 0xEC
        XOR R0, R1, R1        ; 0, Z=1
        NOT R0, R2            ; 0x9B
        SHL R0, R1            ; 0x90, C=1
        SHR R0, R2            ; 0x32, C=0
        MOV R0, R4
        ST R3, [0x20]
        ST R4, [0x21]
        LD R5, [0x20]
        LD R6, [0x21]
        ADD R7, R5, R6        ; 44+156 = 200
        OUT 1, R7
        CMP R1, R2            ; G
        BGT gt_ok
        HALT
gt_ok:  CMP R2, R1            ; C (less)
        BLT lt_ok
        HALT
lt_ok:  CMP R1, R1            ; Z
        BEQ eq_ok
        HALT
eq_ok:  BNE bad
        BGE ge_ok
bad:    HALT
ge_ok:  LDI R0, #0
        LDI R1, #1
        LDI R2, #5            ; count down loop
loop:   ADD R0, R0, R2
        SUB R2, R2, R1
        BNE loop              ; R0 = 5+4+3+2+1 = 15
        OUT 2, R0
; polling: wait for one key, read it, add it to 100 and show it
poll:   STAT R3
        AND R3, R3, R1
        BEQ poll
        IN R4
        STAT R5               ; key-ready now clear
        LDI R6, #100
        ADD R7, R6, R4
        OUT 3, R7
        SUB R7, R6, R4
        OUT 4, R7
        JMP done
        HALT
done:   HALT
