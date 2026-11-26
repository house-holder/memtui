; sort.asm -- bubble sort a byte array in place
;
; Compare neighbors, swap them if they're out of order, repeat until a pass
; makes no swaps. Small enough to follow every compare in the memory view.
;
; concepts: nested loops, cmp, unsigned jumps (jbe), swapping through registers
; try: step with Enter and watch neighboring bytes trade places at `data`

_start:
    mov rcx, LEN - 1        ; passes remaining
outer:
    lea rsi, [data]
    mov rdx, rcx            ; compares this pass
    xor r8d, r8d            ; r8 = "swapped" flag
inner:
    mov al, [rsi]
    mov bl, [rsi + 1]
    cmp al, bl
    jbe noswap              ; unsigned: already in order
    mov [rsi], bl
    mov [rsi + 1], al
    mov r8, 1
noswap:
    inc rsi
    dec rdx
    jnz inner
    test r8, r8             ; no swaps -> sorted early
    jz done
    dec rcx
    jnz outer
done:
    hlt

align 16
data: db 0x9A, 0x05, 0x3B, 0xF0, 0x1A, 0x77, 0x00, 0xC3, 0x42, 0x8F, 0x11, 0xE8, 0x60, 0x2D, 0xB4, 0x08
LEN equ $ - data
