; binary.asm -- numbers in binary, counting 1-bits, spotting powers of two
;
; Prints each number in `values` in decimal and binary, then how many bits
; are set. Two classic tricks do the work: x & (x - 1) clears the lowest set
; bit, so counting how many times you can do that counts the ones; and x is
; a power of two exactly when x & (x - 1) is already 0.
;
; concepts: shifts, and/test, div for decimal digits, bit tricks, functions
; try: step into print_bin and watch the explain panel shift rax right; run 0 for all

SYS_WRITE equ 1
SYS_EXIT  equ 60
STDOUT    equ 1

_start:
    lea r12, [values]           ; r12 walks the table
    mov r13, COUNT              ; r13 = numbers left
.next:
    mov rbx, [r12]              ; rbx = this number
    mov rax, rbx
    call print_dec              ; 42
    lea rsi, [eq]
    mov edx, eq_len
    call write                  ;    = 0b
    mov rax, rbx
    call print_bin              ;        101010
    lea rsi, [pop_text]
    mov edx, pop_len
    call write                  ;              popcount
    mov rax, rbx
    call popcount
    call print_dec              ;                       3
    lea rcx, [rbx - 1]          ; power of two? x & (x - 1) == 0 (and x != 0)
    test rbx, rcx
    jnz .newline
    test rbx, rbx
    jz .newline
    lea rsi, [pow2]
    mov edx, pow2_len
    call write
.newline:
    lea rsi, [nl]
    mov edx, 1
    call write
    add r12, 8
    dec r13
    jnz .next
    mov eax, SYS_EXIT
    xor edi, edi
    syscall

; rax = how many bits of rax are 1 (Kernighan: each x & (x-1) clears one)
popcount:
    xor ecx, ecx
.loop:
    test rax, rax
    jz .done
    lea rdx, [rax - 1]
    and rax, rdx
    inc rcx
    jmp .loop
.done:
    mov rax, rcx
    ret

; print rax in binary, no leading zeros: peel off the low bit, shift, repeat
print_bin:
    lea rdi, [buf + 64]         ; digits are produced backwards: fill from the end
    mov r8, rdi
.digit:
    dec rdi
    mov edx, eax
    and edx, 1                  ; the lowest bit
    add edx, '0'                ; 0 / 1 -> '0' / '1'
    mov [rdi], dl
    shr rax, 1
    jnz .digit
    jmp print_buf

; print rax (unsigned) in decimal: divide by 10, the remainder is the next digit
print_dec:
    lea rdi, [buf + 64]
    mov r8, rdi
    mov r9, 10
.digit:
    dec rdi
    xor edx, edx                ; div divides rdx:rax, so clear rdx first
    div r9                      ; rax = rax / 10, rdx = rax % 10
    add dl, '0'
    mov [rdi], dl
    test rax, rax
    jnz .digit
print_buf:                      ; write the digits from rdi up to r8
    mov rsi, rdi
    mov rdx, r8
    sub rdx, rdi
    ; fall through
write:                          ; write(STDOUT, rsi, rdx)
    mov eax, SYS_WRITE
    mov edi, STDOUT
    syscall
    ret

values:   dq 42, 64, 255, 1000, 0x8000, 7, 1 << 20, 0xDEADBEEF
COUNT     equ ($ - values) / 8
eq:       db " = 0b"
eq_len    equ $ - eq
pop_text: db "   popcount "
pop_len   equ $ - pop_text
pow2:     db "   (a power of two)"
pow2_len  equ $ - pow2
nl:       db 10
buf:      resb 64
