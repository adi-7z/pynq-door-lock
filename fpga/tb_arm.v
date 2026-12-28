module tb_arm;
    reg clk=0, reset=0, enter=0;
    reg [1:0] digit;
    reg [31:0] ctrl=0;
    wire [31:0] status;
    wire [3:0] led;
    always #5 clk=~clk;
    arm_session #(.HZ(1000),.WAIT_SECONDS(3)) dut(clk,reset,digit,enter,ctrl,status,led);
    task tick(input integer n); repeat(n) @(negedge clk); endtask
    task submit(input integer n,input [15:0] code);
        integer i;
        begin
            for(i=n-1;i>=0;i=i-1) begin
                digit=code>>(2*i); enter=1; tick(1); enter=0; tick(1);
            end
            tick(2505);
        end
    endtask
    initial begin
        ctrl='h14001a; tick(3);
        submit(4,'h1b); if(status[2:0]) $fatal(1,"wrong PIN");
        tick(900); submit(4,'h1a); if(status[2:0]!=3) $fatal(1,"PIN");
        tick(3000); if(status[2:0]) $fatal(1,"timeout");
        submit(4,'h1a); ctrl[31:21]={9'd1,2'b11}; tick(2);
        if(status[2:0]!=3) $fatal(1,"stale response");
        ctrl[31:21]={status[11:3],2'b10}; tick(2);
        if(status[2:0]) $fatal(1,"voice fail");
        ctrl='h18001a; tick(3); submit(4,'h1a);
        if(status[2:0]) $fatal(1,"short PIN");
        tick(900); submit(8,'h1a);
        if(status[2:0]!=3) $fatal(1,"leading zeros");
        ctrl[31:21]={status[11:3],2'b11}; tick(2);
        if(!status[2]) $fatal(1,"unlock");
        ctrl=0; tick(2); if(status[2:0]) $fatal(1,"disable");
        $display("PASS ARM GPIO sessions"); $finish;
    end
endmodule
