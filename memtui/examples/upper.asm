; upper.asm -- uppercase stdin by clearing one bit per letter
;
; In ASCII, 'a' (0x61) and 'A' (0x41) differ only in bit 5 (0x20), and so do
; all the other letters. Clearing that bit with `and al, ~0x20` turns any
; lowercase letter into a capital. Everything that isn't a-z passes through.
; The range check is a classic trick: after subtracting 'a', one unsigned
; compare catches both "below a" (it wraps around to a big number) and
; "above z".
;
; concepts: ASCII, the case bit, masks, unsigned range checks, read/write loops
; try: stdin "Hello, World!"  then  run 0;  step and watch al in the explain panel
; input: any text, e.g. stdin "Hello, World!"

SYS_READ  equ 0
SYS_WRITE equ 1
SYS_EXIT  equ 60
BUFSZ     equ 64

_start:
.read:
    mov eax, SYS_READ           ; rax = read(0, buf, BUFSZ)
    xor edi, edi
    lea rsi, [buf]
    mov edx, BUFSZ
    syscall
    test rax, rax
    jle .done                   ; 0 = end of input (negative = an error)
    mov rbx, rax                ; rbx = bytes in the buffer
    lea rsi, [buf]
    mov rcx, rbx
.char:
    mov al, [rsi]
    mov dl, al
    sub dl, 'a'                 ; 0..25 for a..z; anything else lands outside
    cmp dl, 25
    ja .keep                    ; unsigned: also catches "below a" (it wrapped)
    and al, ~0x20               ; clear bit 5: lowercase -> uppercase
    mov [rsi], al
.keep:
    inc rsi
    dec rcx
    jnz .char
    mov eax, SYS_WRITE          ; write(1, buf, rbx)
    mov edi, 1
    lea rsi, [buf]
    mov rdx, rbx
    syscall
    jmp .read
.done:
    mov eax, SYS_EXIT
    xor edi, edi
    syscall

buf: resb BUFSZ
