`timescale 1ns/1ps
// 多档装帧试炼台（片从）
//   ROW         : 每拍节拍表（后端解析成“节拍卷”）
//   MODE_PICK   : 当前档切换落点
//   MODE_SNAP   : 每档寄存墙快照
//   ID_PROBE / VER_PROBE / DATA_READ / MULTI_WRITE : 读写试炼
//   PATH / WALL / BACK0 : 路径甲(0-1-0)与路径乙(0-2-0)隔离判据
//   RED_STATE / GREEN_STATE : 切档串改邻档的红态与隔离绿态
//   ISO / ISO_DELTA / CHECK : 隔离与核对结果
//   NEG_*       : 负例（邻档被人为改动必须能被检出，不得仍报隔离）
//   TICK_CONSIST: 墙面册值与当前档同拍一致
//   FINAL current_mode=... : 收口档位
// plusargs: MODE=<最终停靠档> NEG=<1 注入邻档扰动做负例>
module tb_spi_slave;
    reg clk = 0;
    reg rst_n = 0;
    reg [1:0] mode_sel = 0;
    reg cs_n = 1;
    reg sclk = 0;
    reg mosi = 0;
    wire miso;
    wire busy;
    wire [7:0] reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver;

    always #5 clk = ~clk; // 100MHz 系统钟

    spi_slave_top dut (
        .clk(clk), .rst_n(rst_n), .mode_sel(mode_sel),
        .cs_n(cs_n), .sclk(sclk), .mosi(mosi), .miso(miso), .busy(busy),
        .reg_id(reg_id), .reg_status(reg_status), .reg_ctrl(reg_ctrl), .reg_data(reg_data),
        .reg_count(reg_count), .reg_flags(reg_flags), .reg_shadow(reg_shadow), .reg_ver(reg_ver)
    );

    integer cycle;
    integer fail;
    integer tick_mism;
    integer i;
    reg [7:0] rx;

    localparam [7:0] ID_VAL  = 8'hA5;
    localparam [7:0] VER_VAL = 8'h31;

    // ---------------- 取档（直接读某档实例寄存格，不受当前档选择影响） ----------------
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

    // ---------------- 节拍 ----------------
    // 同拍一致性：当前档的对外输出必须等于该档寄存格；节拍表“时序档”列同轮一致
    task same_tick_check;
        begin
            if (reg_id !== regcell(mode_sel, 0)) tick_mism = tick_mism + 1;
            if (reg_status !== regcell(mode_sel, 1)) tick_mism = tick_mism + 1;
            if (reg_ctrl !== regcell(mode_sel, 2)) tick_mism = tick_mism + 1;
            if (reg_data !== regcell(mode_sel, 3)) tick_mism = tick_mism + 1;
            if (reg_count !== regcell(mode_sel, 4)) tick_mism = tick_mism + 1;
            if (reg_flags !== regcell(mode_sel, 5)) tick_mism = tick_mism + 1;
            if (reg_shadow !== regcell(mode_sel, 6)) tick_mism = tick_mism + 1;
            if (reg_ver !== regcell(mode_sel, 7)) tick_mism = tick_mism + 1;
        end
    endtask

    task sys_tick;
        begin
            @(posedge clk);
            #1;
            cycle = cycle + 1;
            same_tick_check;
            $display("ROW %0d mode=%0d cs=%0d sclk=%0d mosi=%0d miso=%0d busy=%0d id=%02h st=%02h ct=%02h da=%02h cn=%02h fl=%02h sh=%02h ve=%02h",
                cycle, mode_sel, cs_n, sclk, mosi, miso, busy,
                reg_id, reg_status, reg_ctrl, reg_data, reg_count, reg_flags, reg_shadow, reg_ver);
        end
    endtask

    // ---------------- 档位停靠与驱动 ----------------
    task park;
        input integer m;
        begin
            cs_n = 1;
            mosi = 0;
            sclk = (m >= 2) ? 1'b1 : 1'b0;
            mode_sel = m[1:0];
            repeat (6) sys_tick;
            $display("MODE_PICK mode=%0d", m);
        end
    endtask

    // 按当前 mode_sel 的 CPOL/CPHA 发一个字节
    task spi_byte_cur;
        input [7:0] din;
        output [7:0] dout;
        integer b;
        reg cpol;
        reg sr;
        begin
            cpol = (mode_sel >= 2'd2);
            sr = (mode_sel == 2'd0 || mode_sel == 2'd3);
            dout = 8'h00;
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = din[b];
                if (cpol == 1'b0) begin
                    if (sr) begin
                        repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick;
                        dout = {dout[6:0], miso}; sclk = 0; repeat (2) sys_tick;
                    end else begin
                        sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                        dout = {dout[6:0], miso};
                    end
                end else begin
                    if (sr) begin
                        repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                        sclk = 1; repeat (2) sys_tick; dout = {dout[6:0], miso};
                    end else begin
                        repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                        dout = {dout[6:0], miso}; sclk = 1; repeat (2) sys_tick;
                    end
                end
            end
        end
    endtask

    task bus_write;
        input integer m;
        input [6:0] a;
        input [7:0] v;
        reg [7:0] dummy;
        begin
            park(m);
            cs_n = 0;
            repeat (4) sys_tick;
            spi_byte_cur({1'b1, a}, dummy);
            spi_byte_cur(v, dummy);
            cs_n = 1;
            sclk = (m >= 2) ? 1'b1 : 1'b0;
            mosi = 0;
            repeat (6) sys_tick;
        end
    endtask

    task bus_read;
        input integer m;
        input [6:0] a;
        output [7:0] v;
        reg [7:0] dummy;
        begin
            park(m);
            cs_n = 0;
            repeat (4) sys_tick;
            spi_byte_cur({1'b0, a}, dummy);
            spi_byte_cur(8'h00, v);
            cs_n = 1;
            sclk = (m >= 2) ? 1'b1 : 1'b0;
            mosi = 0;
            repeat (6) sys_tick;
        end
    endtask

    // ---------------- 判据与快照 ----------------
    task check;
        input [255:0] name;
        input ok;
        begin
            if (!ok) begin
                fail = fail + 1;
                $display("CHECK name=%0s result=FAIL", name);
            end else begin
                $display("CHECK name=%0s result=PASS", name);
            end
        end
    endtask

    reg [7:0] snap_before [0:3][0:7];
    reg [7:0] snap_after  [0:3][0:7];

    task take_snap;
        integer m;
        integer a;
        begin
            for (m = 0; m < 4; m = m + 1)
                for (a = 0; a < 8; a = a + 1)
                    snap_before[m][a] = regcell(m, a);
        end
    endtask

    task mode_snap;
        input integer m;
        begin
            $display("MODE_SNAP mode=%0d id=%02h st=%02h ct=%02h da=%02h cn=%02h fl=%02h sh=%02h ve=%02h",
                m, regcell(m,0), regcell(m,1), regcell(m,2), regcell(m,3),
                regcell(m,4), regcell(m,5), regcell(m,6), regcell(m,7));
        end
    endtask

    task snap_all;
        begin
            mode_snap(0); mode_snap(1); mode_snap(2); mode_snap(3);
        end
    endtask

    // 单笔交易隔离核对：除 owner 外其余三档全格不得变动
    task iso_after_write;
        input [255:0] name;
        input integer owner;
        integer m;
        integer a;
        reg changed;
        begin
            changed = 1'b0;
            for (m = 0; m < 4; m = m + 1) begin
                if (m != owner) begin
                    for (a = 0; a < 8; a = a + 1) begin
                        if (regcell(m, a) !== snap_before[m][a]) begin
                            changed = 1'b1;
                            $display("ISO_DELTA name=%0s owner=%0d neighbor=%0d cell=%0d before=%02h after=%02h",
                                name, owner, m, a, snap_before[m][a], regcell(m, a));
                        end
                    end
                end
            end
            if (!changed)
                $display("ISO name=%0s owner=%0d neighbor=all result=PASS", name, owner);
            else begin
                fail = fail + 1;
                $display("ISO name=%0s owner=%0d neighbor=all result=FAIL", name, owner);
            end
        end
    endtask

    // 写一笔并即时核对邻档隔离
    task iso_write;
        input [255:0] name;
        input integer m;
        input [6:0] a;
        input [7:0] v;
        begin
            take_snap;
            bus_write(m, a, v);
            iso_after_write(name, m);
        end
    endtask

    // 路径核验：切入档写独特值 → 回零档读验 → 进邻档读验
    task path_check;
        input [255:0] name;
        input integer via;        // 切入档
        input [7:0]  uniq_val;      // 切入档写独特值
        input integer neighbor;   // 邻档
        integer keep0;
        integer keepN;
        reg [7:0] got;
        reg ok_all;
        begin
            keep0 = regcell(0, 3);
            keepN = regcell(neighbor, 3);
            // 切入档写独特数据
            iso_write("switch_enter_write", via, 7'h03, uniq_val);
            $display("PATH name=%0s stage=enter mode=%0d write=%02h mode_da=%02h", name, via, uniq_val, regcell(via,3));
            // 切回零档前：零档数据格不得被切入档写入改花
            $display("PATH name=%0s stage=check0 mode0_da=%02h keep=%02h", name, regcell(0,3), keep0[7:0]);
            if (regcell(0, 3) !== keep0[7:0]) begin
                $display("RED_STATE path=%0s owner=0 neighbor=%0d cell=3 before=%02h after=%02h",
                    name, via, keep0[7:0], regcell(0,3));
            end
            // 切回零档读验
            bus_read(0, 7'h03, got);
            $display("PATH name=%0s stage=back0 read=%02h want=%02h", name, got, keep0[7:0]);
            bus_read(0, 7'h00, got);
            $display("PATH name=%0s stage=back0 id=%02h want=%02h", name, got, ID_VAL);
            // 进邻档读验
            bus_read(neighbor, 7'h03, got);
            $display("PATH name=%0s stage=neighbor mode=%0d read=%02h want=%02h", name, neighbor, got, keepN[7:0]);
            $display("WALL name=%0s mode=%0d da=%02h must_not_be=%02h", name, neighbor, regcell(neighbor,3), uniq_val);
            ok_all = 1'b1;
            if (regcell(via, 3) !== uniq_val) ok_all = 1'b0;
            if (regcell(0, 3) !== keep0[7:0]) ok_all = 1'b0;
            if (regcell(neighbor, 3) !== keepN[7:0]) ok_all = 1'b0;
            if (regcell(neighbor, 3) === uniq_val) ok_all = 1'b0;
            check(name, ok_all);
        end
    endtask

    // 红态探针：本档开帧后、未发任何比特即切到邻档，仍按本档节拍灌完整“写命令+数据”。
    // 正确实现里邻档未武装、必须等片选释放才可开新帧，故邻档不被改写；
    // 若邻档数据格被写入，即切档串改邻档。
    task bleed_probe;
        input integer from_m;
        input integer via_m;
        input [7:0] value;
        output corrupted;
        input [255:0] name;
        integer b;
        reg [7:0] cmd;
        begin
            take_snap;
            park(from_m);
            cs_n = 0;
            repeat (4) sys_tick;
            // 半途切档，片选保持选中，且时钟仍按 from_m 节拍
            mode_sel = via_m[1:0];
            repeat (2) sys_tick;
            cmd = 8'h83;
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = cmd[b];
                if (from_m < 2) begin
                    repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
                end else begin
                    repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick; sclk = 1; repeat (2) sys_tick;
                end
            end
            for (b = 7; b >= 0; b = b - 1) begin
                mosi = value[b];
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

            corrupted = 1'b0;
            if (regcell(via_m, 3) !== snap_before[via_m][3]) begin
                corrupted = 1'b1;
                $display("RED_STATE path=%0s owner=%0d neighbor=%0d cell=3 before=%02h after=%02h",
                    name, from_m, via_m, snap_before[via_m][3], regcell(via_m, 3));
            end
            // 本档（切出档）数据格也不得被串改
            if (regcell(from_m, 3) !== snap_before[from_m][3]) begin
                corrupted = 1'b1;
                $display("RED_STATE path=%0s owner=%0d neighbor=%0d cell=3 before=%02h after=%02h",
                    name, via_m, from_m, snap_before[from_m][3], regcell(from_m, 3));
            end
            if (!corrupted)
                $display("GREEN_STATE path=%0s owner=%0d neighbor=%0d result=ISOLATED", name, from_m, via_m);
        end
    endtask

    integer m;
    integer n;
    reg corrupted;
    reg [7:0] v;
    reg [7:0] w;
    integer neg_en;
    integer final_mode;
    integer keep0;
    integer keep2;
    integer keep1;
    reg [7:0] got;

    initial begin
        cycle = 0;
        fail = 0;
        tick_mism = 0;
        neg_en = 0;
        final_mode = 0;
        if ($value$plusargs("NEG=%d", neg_en) == 0) neg_en = 0;
        if ($value$plusargs("MODE=%d", final_mode) == 0) final_mode = 0;
        $display("BEGIN spislave tb neg=%0d mode_target=%0d", neg_en, final_mode);
        mode_sel = 0;
        cs_n = 1;
        sclk = 0;
        mosi = 0;
        rst_n = 0;
        repeat (5) sys_tick;
        rst_n = 1;
        repeat (4) sys_tick;

        // ---- 1) 四档身份与版本抽测 ----
        for (m = 0; m < 4; m = m + 1) begin
            bus_read(m, 7'h00, v);
            $display("ID_PROBE mode=%0d got=%02h want=%02h", m, v, ID_VAL);
            if (v !== ID_VAL) begin $display("FAIL id probe mode=%0d got=%02h", m, v); fail = fail + 1; end
            bus_read(m, 7'h07, w);
            $display("VER_PROBE mode=%0d got=%02h want=%02h", m, w, VER_VAL);
            if (w !== VER_VAL) begin $display("FAIL ver probe mode=%0d got=%02h", m, w); fail = fail + 1; end
        end
        check("id_probe_all", (regcell(0,0) === ID_VAL) && (regcell(1,0) === ID_VAL) &&
                            (regcell(2,0) === ID_VAL) && (regcell(3,0) === ID_VAL));

        // ---- 2) 各档写独特值并读回 ----
        iso_write("wr_rd_mode0", 0, 7'h03, 8'h40);
        iso_write("wr_rd_mode1", 1, 7'h03, 8'h41);
        iso_write("wr_rd_mode2", 2, 7'h03, 8'h42);
        iso_write("wr_rd_mode3", 3, 7'h03, 8'h43);
        for (m = 0; m < 4; m = m + 1) begin
            bus_read(m, 7'h03, v);
            $display("DATA_READ mode=%0d got=%02h want=%02h", m, v, 8'h40 + m[7:0]);
            if (v !== (8'h40 + m[7:0])) begin $display("FAIL data read mode=%0d got=%02h", m, v); fail = fail + 1; end
        end
        check("data_readback", (regcell(0,3) === 8'h40) && (regcell(1,3) === 8'h41) &&
                        (regcell(2,3) === 8'h42) && (regcell(3,3) === 8'h43));
        snap_all;

        // ---- 3) 路径甲：零→一→零，再进邻档（二档）读验 ----
        path_check("path_a_iso", 1, 8'h1A, 2);
        // 切回零档后，一档写入不得出现在零档数据格（数据格仍以独特值自检）
        $display("BACK0 name=甲 mode0_da=%02h must_not_be=%02h", regcell(0,3), 8'h1A);
        check("back0_no_mode1", regcell(0,3) !== 8'h1A);

        // ---- 4) 路径乙：零→二→零，再进邻档（一档）读验；二档独特值不得进一档墙面 ----
        path_check("path_b_iso", 2, 8'hD3, 1);
        $display("BACK0 name=乙 mode1_da=%02h must_not_be=%02h", regcell(1,3), 8'hD3);
        check("mode2_not_on_mode1_wall", regcell(1,3) !== 8'hD3);
        check("back0_no_mode2", regcell(0,3) !== 8'hD3);

        // ---- 5) 切档红态探针：交易半途切档（零→一、零→二）----
        iso_write("pre_red_guard", 0, 7'h03, 8'hC5);
        bleed_probe(0, 1, 8'hE1, corrupted, "bleed_0to1");
        check("mid_switch_0to1", corrupted == 1'b0);
        if (regcell(0,3) !== 8'hC5) begin
            // 若本档被串改，恢复以便后续判据
            bus_write(0, 7'h03, 8'hC5);
        end
        bleed_probe(0, 2, 8'hE2, corrupted, "bleed_0to2");
        check("mid_switch_0to2", corrupted == 1'b0);
        if (regcell(0,3) !== 8'hC5) bus_write(0, 7'h03, 8'hC5);

        // ---- 6) 连续两笔写 ----
        take_snap;
        bus_write(0, 7'h02, 8'h22);
        bus_write(0, 7'h03, 8'h33);
        iso_after_write("multi_write_iso", 0);
        bus_read(0, 7'h02, v);
        bus_read(0, 7'h03, w);
        $display("MULTI_WRITE ct=%02h da=%02h read_ct=%02h read_da=%02h result=%0s",
            regcell(0,2), regcell(0,3), v, w,
            (v === 8'h22 && w === 8'h33) ? "PASS" : "FAIL");
        check("multi_write", (v === 8'h22) && (w === 8'h33));

        // ---- 6.5) 禁写身份 + 半截抬片选 ----
        iso_write("id_write_attempt", 0, 7'h00, 8'hFF);
        $display("ID_WRITE_PROTECT id0=%02h flags0=%02h", regcell(0,0), regcell(0,5));
        check("id_write_protected", (regcell(0,0) === ID_VAL) && ((regcell(0,5) & 8'h02) != 0));
        // 半截抬片选：开帧中途释放片选须记标志
        take_snap;
        park(0);
        cs_n = 0;
        repeat (4) sys_tick;
        mosi = 1; sclk = 1; repeat (2) sys_tick; sclk = 0; repeat (2) sys_tick;
        cs_n = 1; sclk = 0; mosi = 0; repeat (8) sys_tick;
        iso_after_write("mid_abort_iso", 0);
        $display("MID_ABORT flags0=%02h", regcell(0,5));
        check("mid_abort_flag", (regcell(0,5) & 8'h01) != 0);

        // ---- 7) 负例：人为改邻档后，隔离判据必须报不隔离（不得仍报隔离）----
        if (neg_en != 0) begin
            take_snap;
            bus_write(0, 7'h03, 8'h66);
            dut.u1.regs[3] = 8'h6E;
            $display("NEG_INJECT neighbor=1 cell=3 value=6E");
            begin : neg_scan
                integer mm;
                integer aa;
                reg seen;
                seen = 1'b0;
                for (mm = 0; mm < 4; mm = mm + 1)
                    if (mm != 0)
                        for (aa = 0; aa < 8; aa = aa + 1)
                            if (regcell(mm, aa) !== snap_before[mm][aa]) seen = 1'b1;
                if (seen) $display("NEG_RESULT result=DETECTED");
                else begin
                    $display("NEG_RESULT result=MISSED");
                    $display("FAIL negative control missed neighbor change");
                    fail = fail + 1;
                end
            end
            // 还原，确认绿态恢复
            dut.u1.regs[3] = snap_before[1][3];
            take_snap;
            bus_write(0, 7'h03, 8'h77);
            iso_after_write("neg_restore_iso", 0);
            bus_write(0, 7'h03, 8'h33);
        end

        // ---- 8) 收口：身份、版本、忙灯、同拍一致 ----
        if (busy !== 1'b0) begin $display("FAIL busy stuck"); fail = fail + 1; end
        for (m = 0; m < 4; m = m + 1) begin
            if (regcell(m, 0) !== ID_VAL) begin $display("FAIL id keep mode=%0d got=%02h", m, regcell(m,0)); fail = fail + 1; end
            if (regcell(m, 7) !== VER_VAL) begin $display("FAIL ver keep mode=%0d got=%02h", m, regcell(m,7)); fail = fail + 1; end
        end
        check("keep_id_ver", (regcell(0,0) === ID_VAL) && (regcell(1,0) === ID_VAL) &&
                            (regcell(2,0) === ID_VAL) && (regcell(3,0) === ID_VAL) &&
                            (regcell(0,7) === VER_VAL) && (regcell(3,7) === VER_VAL));

        // ---- 9) 停靠到目标档并出收口快照 ----
        park(final_mode);
        snap_all;
        $display("TICK_CONSIST mismatches=%0d", tick_mism);
        $display("FINAL current_mode=%0d", mode_sel);
        if (tick_mism != 0) begin $display("FAIL tick consistency mismatches=%0d", tick_mism); fail = fail + 1; end

        if (fail == 0)
            $display("PASS all");
        else
            $display("FAIL count=%0d", fail);
        $finish;
    end
endmodule
