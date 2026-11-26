; hexdump.asm -- a clone of `hexdump -C`
;
; Reads stdin 16 bytes at a time and prints the offset, the hex bytes and
; the printable characters, like:
;
;   00000000  68 65 6c 6c 6f 2c 20 77  6f 72 6c 64 0a           |hello, world.|
;
; Runs of identical lines collapse into a single "*", like the real thing.
; It's a streaming filter: it never holds more than 16 bytes of input.
;
; concepts: syscalls, hex digits from nibbles (shr/and), buffering, loops
; try: stdin @hello.asm  then  run 0
; input: any bytes, e.g. stdin @hello.asm

SYS_READ  equ 0
SYS_WRITE equ 1
SYS_EXIT  equ 60
STDOUT    equ 1

_start:
    xor r12d, r12d          ; r12 = offset of this line in the input
    xor r15d, r15d          ; r15 = 1 while inside a run of repeated lines

next_chunk:
    xor edi, edi            ; read(stdin, chunk, 16)
    lea rsi, [chunk]
    mov edx, 16
    mov eax, SYS_READ
    syscall
    test rax, rax
    jle done                ; 0 = end of input (negative = error)
    mov r13, rax            ; r13 = bytes in this chunk

    ; ---- a full line identical to the previous one? print "*" once, then skip
    cmp r13, 16
    jne fresh
    test r12, r12
    jz fresh                ; the first line is never a repeat
    mov rax, [chunk]        ; compare 16 bytes as two qwords
    cmp rax, [prev]
    jne fresh
    mov rax, [chunk + 8]
    cmp rax, [prev + 8]
    jne fresh
    test r15, r15
    jnz skip                ; already printed the "*"
    mov r15, 1
    mov edi, STDOUT
    lea rsi, [star]
    mov edx, 2
    mov eax, SYS_WRITE
    syscall
skip:
    add r12, r13
    jmp next_chunk
fresh:
    xor r15d, r15d
    mov rax, [chunk]        ; remember this line for the next comparison
    mov [prev], rax
    mov rax, [chunk + 8]
    mov [prev + 8], rax

    lea rdi, [line]         ; rdi = output cursor
    mov rax, r12            ; offset, 8 hex digits
    mov ecx, 8
    call hex_digits
    mov byte [rdi], ' '
    mov byte [rdi + 1], ' '
    add rdi, 2

    xor r8d, r8d            ; ---- hex column, 16 slots
hex_loop:
    cmp r8, r13
    jae hex_blank           ; past the end of a short last line
    movzx eax, byte [r8 + chunk]
    mov ecx, 2
    call hex_digits
    jmp hex_space
hex_blank:
    mov byte [rdi], ' '
    mov byte [rdi + 1], ' '
    add rdi, 2
hex_space:
    mov byte [rdi], ' '
    inc rdi
    cmp r8, 7
    jne hex_next
    mov byte [rdi], ' '     ; extra gap between the two groups of 8
    inc rdi
hex_next:
    inc r8
    cmp r8, 16
    jb hex_loop

    mov byte [rdi], ' '     ; ---- ASCII column: |....|
    mov byte [rdi + 1], '|'
    add rdi, 2
    xor r8d, r8d
ascii_loop:
    movzx eax, byte [r8 + chunk]
    cmp al, ' '
    jb ascii_dot
    cmp al, '~'
    jbe ascii_put
ascii_dot:
    mov al, '.'             ; non-printable
ascii_put:
    mov [rdi], al
    inc rdi
    inc r8
    cmp r8, r13
    jb ascii_loop
    mov byte [rdi], '|'
    mov byte [rdi + 1], 10
    add rdi, 2

    call write_line
    add r12, r13
    jmp next_chunk

done:
    test r12, r12
    jz quit                 ; empty input: print nothing, like hexdump
    lea rdi, [line]         ; final line: total length in hex
    mov rax, r12
    mov ecx, 8
    call hex_digits
    mov byte [rdi], 10
    inc rdi
    call write_line
quit:
    mov eax, SYS_EXIT
    xor edi, edi
    syscall

; write_line: write(stdout, line, rdi - line). Clobbers rax, rcx, rdx, rsi, rdi, r11.
write_line:
    mov rdx, rdi
    lea rsi, [line]
    sub rdx, rsi
    mov edi, STDOUT
    mov eax, SYS_WRITE
    syscall
    ret

; hex_digits: write the low ecx hex digits of rax at rdi, most significant
; first; advances rdi. Clobbers rax, rcx, rdx, r9.
hex_digits:
    add rdi, rcx
    mov r9, rdi
hd_next:
    dec r9
    mov rdx, rax
    and edx, 15
    mov dl, [rdx + hexchars]
    mov [r9], dl
    shr rax, 4
    dec ecx
    jnz hd_next
    ret

hexchars: db "0123456789abcdef"
star:     db "*", 10
chunk:    resb 16
prev:     resb 16
line:     resb 80
