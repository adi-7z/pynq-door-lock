module pynq_z2_top(
    input wire clk,
    input wire [3:0] btn,
    output wire [3:0] led
);
    wire [1:0] digit;
    wire enter, auth_reset, voice_verified, voice_valid, pin_verified, unlock, voice_ready;
    buttons keypad(clk, btn, digit, enter, auth_reset);
    pin_lock lock_fsm (
        .clk(clk), .auth_reset(auth_reset), .digit(digit), .enter(enter),
        .voice_verified(voice_verified), .voice_valid(voice_valid),
        .pin_verified(pin_verified), .unlock(unlock), .led(led), .voice_ready(voice_ready)
    );

    // VIO is retained only for the voice decision; its input probes show status.
    vio_lock controls (
        .clk(clk),
        .probe_in0(pin_verified), .probe_in1(voice_ready),
        .probe_in2(unlock), .probe_in3(led),
        .probe_out0(voice_verified), .probe_out1(voice_valid)
    );
endmodule
