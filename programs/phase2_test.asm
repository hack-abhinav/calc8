; phase2_test.asm - exercises the Phase 2 instructions; ends with HALT.
; MUL (Booth), CALL/RET (nested), PUSH/POP, EI/DI, key interrupt + RETI, WAIT, BGT.
        .equ KEYV, 0x10
        .org 0
        LDI R1, #12
        LDI R2, #9
        MUL R3, R1, R2        ; 108
        OUT 0, R3
        LDI R1, #16
        LDI R2, #17
        MUL R4, R1, R2        ; 272 -> 16, C=1
        BLT ovf_ok
        HALT
ovf_ok: LDI R5, #33
        PUSH R5
        PUSH R3
        CALL sub1             ; nested CALLs
        POP R6                ; 108
        POP R7                ; 33
        OUT 1, R6
        OUT 2, R7
        EI
        WAIT                  ; sleeps until the first key interrupt
        LD R0, [KEYV]
        OUT 3, R0
        DI
        WAIT                  ; WAIT re-enables interrupts: second key
        LD R0, [KEYV]
        OUT 4, R0
        LDI R1, #0
spin:   LD R2, [KEYV]         ; busy loop with IE=1: third key interrupts it
        CMP R2, R0
        BEQ spin
        OUT 5, R2
        HALT

sub1:   LDI R0, #7
        CALL sub2
        ADD R0, R0, R0
        RET
sub2:   PUSH R0
        LDI R0, #1
        POP R0
        RET

        .org 0xF0
isr:    PUSH R1
        IN R1
        ST R1, [KEYV]
        POP R1
        RETI
