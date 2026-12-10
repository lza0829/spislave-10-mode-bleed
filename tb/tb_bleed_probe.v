`timescale 1ns/1ps
// 切档串档探针：同一份激励分别对旧版（有串档）与新版（已隔离）编译运行。
//   交易半途切档，且片选保持选中、时钟按原档节拍继续灌完整写命令与数据。
//   旧版：邻档被写成灌入值 → RED_STATE
//   新版：邻档数据格原样 → GREEN_STATE
// plusargs: EXPECT=red|green
module tb_bleed_probe;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1;
    reg sclk = 0;
    reg mosi = 0;
    wire miso;
    wire busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;

    always #5 clk = ~clk;

    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );

    integer cycle;
    integer i;
    reg [255:0] expect_tag;

    function [7:0] regcell;
        input integer m;
        input integer a;
        begin
            case (m)
                0: case (a) 0: regcell = dut.u0.regs[0]; 1: regcell = dut.u0.regs[1];
                           2: regcell = dut.u0.regs[2]; 3: regcell = dut.u0.regs[3];
                           4: regcell = dut.u0.regs[4]; 5: regcell = dut.u0.regs[5];
                           6: regcell = dut.u0.regs[6]; default: regcell = dut.u0.regs[7]; endcase
                1: case (a) 0: regcell = dut.u1.regs[0]; 1: regcell = dut.u1.regs[1];
                           2: regcell = dut.u1.regs[2]; 3: regcell = dut.u1.regs[3];
                           4: regcell = dut.u1.regs[4]; 5: regcell = dut.u1.regs[5];
                           6: regcell = dut.u1.regs[6]; default: regcell = dut.u1.regs[7]; endcase
                2: case (a) 0: regcell = dut.u2.regs[0]; 1: regcell = dut.u2.regs[1];
                           2: regcell = dut.u2.regs[2]; 3: regcell = dut.u2.regs[3];
                           4: regcell = dut.u2.regs[4]; 5: regcell = dut.u2.regs[5];
                           6: regcell = dut.u2.regs[6]; default: regcell = dut.u2.regs[7]; endcase
                default: case (a) 0: regcell = dut.u3.regs[0]; 1: regcell = dut.u3.regs[1];
                           2: regcell = dut.u3.regs[2]; 3: regcell = dut.u3.regs[3];
                           4: regcell = dut.u3.regs[4]; 5: regcell = dut.u3.regs[5];
                           6: regcell = dut.u3.regs[6]; default: regcell = dut.u3.regs[7]; endcase
            endcase
        end
    endfunction

    task sys_tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
        end
    endtask

    task park;
        input integer m;
        begin
            cs_n = 1;
            mosi = 0;
            sclk = (m >= 2) ? 1'b1 : 1'b0;
            mode_sel = m[1:0];
            repeat (6) sys_tick;
        end
    endtask

    task spi_byte_cur;
        input [7:0] din;
        integer b;
        reg cpol;
        reg sr;
        begin
            cpol = (mode_sel >= 2'd2);
            sr = (mode_sel == 2'd0 || mode_sel == 2'd3);
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = din[b];
                if (cpol == 1'b0) begin
                    if (sr) begin
                        repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                    end else begin
                        sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                    end
                end else begin
                    if (sr) begin
                        repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick;
                    end else begin
                        repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick;
                    end
                end
            end
        end
    endtask

    task bus_write;
        input integer m;
        input [6:0] a;
        input [7:0] v;
        begin
            park(m);
            cs_n = 0;
            repeat (4) sys_tick;
            spi_byte_cur({1'b1, a});
            spi_byte_cur(v);
            cs_n = 1;
            sclk = (m >= 2) ? 1'b1 : 1'b0;
            mosi = 0;
            repeat (6) sys_tick;
        end
    endtask

    // 半途切档且片选保持选中，继续按原档节拍灌一帧写
    task bleed;
        input integer from_m;
        input integer via_m;
        input [7:0] value;
        integer b;
        begin
            cs_n = 0;
            repeat (4) sys_tick;
            mode_sel = via_m[1:0];
            repeat (2) sys_tick;
            // 写命令 0x83（写址3）
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = (8'h83 >> b) & 1;
                if (from_m < 2) begin
                    repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                end else begin
                    repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick;
                end
            end
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = (value >> b) & 1;
                if (from_m < 2) begin
                    repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                end else begin
                    repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick;
                end
            end
            cs_n = 1;
            sclk = (via_m >= 2) ? 1'b1 : 1'b0;
            mosi = 0;
            repeat (8) sys_tick;
        end
    endtask

    initial begin
        cycle = 0;
        expect_tag = "green";
        if ($value$plusargs("EXPECT=%s", expect_tag) == 0) expect_tag = "green";
        rst_n = 0;
        repeat (5) sys_tick;
        rst_n = 1;
        repeat (4) sys_tick;
        $display("BLEED_BEGIN expect_tag=%0s", expect_tag);

        // 基线：零档与二档各写独特值，作为邻档参照
        bus_write(0, 7'h03, 8'hC5);
        bus_write(2, 7'h03, 8'h42);
        bus_write(1, 7'h03, 8'h41);

        // 探针一：零档开帧后切到一档，继续按零档节拍灌值 0xE1
        park(0);
        bleed(0, 1, 8'hE1);
        $display("BLEED_CASE from=0 via=1 inject=E1 mode0_da=%02h mode1_da=%02h",
            regcell(0,3), regcell(1,3));
        if (regcell(1,3) === 8'hE1) begin
            $display("BLEED_RED neighbor=1 cell=3 value=%02h baseline=%02h", regcell(1,3), 8'h41);
        end else begin
            $display("BLEED_GREEN neighbor=1 cell=3 value=%02h baseline=%02h", regcell(1,3), 8'h41);
        end
        if (regcell(0,3) === 8'hE1)
            $display("BLEED_RED neighbor=0 cell=3 value=%02h baseline=%02h", regcell(0,3), 8'hC5);

        // 探针二：零档开帧后切到二档，继续灌值 0xE2
        park(0);
        bleed(0, 2, 8'hE2);
        $display("BLEED_CASE from=0 via=2 inject=E2 mode0_da=%02h mode2_da=%02h",
            regcell(0,3), regcell(2,3));
        if (regcell(2,3) === 8'hE2) begin
            $display("BLEED_RED neighbor=2 cell=3 value=%02h baseline=%02h", regcell(2,3), 8'h42);
        end else begin
            $display("BLEED_GREEN neighbor=2 cell=3 value=%02h baseline=%02h", regcell(2,3), 8'h42);
        end

        // 收口：身份版本须原样
        $display("BLEED_ID mode0=%02h mode1=%02h mode2=%02h mode3=%02h ver0=%02h",
            regcell(0,0), regcell(1,0), regcell(2,0), regcell(3,0), regcell(0,7));
        $display("BLEED_END");
        $finish;
    end
endmodule
