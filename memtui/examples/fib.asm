; fib.asm -- fill a table with the first COUNT Fibonacci numbers
;
; Two registers leapfrog each other (rax = fib(n), rbx = fib(n+1)) while
; rdi walks through a table of qwords in memory.
;
; concepts: loops, registers, add, dec/jnz, storing qwords, pointers
; try: Enter to step, F3 for the source, then F5; set mem dec shows the numbers

COUNT equ 16

_start:
    xor eax, eax            ; rax = fib(n)    (32-bit xor zeroes all of rax)
    mov rbx, 1              ; rbx = fib(n+1)
    lea rdi, [table]        ; rdi = write cursor
    mov rcx, COUNT          ; rcx = numbers left
loop:
    mov [rdi], rax          ; store fib(n)
    mov rdx, rax
    add rdx, rbx            ; rdx = fib(n+2)
    mov rax, rbx
    mov rbx, rdx
    add rdi, 8
    dec rcx
    jnz loop
    hlt

align 16
table: resq COUNT
