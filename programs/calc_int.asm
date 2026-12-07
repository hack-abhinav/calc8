; calc_int.asm - CALC-8 calculator, interrupt-driven key input.
; The CPU sleeps in WAIT (BUSY counter stopped) until a key interrupt arrives.
        .equ KEYV, 0x00      ; mailbox: last key code
        .equ KEYF, 0x01      ; mailbox flag: 1 = key waiting

        .include "calc_core.asm"

; getkey: returns the next key in R0
getkey: DI                   ; no interrupt between testing the flag and sleeping
        LD R0, [KEYF]
        LDI R1, #0
        CMP R0, R1
        BNE gk1
        WAIT                 ; IE <- 1 and sleep until the key interrupt
        JMP getkey
gk1:    ST R1, [KEYF]        ; consume the key (R1 = 0)
        LD R0, [KEYV]
        RET

        .org 0xF0
; interrupt handler: entered through the INT word (PC pushed, IE = 0)
isr:    PUSH R0
        IN R0                ; key code -> R0, clears key-ready
        ST R0, [KEYV]
        LDI R0, #1
        ST R0, [KEYF]
        POP R0
        RETI
