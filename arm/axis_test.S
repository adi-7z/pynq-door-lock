.syntax unified
.cpu cortex-a9
.arm
.text
.global _start
_start:
    cpsid if
    ldr r0, =0x41200000
    ldr r1, =0x03000000     @ status word observed by XSDB in DDR
    ldr r2, =0x0014001a     @ enable, length 4, digits 0122
    mov r3, #0
    mov r4, #1
    str r3, [r0]
    dsb sy
    ldr r5, [r0, #8]
    tst r5, #7
    bne failed
    str r2, [r0]
next:
    dsb sy
    str r4, [r1]
    dsb sy
wait_pin:
    ldr r5, [r0, #8]
    and r6, r5, #7
    cmp r6, #3
    bne wait_pin
    ubfx r6, r5, #3, #9
    orr r6, r2, r6, lsl #23
    cmp r4, #2
    orreq r6, r6, #0x200000
    str r6, [r0]
    dsb sy
    orr r6, r6, #0x400000
    str r6, [r0]
    dsb sy
    ldr r5, [r0, #8]
    and r5, r5, #7
    str r2, [r0]
    cmp r4, #2
    beq accepted
    cmp r5, #0
    bne failed
    mov r4, #2
    b next
accepted:
    cmp r5, #5
    bne failed
    mov r4, #3
    b done
failed:
    mov r4, #255
done:
    str r3, [r0]
    dsb sy
    str r4, [r1]
    dsb sy
idle:
    wfe
    b idle
.ltorg
