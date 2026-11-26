; life.asm -- Conway's Game of Life, drawn on the program's own terminal
;
; The board lives in memory as two 32x32 byte grids (30x30 live area plus a
; dead border, so every neighbor is at a fixed offset). Each generation reads
; one grid, writes the other, swaps the pointers, then redraws the screen in
; place with escape codes: ESC[H homes the cursor, so each frame overwrites
; the last. Two board rows share one character row using half blocks.
;
; concepts: 2D arrays, neighbor offsets, double buffering, ANSI escape codes
; try: run 0, watch the screen; F2 flips to the hex view of the grids (cols 32 lines them up)

SYS_WRITE equ 1
SYS_EXIT  equ 60
STDOUT    equ 1
STDERR    equ 2
W         equ 32            ; row stride in bytes
H         equ 32
PAIRS     equ (H - 2) / 2   ; character rows: two board rows each
GENS      equ 100           ; generations to run

_start:
    ; ---- plot the seed pattern: (row, col) pairs ended by 0xFF
    lea rbx, [seed]
    xor r10d, r10d          ; r10 = population
plot:
    movzx eax, byte [rbx]
    cmp al, 0xFF
    je plotted
    imul eax, W
    movzx edx, byte [rbx + 1]
    add eax, edx            ; rax = row * W + col
    mov byte [rax + grid_a], 1
    inc r10
    add rbx, 2
    jmp plot
plotted:
    lea r12, [grid_a]       ; r12 = current generation
    lea r13, [grid_b]       ; r13 = next generation
    xor r14d, r14d          ; r14 = generation number
    lea rsi, [s_init]       ; clear screen, hide cursor
    mov edx, s_init_len
    call out
    call draw

gen_loop:
    ; ---- next = rule(current) for every interior cell
    mov rsi, r12
    add rsi, W + 1
    mov rdi, r13
    add rdi, W + 1
    xor r10d, r10d
    mov r8, H - 2
row_loop:
    mov r9, W - 2
cell_loop:
    movzx eax, byte [rsi - W - 1]   ; sum the 8 neighbors
    add al, [rsi - W]
    add al, [rsi - W + 1]
    add al, [rsi - 1]
    add al, [rsi + 1]
    add al, [rsi + W - 1]
    add al, [rsi + W]
    add al, [rsi + W + 1]
    xor edx, edx            ; dl = next state, assume dead
    cmp al, 3
    je born                 ; 3 neighbors: alive no matter what
    cmp al, 2
    jne store               ; not 2 or 3: dead
    mov dl, [rsi]           ; exactly 2: stays as it was
    jmp store
born:
    mov dl, 1
store:
    mov [rdi], dl
    add r10, rdx
    inc rsi
    inc rdi
    dec r9
    jnz cell_loop
    add rsi, 2
    add rdi, 2
    dec r8
    jnz row_loop

    xchg r12, r13           ; next becomes current (no copying)
    inc r14
    call draw
    test r10, r10
    jz finished             ; everything died
    cmp r14, GENS
    jb gen_loop

finished:
    lea rsi, [s_fini]       ; show the cursor again, park it below the board
    mov edx, s_fini_len
    call out
    ; stderr: "life: 100 generations, 57 alive"
    mov edi, STDERR
    lea rsi, [s_done]
    mov edx, s_done_len
    call write
    mov rax, r14
    mov edi, STDERR
    call write_num
    mov edi, STDERR
    lea rsi, [s_gens]
    mov edx, s_gens_len
    call write
    mov rax, r10
    mov edi, STDERR
    call write_num
    mov edi, STDERR
    lea rsi, [s_alive_nl]
    mov edx, s_alive_nl_len
    call write
    mov eax, SYS_EXIT
    xor edi, edi
    syscall

; ---- draw: one full frame. Free to clobber everything but r10, r12-r14.
draw:
    lea rsi, [s_head]       ; home cursor + title + "gen "
    mov edx, s_head_len
    call out
    mov rax, r14
    mov edi, STDOUT
    call write_num
    lea rsi, [s_pop]
    mov edx, s_pop_len
    call out
    mov rax, r10
    mov edi, STDOUT
    call write_num
    lea rsi, [s_eol]        ; erase leftovers of a longer old number
    mov edx, s_eol_len
    call out
    lea rsi, [s_top]
    mov edx, s_top_len
    call out

    mov rbx, r12
    add rbx, W + 1          ; rbx = top-left interior cell
    mov r8, PAIRS
draw_row:
    lea rsi, [s_left]
    mov edx, s_left_len
    call out
    lea rdi, [line]
    mov r9, W - 2
draw_cell:
    movzx eax, byte [rbx]   ; top cell
    add eax, eax
    add al, [rbx + W]       ; + bottom cell: 0..3 = none, ▄, ▀, █
    shl eax, 2              ; 4-byte table entries: length, then UTF-8 bytes
    movzx ecx, byte [rax + glyphs]
    mov dl, [rax + glyphs + 1]
    mov [rdi], dl
    cmp ecx, 1
    je cell_done
    mov dl, [rax + glyphs + 2]
    mov [rdi + 1], dl
    mov dl, [rax + glyphs + 3]
    mov [rdi + 2], dl
cell_done:
    add rdi, rcx
    inc rbx
    dec r9
    jnz draw_cell
    mov rdx, rdi            ; write the row of cells
    lea rsi, [line]
    sub rdx, rsi
    call out
    lea rsi, [s_right]
    mov edx, s_right_len
    call out
    add rbx, 2 + W          ; skip the borders and the pair's second row
    dec r8
    jnz draw_row
    lea rsi, [s_bot]
    mov edx, s_bot_len
    call out
    ret

; out: write(stdout, rsi, rdx)
out:
    mov edi, STDOUT
; write: write(edi, rsi, rdx). Clobbers rax, rcx, r11.
write:
    mov eax, SYS_WRITE
    syscall
    ret

; write_num: rax as decimal to fd edi. Clobbers rax, rcx, rdx, rsi, r11.
write_num:
    lea rsi, [digits_end]
    mov ecx, 10
wn_next:
    xor edx, edx
    div rcx
    add dl, '0'
    dec rsi
    mov [rsi], dl
    test rax, rax
    jnz wn_next
    mov edx, digits_end
    sub rdx, rsi
    jmp write

; ---- strings (27 = ESC)
s_init:  db 27, "[2J", 27, "[?25l"
s_init_len equ $ - s_init
s_head:  db 27, "[H", 27, "[1;36m Conway's Game of Life ", 27, "[0m  gen "
s_head_len equ $ - s_head
s_pop:   db "  alive "
s_pop_len equ $ - s_pop
s_eol:   db 27, "[K", 10
s_eol_len equ $ - s_eol
s_top:   db 27, "[36m ┌──────────────────────────────┐", 10
s_top_len equ $ - s_top
s_left:  db 27, "[36m │", 27, "[32m"
s_left_len equ $ - s_left
s_right: db 27, "[36m│", 10
s_right_len equ $ - s_right
s_bot:   db 27, "[36m └──────────────────────────────┘", 27, "[0m", 10
s_bot_len equ $ - s_bot
s_fini:  db 27, "[?25h", 27, "[20;1H"
s_fini_len equ $ - s_fini
s_done:  db "life: "
s_done_len equ $ - s_done
s_gens:  db " generations, "
s_gens_len equ $ - s_gens
s_alive_nl: db " alive", 10
s_alive_nl_len equ $ - s_alive_nl

; half-block glyphs: [length, bytes...] for (top, bottom) = 00, 01, 10, 11
glyphs:  db 1, " ", 0, 0
         db 3, "▄"
         db 3, "▀"
         db 3, "█"

digits:  resb 20
digits_end:
line:    resb 96

; seed: an R-pentomino (chaotic for a long time), a glider heading into it,
; and a blinker off to the side
seed:
    db 14,16, 14,17, 15,15, 15,16, 16,16             ; R-pentomino
    db 3,4, 4,5, 5,3, 5,4, 5,5                       ; glider
    db 25,24, 25,25, 25,26                           ; blinker
    db 0xFF

align 32
grid_a:  resb W * H
grid_b:  resb W * H
