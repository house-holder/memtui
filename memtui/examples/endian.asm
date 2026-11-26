; endian.asm -- byte order: how a qword sits in memory, and how to swap it
;
; x86 is little-endian: the least significant byte goes at the lowest
; address. This stores 0x1122334455667788, reads parts of it back in
; different sizes, then reverses the byte order (what network code calls
; converting to big-endian): once byte by byte with shifts and masks, and
; once for 32 bits with three rotates. Results appear in the output pane.
;
; concepts: little-endian, operand sizes, shl/shr/or, rol, movzx
; try: step with Enter and watch the bytes at `slot`; then mem 8 to see the qwords

_start:
    mov rax, 0x1122334455667788
    mov [slot], rax             ; memory: 88 77 66 55 44 33 22 11
    movzx ecx, byte [slot]      ; the lowest address holds the lowest byte
    out rcx                     ;   0x88
    movzx ecx, word [slot]      ; two bytes, read low first
    out rcx                     ;   0x7788
    mov ecx, [slot + 4]         ; the upper half lives at the higher address
    out rcx                     ;   0x11223344

    ; reverse all 8 bytes: move them one at a time from rdx to rbx
    xor ebx, ebx
    mov rdx, rax
    mov r8d, 8
.byte:
    shl rbx, 8                  ; make room at the bottom of the result
    movzx ecx, dl               ; take the lowest byte of what's left
    or rbx, rcx
    shr rdx, 8
    dec r8d
    jnz .byte
    mov [swapped], rbx          ; memory: 11 22 33 44 55 66 77 88
    out rbx                     ;   0x8877665544332211

    ; a 32-bit swap with rotates: 11223344 -> 11224433 -> 44331122 -> 44332211
    mov eax, 0x11223344
    rol ax, 8                   ; swap the two low bytes
    rol eax, 16                 ; swap the halves
    rol ax, 8                   ; swap the (new) two low bytes
    out rax                     ;   0x44332211
    hlt

align 8
slot:    dq 0
swapped: dq 0
