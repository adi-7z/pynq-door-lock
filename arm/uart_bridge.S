@ Bare-metal Cortex-A9 UART0 (0xE0000000) <-> AXI GPIO (0x41200000) bridge.
@ Protocol (115200 8N1, ASCII lines ending in '\n', '\r' ignored):
@   "P"          -> "PONG\n"
@   "?"          -> "S<8-hex-status>\n"      (reads GPIO ch2 at 0x41200008)
@   "W<8-hex>"   -> "S<8-hex-status>\n"      (writes GPIO ch1 at 0x41200000, then reads ch2)
@   empty line   -> ignored
@   anything else-> "ERR\n"

.syntax unified
.cpu cortex-a9
.arm
.text
.global _start

_start:
    cpsid if
    ldr sp, =0x02010000
    ldr r8, =0x41200000     @ AXI GPIO base (ch1=0x00 control, ch2=0x08 status)
    ldr r9, =0xE0000000     @ PS UART0 base (CR=0x00, SR=0x2C, FIFO=0x30)
    ldr r10, =0x02001000    @ 16-byte line buffer in DDR

    @ Relock / clear AXI GPIO output on startup.
    mov r0, #0
    str r0, [r8, #0]
    dsb sy

    @ Reset UART0 TX/RX FIFOs and enable TX + RX (baud 115200 8N1 set by ps7_init).
    mov r0, #0x17           @ RXRST | TXRST | RXEN | TXEN
    str r0, [r9, #0x00]
1:
    ldr r0, [r9, #0x00]
    tst r0, #0x03           @ Wait for self-clearing RXRST/TXRST bits
    bne 1b
    mov r0, #0x14           @ Keep RXEN | TXEN active
    str r0, [r9, #0x00]

drain_rx:
    ldr r0, [r9, #0x2c]
    tst r0, #0x02           @ REMPTY
    bne ready_mailbox
    ldr r0, [r9, #0x30]
    b drain_rx

ready_mailbox:
    @ Signal XSDB (jtag.tcl) via DDR mailbox at 0x03000000 that the bridge is live.
    ldr r1, =0x03000000
    ldr r0, =0x42524447     @ 'BRDG'
    str r0, [r1]
    dsb sy

reset_line:
    mov r11, #0             @ Line length = 0

read_loop:
    bl getc
    cmp r0, #'\r'
    beq read_loop
    cmp r0, #'\n'
    beq dispatch
    cmp r11, #15
    strblt r0, [r10, r11]
    addlt r11, r11, #1
    movge r11, #16          @ Mark overflow
    b read_loop

dispatch:
    cmp r11, #0
    beq reset_line
    cmp r11, #1
    beq single_char
    cmp r11, #9
    beq write_cmd
    b send_err

single_char:
    ldrb r0, [r10, #0]
    cmp r0, #'P'
    beq send_pong
    cmp r0, #'p'
    beq send_pong
    cmp r0, #'?'
    beq status_cmd
    b send_err

status_cmd:
    bl send_status
    b reset_line

write_cmd:
    ldrb r0, [r10, #0]
    bic r0, r0, #0x20       @ Uppercase ASCII
    cmp r0, #'W'
    bne send_err

    mov r2, #1              @ Buffer index 1..8
    mov r3, #0              @ Accumulated 32-bit word
parse_hex:
    ldrb r0, [r10, r2]
    cmp r0, #'0'
    blt send_err
    cmp r0, #'9'
    suble r0, r0, #'0'
    ble hex_ok
    bic r0, r0, #0x20       @ 'a'..'f' -> 'A'..'F'
    cmp r0, #'A'
    blt send_err
    cmp r0, #'F'
    bgt send_err
    sub r0, r0, #('A' - 10)
hex_ok:
    lsl r3, r3, #4
    orr r3, r3, r0
    add r2, r2, #1
    cmp r2, #9
    blt parse_hex

    @ Write control word to AXI GPIO Channel 1 and wait briefly for PL status sync.
    str r3, [r8, #0]
    dsb sy
    mov r2, #64
settle:
    subs r2, r2, #1
    bne settle
    bl send_status
    b reset_line

send_pong:
    mov r0, #'P'
    bl putc
    mov r0, #'O'
    bl putc
    mov r0, #'N'
    bl putc
    mov r0, #'G'
    bl putc
    mov r0, #'\n'
    bl putc
    b reset_line

send_err:
    mov r0, #'E'
    bl putc
    mov r0, #'R'
    bl putc
    mov r0, #'R'
    bl putc
    mov r0, #'\n'
    bl putc
    b reset_line

send_status:
    push {r4, r5, lr}
    dsb sy
    ldr r4, [r8, #8]
    mov r0, #'S'
    bl putc
    mov r5, #28
hex_out:
    lsr r0, r4, r5
    and r0, r0, #0x0f
    cmp r0, #10
    addlt r0, r0, #'0'
    addge r0, r0, #('A' - 10)
    bl putc
    subs r5, r5, #4
    bpl hex_out
    mov r0, #'\n'
    bl putc
    pop {r4, r5, pc}

putc:
1:
    ldr r1, [r9, #0x2c]
    tst r1, #0x10           @ TFUL
    bne 1b
    str r0, [r9, #0x30]
    bx lr

getc:
1:
    ldr r1, [r9, #0x2c]
    tst r1, #0x02           @ REMPTY
    bne 1b
    ldr r0, [r9, #0x30]
    and r0, r0, #0xff
    bx lr

.ltorg
