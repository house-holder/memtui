; hello.asm -- print a zero-terminated string, one byte at a time
;
; The classic first program: walk a pointer along a string until the zero
; byte at its end, printing each character with putc.
;
; concepts: strings, pointers, movzx, test, jz, putc
; try: step with Enter and watch rsi walk along the ascii column

_start:
    lea rsi, [msg]          ; rsi = address of the string
next:
    movzx eax, byte [rsi]   ; load one byte, zero-extended
    test al, al             ; zero terminator?
    jz done
    putc al
    inc rsi
    jmp next
done:
    putc 10                 ; newline flushes the output line
    hlt

align 16
msg: db "hello, memory!", 0
