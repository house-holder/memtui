; crc32.asm -- the CRC-32 checksum of stdin, one bit at a time
;
; CRC-32 (used by zip, png and ethernet) treats the data as one giant binary
; number, divides it by a fixed polynomial, and keeps the remainder. In code
; that's simpler than it sounds: xor each byte into the bottom of the CRC,
; then 8 times: shift right, and if a 1 fell out, xor in the polynomial.
; The answer is printed in hex. Check it in Python:
;   python3 -c "import zlib; print(hex(zlib.crc32(b'hello')))"
;
; concepts: xor, shr, test, conditional xor, nibbles to hex digits, a lookup table
; try: stdin "hello"  then  run 0  (it should print 3610a686)
; input: any bytes, e.g. stdin "hello"

SYS_READ  equ 0
SYS_WRITE equ 1
SYS_EXIT  equ 60
POLY      equ 0xEDB88320        ; the CRC-32 polynomial, bit-reversed

_start:
    mov r12d, -1                ; crc = 0xFFFFFFFF
.read:
    mov eax, SYS_READ           ; rax = read(0, buf, 64)
    xor edi, edi
    lea rsi, [buf]
    mov edx, 64
    syscall
    test rax, rax
    jle .finish                 ; 0 = end of input
    lea rsi, [buf]
    mov rcx, rax                ; rcx = bytes to process
.byte:
    movzx eax, byte [rsi]
    xor r12d, eax               ; crc ^= byte
    mov r8d, 8
.bit:
    mov edx, r12d
    shr r12d, 1                 ; crc >>= 1 ...
    test edx, 1                 ; ... and if the bit that fell out was 1,
    jz .next_bit
    xor r12d, POLY              ; crc ^= POLY
.next_bit:
    dec r8d
    jnz .bit
    inc rsi
    dec rcx
    jnz .byte
    jmp .read
.finish:
    not r12d                    ; crc ^= 0xFFFFFFFF
    lea rdi, [hex + 7]          ; 8 hex digits, written from the right
    mov r8d, 8
.digit:
    mov eax, r12d
    and eax, 15                 ; the low nibble: 0..15
    movzx eax, byte [rax + digits]   ; look up its character
    mov [rdi], al
    shr r12d, 4                 ; next nibble
    dec rdi
    dec r8d
    jnz .digit
    mov eax, SYS_WRITE          ; write(1, hex, 9)
    mov edi, 1
    lea rsi, [hex]
    mov edx, 9
    syscall
    mov eax, SYS_EXIT
    xor edi, edi
    syscall

digits: db "0123456789abcdef"
hex:    db "00000000", 10
buf:    resb 64
