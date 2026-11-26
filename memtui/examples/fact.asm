; fact.asm -- recursive factorial: watch the stack grow and unwind
;
; fact(n) calls itself with n-1 until n <= 1. Each level pushes a return
; address, the caller's rbp and its own n: 24 bytes of stack per level.
; Step with Enter and keep an eye on the stack pane and the tinted stack
; rows at the bottom of memory.
;
; concepts: call/ret, stack frames, push/pop, rbp, recursion, imul
; try: F10 steps over a call, finish runs to the end of the current one;
; try: size 0x100 squeezes the stack until it overflows

.stack 0x100                ; plenty for fact(6); try `size 0x100` to overflow it
_start:
    mov rdi, 6
    call fact               ; rax = 6!
    out rax
    hlt

; rax = fact(rdi)
fact:
    push rbp                ; standard frame setup
    mov rbp, rsp
    push rdi                ; save n
    cmp rdi, 1
    jbe .base
    dec rdi
    call fact               ; rax = fact(n - 1)
    pop rdi                 ; restore n
    imul rax, rdi           ; rax = n * fact(n - 1)
    pop rbp
    ret
.base:
    pop rdi
    mov rax, 1
    pop rbp
    ret
