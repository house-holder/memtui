; sieve.asm -- the Sieve of Eratosthenes over all free memory
;
; One flag byte per number, from `flags` up to rsp - RESERVE. Watch the
; table fill with 01s, then get knocked out one prime's multiples at a time.
;
; concepts: byte arrays, nested loops, imul, memory as a big table
; try: run 1 to watch it work, or run 0 for the primes; size 0x2000 finds more

SYS_WRITE equ 1
SYS_EXIT  equ 60
STDOUT    equ 1
RESERVE   equ 256

.stack  RESERVE
.memory 0x1000              ; one flag per number: more memory, more primes

_start:
    lea r12, [flags]        ; r12 = flags[0]
    mov r13, rsp
    sub r13, RESERVE
    sub r13, r12            ; r13 = N: we sieve the numbers 0..N-1

    ; ---- flags[2..N-1] = 1
    mov rdi, r12
    add rdi, 2
    mov rbx, r12
    add rbx, r13            ; rbx = end of table
fill:
    mov byte [rdi], 1
    inc rdi
    cmp rdi, rbx
    jb fill

    ; ---- for i = 2 while i*i < N: if flags[i], clear i*i, i*i+i, ...
    mov r8, 2
outer:
    mov rax, r8
    imul rax, r8            ; rax = i*i
    cmp rax, r13
    jae count
    mov rdi, r12
    add rdi, r8
    cmp byte [rdi], 0
    je next_i               ; i already known composite
    mov rdi, r12
    add rdi, rax            ; rdi = &flags[i*i]
clear:
    mov byte [rdi], 0
    add rdi, r8
    cmp rdi, rbx
    jb clear
next_i:
    inc r8
    jmp outer

    ; ---- count primes and remember the largest
count:
    xor r14d, r14d          ; r14 = count
    xor r15d, r15d          ; r15 = largest
    xor r8d, r8d
count_loop:
    mov rdi, r12
    add rdi, r8
    cmp byte [rdi], 0
    je count_next
    inc r14
    mov r15, r8
count_next:
    inc r8
    cmp r8, r13
    jb count_loop

    ; ---- "primes below N: C (largest P)"
    lea rsi, [msg_a]
    mov edx, msg_a_len
    call print
    mov rax, r13
    call print_num
    lea rsi, [msg_b]
    mov edx, msg_b_len
    call print
    mov rax, r14
    call print_num
    lea rsi, [msg_c]
    mov edx, msg_c_len
    call print
    mov rax, r15
    call print_num
    lea rsi, [msg_d]
    mov edx, msg_d_len
    call print

    mov eax, SYS_EXIT
    xor edi, edi
    syscall

; print: write(stdout, rsi, rdx)
print:
    mov edi, STDOUT
    mov eax, SYS_WRITE
    syscall
    ret

; print_num: rax as decimal to stdout
print_num:
    lea rsi, [digits_end]
    mov ecx, 10
pn_next:
    xor edx, edx
    div rcx
    add dl, '0'
    dec rsi
    mov [rsi], dl
    test rax, rax
    jnz pn_next
    mov edx, digits_end
    sub rdx, rsi
    jmp print

msg_a: db "primes below "
msg_a_len equ $ - msg_a
msg_b: db ": "
msg_b_len equ $ - msg_b
msg_c: db " (largest "
msg_c_len equ $ - msg_c
msg_d: db ")", 10
msg_d_len equ $ - msg_d
digits: resb 20
digits_end:

align 16
flags:                      ; the rest of memory, up to rsp - RESERVE
