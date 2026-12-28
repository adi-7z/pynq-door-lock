module buttons #(parameter integer HZ=125000000)(input wire clk, input wire [3:0] btn,
    output reg [1:0] digit = 0, output reg enter = 0, output wire auth_reset);
    // BTN0..BTN3 enter digits 0..3. The all-buttons chord resets the lock.
    // PYNQ-Z2 buttons are active-high. Synchronize and debounce them before use.
    localparam integer DEBOUNCE_TICKS = HZ / 100; // 10 ms

    reg [3:0] btn_meta = 4'b0000;
    reg [3:0] btn_sync = 4'b0000;
    reg [3:0] btn_candidate = 4'b0000;
    reg [3:0] btn_clean = 4'b0000;
    reg [3:0] btn_previous = 4'b0000;
    reg [20:0] debounce_count = 0;
    wire [3:0] button_rise = btn_clean & ~btn_previous;



    assign auth_reset = &btn_clean;
    always @(posedge clk) begin
        // Two flip-flops reduce metastability risk from asynchronous buttons.
        btn_meta <= btn;
        btn_sync <= btn_meta;

        // Accept a new button vector only after it remains stable for 10 ms.
        if (btn_sync != btn_candidate) begin
            btn_candidate <= btn_sync;
            debounce_count <= 0;
        end else if (btn_candidate != btn_clean) begin
            if (debounce_count == DEBOUNCE_TICKS - 1) begin
                btn_clean <= btn_candidate;
                debounce_count <= 0;
            end else begin
                debounce_count <= debounce_count + 1'b1;
            end
        end else begin
            debounce_count <= 0;
        end

        // Turn exactly one debounced button press into a digit and enter pulse.
        // Simultaneous presses are ignored; all four together are the reset chord.
        btn_previous <= btn_clean;
        enter <= 1'b0;
        case (button_rise)
            4'b0001: begin digit <= 2'd0; enter <= 1'b1; end // BTN0
            4'b0010: begin digit <= 2'd1; enter <= 1'b1; end // BTN1
            4'b0100: begin digit <= 2'd2; enter <= 1'b1; end // BTN2
            4'b1000: begin digit <= 2'd3; enter <= 1'b1; end // BTN3
            default: ;
        endcase
    end

endmodule
