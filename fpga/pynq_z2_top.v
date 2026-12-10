module pynq_z2_top(input wire clk, output wire [3:0] led);
    wire [3:0] digit;
    wire enter, auth_reset, voice_verified, voice_valid;
    wire pin_verified, unlock, voice_ready;

    pin_lock lock_fsm (
        .clk(clk), .auth_reset(auth_reset), .digit(digit), .enter(enter),
        .voice_verified(voice_verified), .voice_valid(voice_valid),
        .pin_verified(pin_verified), .unlock(unlock), .led(led), .voice_ready(voice_ready)
    );

    vio_lock controls (
        .clk(clk), .probe_in0(pin_verified), .probe_in1(voice_ready),
        .probe_in2(unlock), .probe_in3(led),
        .probe_out0(digit), .probe_out1(enter), .probe_out2(auth_reset),
        .probe_out3(voice_verified), .probe_out4(voice_valid)
    );
endmodule
