; greet.asm -- read your name from stdin, write a greeting back
;
; A program can't touch the keyboard or the screen by itself: it asks the
; operating system with `syscall`. rax picks the service (0 = read,
; 1 = write, 60 = exit) and rdi, rsi, rdx hold the arguments, exactly like
; Linux on a real x86-64 machine. The result comes back in rax.
;
; concepts: syscall, read, write, exit codes, buffers, stdin/stdout/stderr
; try: stdin "Ada"  then step with Enter and read the explain panel at each syscall
; input: a name, e.g.  stdin "Ada"

SYS_READ  equ 0
SYS_WRITE equ 1
SYS_EXIT  equ 60
STDIN     equ 0
STDOUT    equ 1
STDERR    equ 2

_start:
    ; rax = read(STDIN, name, 32): how many bytes arrived
    mov eax, SYS_READ
    mov edi, STDIN
    lea rsi, [name]
    mov edx, 32
    syscall
    mov rbx, rax                ; rbx = length (0 = no input at all)
    test rbx, rbx
    jz .nobody
    movzx ecx, byte [rbx + name - 1]
    cmp cl, 10                  ; ends in a newline? drop it
    jne .greet
    dec rbx
.greet:
    mov eax, SYS_WRITE          ; write(STDOUT, hello, hello_len)
    mov edi, STDOUT
    lea rsi, [hello]
    mov edx, hello_len
    syscall
    mov eax, SYS_WRITE          ; write(STDOUT, name, rbx)
    mov edi, STDOUT
    lea rsi, [name]
    mov rdx, rbx
    syscall
    mov eax, SYS_WRITE          ; write(STDOUT, bang, 2)
    mov edi, STDOUT
    lea rsi, [bang]
    mov edx, 2
    syscall
    mov eax, SYS_EXIT           ; exit(0): success
    xor edi, edi
    syscall

.nobody:
    mov eax, SYS_WRITE          ; write(STDERR, who, who_len)
    mov edi, STDERR
    lea rsi, [who]
    mov edx, who_len
    syscall
    mov eax, SYS_EXIT           ; exit(1): something went wrong
    mov edi, 1
    syscall

hello:  db "hello, "
hello_len equ $ - hello
bang:   db "!", 10
who:    db "who are you? (give me input: stdin ", 34, "Ada", 34, ")", 10
who_len equ $ - who
name:   resb 32
