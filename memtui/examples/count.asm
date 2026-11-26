; count.asm -- count how often each byte occurs in stdin
;
; Reads all of stdin into RAM, tallies every byte value in a 256-entry
; table of qwords, then prints the counts (diagnostics go to stderr).
; The input buffer is everything between the end of the program and the
; stack, minus RESERVE bytes of headroom, so a bigger --size reads more.
;
; concepts: syscalls, buffers, tables indexed by byte value, number printing
; try: stdin "hello, world"  then  run 0  (or stdin @some/file.txt)
; input: any text, e.g. stdin "hello, world"

SYS_READ  equ 0
SYS_WRITE equ 1
SYS_EXIT  equ 60
STDOUT    equ 1
STDERR    equ 2
RESERVE   equ 256           ; safety gap kept free below the stack

.stack  RESERVE             ; ...which is exactly the stack we ask for
.memory 0x1000              ; 4 KiB total: the buffer gets whatever's left

_start:
    ; ---- capacity = (rsp - RESERVE) - buf
    lea r12, [buf]          ; r12 = buffer start
    mov r13, rsp
    sub r13, RESERVE
    sub r13, r12            ; r13 = capacity in bytes
    xor r14d, r14d          ; r14 = bytes read so far

read_loop:
    mov rdx, r13
    sub rdx, r14            ; rdx = room left
    jz full
    mov rsi, r12
    add rsi, r14            ; rsi = where the next chunk goes
    xor edi, edi            ; fd 0 = stdin
    mov eax, SYS_READ
    syscall                 ; rax = bytes read, 0 at EOF
    test rax, rax
    jz eof                  ; (negative would be an error; stdin can't fail here)
    add r14, rax
    jmp read_loop

full:
    mov edi, STDERR
    lea rsi, [msg_full]
    mov edx, msg_full_len
    call print

eof:
    ; ---- counts[byte] += 1 for every byte in the buffer (dword counters)
    mov rsi, r12
    mov rbx, r12
    add rbx, r14            ; rbx = end of data
count_loop:
    cmp rsi, rbx
    jae report
    movzx eax, byte [rsi]
    shl rax, 2              ; * 4 bytes per counter (no scaled addressing here)
    inc dword [rax + counts]
    inc rsi
    jmp count_loop

report:
    ; ---- one stdout line per byte value that occurred:  'e' 42  /  0x0A 3
    xor r15d, r15d          ; r15 = byte value 0..255
report_loop:
    mov rax, r15
    shl rax, 2
    mov ebx, [rax + counts] ; rbx = count (32-bit load zeroes the top half)
    test ebx, ebx
    jz next_value
    cmp r15, ' '
    jb as_hex
    cmp r15, '~'
    ja as_hex
    mov [quoted + 1], r15b  ; patch the character into "'?' "
    mov edi, STDOUT
    lea rsi, [quoted]
    mov edx, 4
    call print
    jmp as_number
as_hex:
    mov rax, r15
    shr rax, 4
    mov al, [rax + hexdigits]
    mov [hexlabel + 2], al
    mov rax, r15
    and eax, 15
    mov al, [rax + hexdigits]
    mov [hexlabel + 3], al
    mov edi, STDOUT
    lea rsi, [hexlabel]
    mov edx, 5
    call print
as_number:
    mov rax, rbx
    call utoa               ; rsi/rdx = decimal digits
    mov edi, STDOUT
    call print
    mov edi, STDOUT
    lea rsi, [newline]
    mov edx, 1
    call print
next_value:
    inc r15
    cmp r15, 256
    jb report_loop

    ; ---- stderr summary: "count: N of CAP bytes"
    mov edi, STDERR
    lea rsi, [msg_sum]
    mov edx, msg_sum_len
    call print
    mov rax, r14
    call utoa
    mov edi, STDERR
    call print
    mov edi, STDERR
    lea rsi, [msg_of]
    mov edx, msg_of_len
    call print
    mov rax, r13
    call utoa
    mov edi, STDERR
    call print
    mov edi, STDERR
    lea rsi, [msg_bytes]
    mov edx, msg_bytes_len
    call print

    mov eax, SYS_EXIT
    xor edi, edi            ; exit(0)
    syscall

; print: write(edi, rsi, rdx). Clobbers rax, rcx, r11.
print:
    mov eax, SYS_WRITE
    syscall
    ret

; utoa: rax -> decimal text. Returns rsi = first digit, rdx = length.
; Clobbers rax, rcx, rdx.
utoa:
    lea rsi, [digits_end]
    mov ecx, 10
utoa_next:
    xor edx, edx
    div rcx                 ; rax = rdx:rax / 10, rdx = remainder
    add dl, '0'
    dec rsi
    mov [rsi], dl
    test rax, rax
    jnz utoa_next
    mov edx, digits_end
    sub rdx, rsi
    ret

; ---- data
msg_full:  db "count: input truncated, buffer full", 10
msg_full_len equ $ - msg_full
msg_sum:   db "count: "
msg_sum_len equ $ - msg_sum
msg_of:    db " of "
msg_of_len equ $ - msg_of
msg_bytes: db " bytes", 10
msg_bytes_len equ $ - msg_bytes
quoted:    db "'?' "
hexlabel:  db "0x?? "
newline:   db 10
hexdigits: db "0123456789ABCDEF"
digits:    resb 20
digits_end:

align 16
counts:    resd 256         ; 1 KiB of counters, one dword per byte value
buf:                        ; input buffer: from here up to rsp - RESERVE
