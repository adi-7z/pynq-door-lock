module door_top(
    input wire [3:0] btn, output wire [3:0] led,
    inout [14:0] DDR_addr, inout [2:0] DDR_ba,
    inout DDR_cas_n, DDR_ck_n, DDR_ck_p, DDR_cke, DDR_cs_n,
    inout [3:0] DDR_dm, inout [31:0] DDR_dq,
    inout [3:0] DDR_dqs_n, DDR_dqs_p,
    inout DDR_odt, DDR_ras_n, DDR_reset_n, DDR_we_n,
    inout FIXED_IO_ddr_vrn, FIXED_IO_ddr_vrp,
    inout [53:0] FIXED_IO_mio,
    inout FIXED_IO_ps_clk, FIXED_IO_ps_porb, FIXED_IO_ps_srstb
);
    wire clk, resetn;
    wire [31:0] control, status;
    door system(
        .DDR_addr(DDR_addr), .DDR_ba(DDR_ba), .DDR_cas_n(DDR_cas_n),
        .DDR_ck_n(DDR_ck_n), .DDR_ck_p(DDR_ck_p), .DDR_cke(DDR_cke),
        .DDR_cs_n(DDR_cs_n), .DDR_dm(DDR_dm), .DDR_dq(DDR_dq),
        .DDR_dqs_n(DDR_dqs_n), .DDR_dqs_p(DDR_dqs_p), .DDR_odt(DDR_odt),
        .DDR_ras_n(DDR_ras_n), .DDR_reset_n(DDR_reset_n), .DDR_we_n(DDR_we_n),
        .FIXED_IO_ddr_vrn(FIXED_IO_ddr_vrn), .FIXED_IO_ddr_vrp(FIXED_IO_ddr_vrp),
        .FIXED_IO_mio(FIXED_IO_mio), .FIXED_IO_ps_clk(FIXED_IO_ps_clk),
        .FIXED_IO_ps_porb(FIXED_IO_ps_porb), .FIXED_IO_ps_srstb(FIXED_IO_ps_srstb),
        .clk(clk), .resetn(resetn), .control(control), .status(status)
    );
    arm_lock lock(clk,resetn,btn,control,status,led);
endmodule
