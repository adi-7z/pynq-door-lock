module pin_lock #(
    parameter integer PIN_DIGITS = 4,
    parameter [4*PIN_DIGITS-1:0] PIN_CODE = 16'h0122, // One decimal digit per nibble
    parameter integer CLOCK_HZ = 125_000_000,         // Multiple of 1000
    parameter integer ENTRY_MS = 1500,
    parameter integer ERROR_MS = 300,
    parameter integer SUCCESS_MS = 1000
) (
    input wire clk,
    input wire auth_reset,
    input wire [3:0] digit,
    input wire enter,
    input wire voice_verified,
    input wire voice_valid,
    output wire pin_verified,
    output wire unlock,
    output wire [3:0] led,
    output wire voice_ready
);
    localparam integer ENTRY_TICKS = (CLOCK_HZ / 1000) * ENTRY_MS;
    localparam integer ERROR_TICKS = (CLOCK_HZ / 1000) * ERROR_MS;
    localparam integer SUCCESS_TICKS = (CLOCK_HZ / 1000) * SUCCESS_MS;

    localparam [2:0] IDLE = 0, ENTER_PIN = 1, ERROR_ON = 2,
                     ERROR_OFF = 3, PIN_ACCEPTED = 4, WAIT_VOICE = 5,
                     UNLOCKED = 6;

    // Initial values are supported by FPGA synthesis and set the power-up state.
    reg [2:0] state = IDLE;
    reg [31:0] ticks = 0;
    integer digit_count = 0;
    reg [4*PIN_DIGITS-1:0] entered_pin = 0;
    reg invalid_attempt = 0;
    reg [1:0] completed_pulses = 0;
    reg enter_previous = 0;
    reg voice_armed = 0;

    assign pin_verified = state == PIN_ACCEPTED || state == WAIT_VOICE || state == UNLOCKED;
    assign voice_ready = state == WAIT_VOICE && voice_armed;
    assign unlock = state == UNLOCKED;
    assign led = (state == ERROR_ON || state == PIN_ACCEPTED) ? 4'b1111 : 4'b0000;

    // Inputs are synchronous to clk. Hold requested levels across a clock edge.
    always @(posedge clk) begin
        enter_previous <= enter; // Track edges even while input is ignored.
        if (auth_reset) begin
            state <= IDLE;
            ticks <= 0;
            digit_count <= 0;
            entered_pin <= 0;
            invalid_attempt <= 0;
            completed_pulses <= 0;
            voice_armed <= 0;
        end else begin
            case (state)
                IDLE: if (enter && !enter_previous) begin
                    entered_pin <= {{(4*PIN_DIGITS-4){1'b0}}, digit};
                    digit_count <= 1;
                    invalid_attempt <= digit > 9;
                    ticks <= 0;
                    state <= ENTER_PIN;
                end
                ENTER_PIN: begin
                    // The timeout closes this attempt, even if enter rises on that edge.
                    if (ticks == ENTRY_TICKS - 1) begin
                        ticks <= 0;
                        completed_pulses <= 0;
                        voice_armed <= 0;
                        if (!invalid_attempt && digit_count == PIN_DIGITS && entered_pin == PIN_CODE)
                            state <= PIN_ACCEPTED;
                        else
                            state <= ERROR_ON;
                    end else if (enter && !enter_previous) begin
                        ticks <= 0;
                        entered_pin <= {entered_pin[4*PIN_DIGITS-5:0], digit};
                        if (digit_count < PIN_DIGITS)
                            digit_count <= digit_count + 1;
                        if (digit_count == PIN_DIGITS || digit > 9)
                            invalid_attempt <= 1;
                    end else begin
                        ticks <= ticks + 1;
                    end
                end
                ERROR_ON: if (ticks == ERROR_TICKS - 1) begin
                    ticks <= 0;
                    state <= ERROR_OFF;
                end else ticks <= ticks + 1;
                ERROR_OFF: if (ticks == ERROR_TICKS - 1) begin
                    ticks <= 0;
                    if (completed_pulses == 2)
                        state <= IDLE;
                    else begin
                        completed_pulses <= completed_pulses + 1'b1;
                        state <= ERROR_ON;
                    end
                end else ticks <= ticks + 1;
                PIN_ACCEPTED: if (ticks == SUCCESS_TICKS - 1) begin
                    ticks <= 0;
                    state <= WAIT_VOICE;
                end else ticks <= ticks + 1;
                WAIT_VOICE: begin
                    // Require a low valid level in this session before accepting a result.
                    if (!voice_valid)
                        voice_armed <= 1;
                    else if (voice_armed) begin
                        voice_armed <= 0;
                        state <= voice_verified ? UNLOCKED : IDLE;
                    end
                end
                UNLOCKED: state <= UNLOCKED; // Authentication reset relocks.
                default: state <= IDLE;
            endcase
        end
    end
endmodule
