; calc_poll.asm - CALC-8 calculator, polled (programmed I/O) key input.
; The CPU spins on the key-ready status bit, so the BUSY counter never stops.
        .include "calc_core.asm"

; getkey: returns the next key in R0
getkey: STAT R0              ; R0 <- key-ready status (bit 0)
        LDI R1, #1
        AND R0, R0, R1
        BEQ getkey
        IN R0                ; key code -> R0, clears key-ready
        RET
