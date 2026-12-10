`timescale 1ns/1ps
module tb_pin_lock;
    localparam ENTRY = 15, PULSE = 3, SUCCESS = 10;
    reg clk = 0;
    reg auth_reset = 0, enter = 0, voice_verified = 0, voice_valid = 0;
    reg [1:0] digit = 0;
    wire pin_verified, voice_ready, unlock;
    wire [3:0] led;
    always #5 clk = ~clk;

    pin_lock #(.CLOCK_HZ(1000), .ENTRY_MS(ENTRY), .ERROR_MS(PULSE), .SUCCESS_MS(SUCCESS))
        dut (.clk(clk), .auth_reset(auth_reset), .digit(digit), .enter(enter),
             .voice_verified(voice_verified), .voice_valid(voice_valid),
             .pin_verified(pin_verified), .voice_ready(voice_ready), .unlock(unlock), .led(led));

    task cycles;
        input integer count;
        begin repeat (count) @(negedge clk); end
    endtask
    task reset_lock;
        begin
            auth_reset = 1; cycles(1); auth_reset = 0;
            if ({pin_verified, unlock, led} !== 0) $fatal(1, "Reset did not clear outputs");
        end
    endtask
    task submit;
        input [1:0] value;
        input integer hold_cycles;
        begin
            digit = value; enter = 1; cycles(hold_cycles);
            enter = 0; cycles(1);
        end
    endtask
    task correct_pin;
        begin submit(0,4); submit(1,2); submit(2,2); submit(2,1); end
    endtask
    task wait_for_decision;
        integer i;
        begin
            // One cycle has already passed since the last submission.
            for (i=1; i<ENTRY; i=i+1) begin
                if ({pin_verified, unlock, led} !== 0) $fatal(1, "Premature feedback");
                cycles(1);
            end
        end
    endtask
    task wrong_feedback;
        integer pulse, j;
        begin
            for (pulse=0; pulse<3; pulse=pulse+1) begin
                enter = 1;
                for (j=0; j<PULSE; j=j+1) begin
                    if (led !== 4'hf || pin_verified || unlock) $fatal(1, "Wrong ON pulse");
                    cycles(1);
                end
                for (j=0; j<PULSE; j=j+1) begin
                    if (led !== 0 || pin_verified || unlock) $fatal(1, "Wrong OFF pulse");
                    cycles(1);
                end
            end
            cycles(ENTRY+2);
            if (led !== 0 || pin_verified || unlock) $fatal(1, "Did not return to idle");
            enter = 0; cycles(1);
        end
    endtask
    task correct_feedback;
        integer j;
        begin
            for (j=0; j<SUCCESS; j=j+1) begin
                enter = 1;
                if (led !== 4'hf || !pin_verified || unlock || voice_ready)
                    $fatal(1, "Incorrect success timing or authentication");
                cycles(1);
            end
            enter = 0;
            if (led !== 0 || !pin_verified || unlock) $fatal(1, "Success pulse did not end");
            cycles(1);
        end
    endtask

    initial begin
        $dumpfile("tb_pin_lock.vcd");
        $dumpvars(0, tb_pin_lock);
        cycles(1); reset_lock();
        correct_pin(); wait_for_decision(); correct_feedback();
        if (!voice_ready) $fatal(1, "Missing voice ready");
        voice_verified = 1; cycles(1);
        if (unlock) $fatal(1, "Result accepted without valid");
        voice_valid = 1; cycles(1);
        if (!unlock || !pin_verified) $fatal(1, "Valid PIN and voice failed");

        reset_lock(); // Deliberately keep the previous pass and valid levels high.
        correct_pin(); wait_for_decision(); correct_feedback(); cycles(3);
        if (unlock || voice_ready) $fatal(1, "Stale result armed or unlocked");
        voice_valid = 0; cycles(1);
        if (!voice_ready) $fatal(1, "Voice handshake did not arm");
        voice_verified = 0; voice_valid = 1; cycles(1);
        if (unlock || pin_verified) $fatal(1, "Rejected voice did not clear PIN");

        voice_verified = 1;
        submit(0,1); submit(1,1); submit(2,1); submit(3,1);
        wait_for_decision(); wrong_feedback(); voice_valid = 0;
        submit(1,1); submit(2,1); submit(2,1); wait_for_decision(); wrong_feedback(); // Missing leading zero
        correct_pin(); submit(0,1); wait_for_decision(); wrong_feedback();
        submit(3,1); correct_pin(); // The last four digits match, but the attempt is too long.
        wait_for_decision(); wrong_feedback();
        submit(0,1); submit(1,1); reset_lock(); cycles(ENTRY+2);
        if (led !== 0 || pin_verified || unlock) $fatal(1, "Reset did not cancel partial PIN");

        // Total entry spans more than ENTRY cycles but each gap is shorter.
        submit(0,1); cycles(9); submit(1,1); cycles(9);
        submit(2,1); cycles(9); submit(2,1);
        wait_for_decision(); correct_feedback();
        reset_lock();
        $display("PASS: PIN sequences, inactivity, held enter, LED timing, voice handshake and reset");
        $finish;
    end
endmodule
