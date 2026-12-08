; fpu_test.asm - exercises the FPU instructions; ends with HALT. Run on TESTBENCH and
; compared with the model (tools/sim.py, tools/fp16.py) on every cycle.
; Covers: FLD to all four bytes from several registers, every FOP operation code (7 does
; nothing), every FRD select (7 reads 0) into several registers, the display scale k (FB
; bits 2..0, k > 4 reads 0), the FPU flags and branches on them, unordered compare, the
; switch back to ALU flags, output ports 7..9, and OUT to a port above 9 (no effect).
        .org 0
        LDI R1, #0x00
        LDI R2, #0x3C
        FLD 0, R1
        FLD 1, R2             ; FA = 1.0
        LDI R3, #0x00
        LDI R4, #0x42
        FLD 2, R3
        FLD 3, R4             ; FB = 3.0
        FDIV                  ; FA = 1/3 = 0x3555
        BLT fail
        FRD R5, 0             ; 0x55
        FRD R6, 1             ; 0x35
        LDI R7, #3
        FLD 2, R7             ; k = 3: digits of round(333.25) = 333
        FRD R0, 2
        FRD R1, 3
        FRD R2, 4
        FRD R3, 5
        FRD R4, 6
        .dw 0xF547            ; FRD R5, 7 (not accepted by the assembler): reads 0
        OUT 7, R0
        OUT 8, R1
        LDI R7, #0x0B
        OUT 9, R7             ; decimal point after digit 3
        .dw 0xF71C            ; OUT 12, R7 (no such port; not accepted by the assembler)
        LDI R7, #5
        FLD 2, R7             ; k = 5: reads 0
        FRD R6, 2
        .dw 0xF057            ; FOP 7: no operation, flags 0
        LDI R7, #200
        FLD 2, R7
        ITOF                  ; FB = 200.0
        FMUL                  ; FA = 66.66
        FMOV                  ; FB = FA
        FSUB                  ; FA = 0, Z = 1
        BNE fail
        FCMP                  ; 0 < 66.66
        BGE fail
        LDI R1, #0x00
        LDI R2, #0x7C
        FLD 0, R1
        FLD 1, R2             ; FA = +inf
        FCMP                  ; unordered: no flag
        BEQ fail
        BLT fail
        BGT fail
        FADD                  ; inf in: NaN, C = 1
        BGE fail
        FRD R3, 1             ; 0x7E
        LDI R1, #0xFF
        LDI R2, #0x7B
        FLD 0, R1
        FLD 1, R2             ; FA = 65504
        FMOV
        FADD                  ; overflow: +inf, C = 1
        BGE fail
        CMP R1, R2            ; ALU flags again: 0xFF > 0x7B
        BLT fail
        BGT ok
fail:   LDI R0, #0xEE
        OUT 5, R0
ok:     HALT
