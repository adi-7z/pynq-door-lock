// One line per simulated GPIO transaction: control, raw buttons, cycles.
module tb_link;
    reg clk=0;
    reg [31:0] control=0;
    reg [3:0] btn=0;
    wire [31:0] status;
    wire [3:0] led;
    integer cycles;
    always #5 clk=~clk;
    arm_lock #(.HZ(1000)) dut(clk,1'b1,btn,control,status,led);
    initial begin
        while ($fscanf(32'h80000000, "%h %h %d", control, btn, cycles)==3) begin
            repeat (cycles) @(negedge clk);
            $display("%08x",status);
            $fflush();
        end
        $finish;
    end
endmodule
