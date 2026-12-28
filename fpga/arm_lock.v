// Shared 125 MHz FCLK for GPIO, buttons and FSM.
module arm_lock #(parameter integer HZ=125000000)(input wire clk, input wire resetn, input wire [3:0] btn,
    input wire [31:0] control, output wire [31:0] status, output wire [3:0] led);
    wire [1:0] digit;
    wire enter, chord;
    buttons #(.HZ(HZ)) keypad(clk, btn, digit, enter, chord);
    arm_session #(.HZ(HZ)) session(clk, !resetn || chord, digit, enter, control, status, led);
endmodule

module arm_session #(parameter HZ=125000000, parameter WAIT_SECONDS=30)
    (input wire clk, input wire reset, input wire [1:0] digit, input wire enter,
     input wire [31:0] control, output wire [31:0] status, output wire [3:0] led);
    wire pin_ok, ready, unlocked;
    reg [19:0] config_q = 0;
    reg [8:0] attempt = 0;
    reg [31:0] elapsed = 0;
    reg was_ready = 0;
    wire [3:0] length = control[19:16];
    wire clear = reset || !control[20] || config_q != control[19:0] ||
                 length < 4 || length > 8 || elapsed >= HZ * WAIT_SECONDS - 1;
    wire valid = control[22] && control[31:23] == attempt;
    assign status = {20'd0, attempt, unlocked, ready && was_ready, pin_ok};
    always @(posedge clk) begin
        config_q <= control[19:0];
        was_ready <= ready;
        if (ready && !was_ready) attempt <= attempt + 1'b1;
        if (clear || !ready) elapsed <= 0;
        else elapsed <= elapsed + 1'b1;
    end
    lock_core #(.PIN_DIGITS(8), .CLOCK_HZ(HZ)) core(
        control[15:0], length, clk, clear, digit, enter, control[21],
        valid, pin_ok, unlocked, led, ready);
endmodule
