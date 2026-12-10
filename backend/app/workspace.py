# -*- coding: utf-8 -*-
"""跑 iverilog 仿真与 yosys 综合；解析节拍表、各档墙面、隔离红绿证据与轮次计数。"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import DRILLS, INSTANCES, REGISTERS

MODE_NAMES = {0: "零档", 1: "一档", 2: "二档", 3: "三档"}
MODE_CODES = {0: "M00", 1: "M01", 2: "M10", 3: "M11"}


@dataclass
class RunStats:
    sim_count: int = 0
    synth_count: int = 0
    drill_count: int = 0
    isolation_count: int = 0
    process_faults: int = 0
    last_sim_ms: float = 0.0
    last_synth_ms: float = 0.0
    history: list[dict[str, Any]] = field(default_factory=list)


class SpiWorkspace:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.rtl = self.root / "rtl"
        self.tb = self.root / "tb"
        self.legacy = self.tb / "legacy"
        self.synth_dir = self.root / "synth"
        self.stats = RunStats()
        self._last_sim: dict[str, Any] | None = None
        self._last_synth: dict[str, Any] | None = None
        self._last_isolation: dict[str, Any] | None = None
        self._last_walk: dict[str, Any] | None = None
        self._last_export: dict[str, Any] | None = None
        self.current_mode: int = 0
        self.round_id: int = 0
        self.round_open: bool = False
        self.round_start_counts: dict[str, int] | None = None
        self.round_isolation_evidence: list[dict[str, Any]] = []
        self._drill_trace: list[dict[str, Any]] = []
        self._iverilog = shutil.which("iverilog")
        self._vvp = shutil.which("vvp")
        self._yosys = shutil.which("yosys")
        self._ivl_dir = os.environ.get("iverilog库目录") or os.environ.get("IVERILOG_LIB_DIR")

    # ---------------- 公共视图 ----------------
    def catalog_view(self) -> dict[str, Any]:
        return {
            "实例": INSTANCES,
            "寄存器": REGISTERS,
            "当前档": self.current_mode,
            "当前档名": MODE_NAMES[self.current_mode],
            "当前档编号": MODE_CODES[self.current_mode],
            "轮次": self.round_id,
            "说明": "四套时序档与八格寄存器册可供试炼。同一时刻只按当前档寄存器册读写。",
        }

    def tool_status(self) -> dict[str, Any]:
        return {
            "仿真器": bool(self._iverilog and self._vvp),
            "综合器": bool(self._yosys),
            "说明": "缺工具时门闩记为未过，须在容器内安装工具链。",
        }

    def status_view(self) -> dict[str, Any]:
        tools = self.tool_status()
        delta = self._round_delta()
        return {
            "仿真次数": self.stats.sim_count,
            "综合次数": self.stats.synth_count,
            "试炼次数": self.stats.drill_count,
            "隔离次数": self.stats.isolation_count,
            "进程异常": self.stats.process_faults,
            "实例数": len(INSTANCES),
            "仿真器就绪": tools["仿真器"],
            "综合器就绪": tools["综合器"],
            "当前档": self.current_mode,
            "当前档名": MODE_NAMES[self.current_mode],
            "轮次": self.round_id,
            "本轮进行中": self.round_open,
            "本轮开始计数": self.round_start_counts or {},
            "本轮计数增量": delta,
            "本轮隔离结论": self._round_isolation_conclusion(),
            "说明": "片从观测台运行中。片册、线态、寄存墙、隔离红绿与综合闸均可查看。",
        }

    # ---------------- 轮次 ----------------
    def _round_delta(self) -> dict[str, int]:
        if not self.round_start_counts:
            return {"仿真": 0, "综合": 0, "试炼": 0}
        return {
            "仿真": self.stats.sim_count - int(self.round_start_counts.get("仿真", 0)),
            "综合": self.stats.synth_count - int(self.round_start_counts.get("综合", 0)),
            "试炼": self.stats.drill_count - int(self.round_start_counts.get("试炼", 0)),
        }

    def round_begin(self) -> dict[str, Any]:
        if self.round_open:
            # 上一轮未收口则直接结算，再开新轮
            self.round_end()
        self.round_id += 1
        self.round_open = True
        self.round_start_counts = {
            "仿真": self.stats.sim_count,
            "综合": self.stats.synth_count,
            "试炼": self.stats.drill_count,
        }
        self.round_isolation_evidence = []
        self._drill_trace = []
        self._last_isolation = None
        self._last_walk = None
        self._last_export = None
        self.stats.history.append(
            {"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "开轮", "轮次": self.round_id}
        )
        return {
            "轮次": self.round_id,
            "当前档": self.current_mode,
            "开始计数": dict(self.round_start_counts),
        }

    def round_end(self) -> dict[str, Any]:
        if not self.round_open:
            delta = self._round_delta()
            return {
                "轮次": self.round_id,
                "已收口": False,
                "本轮进行中": False,
                "计数增量": delta,
                "计数全增": all(v > 0 for v in delta.values()),
                "说明": "当前没有进行中的轮次",
            }
        delta = self._round_delta()
        counts_up = all(v > 0 for v in delta.values())
        isolation = self._round_isolation_conclusion()
        sim = self._last_sim if (self._last_sim or {}).get("轮次") == self.round_id else None
        synth = self._last_synth if (self._last_synth or {}).get("轮次") == self.round_id else None
        same_round = bool(sim) and bool(synth) and sim.get("当前档") == self.current_mode
        self.round_open = False
        out = {
            "轮次": self.round_id,
            "已收口": True,
            "本轮进行中": False,
            "当前档": self.current_mode,
            "计数增量": delta,
            "计数全增": counts_up,
            "仿真本轮回": bool(sim),
            "综合本轮回": bool(synth),
            "同轮一致": same_round,
            "隔离结论": isolation,
            "说明": "本轮收口：仿真、综合、试炼次数须较开轮时全部增加。",
            "结尾计数": {
                "仿真": self.stats.sim_count,
                "综合": self.stats.synth_count,
                "试炼": self.stats.drill_count,
            },
        }
        # 收口后归档，避免下一轮拿旧综合冒充
        out["归档仿真轮次"] = (sim or {}).get("轮次")
        out["归档综合轮次"] = (synth or {}).get("轮次")
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "收轮",
                "轮次": self.round_id,
                "计数全增": counts_up,
            }
        )
        return out

    def _round_isolation_conclusion(self) -> dict[str, Any]:
        red = [e for e in self.round_isolation_evidence if e.get("类型") == "红态"]
        green = [e for e in self.round_isolation_evidence if e.get("类型") == "绿态"]
        neg = [e for e in self.round_isolation_evidence if e.get("类型") == "负例"]
        red_first = bool(red) and bool(green) and red[0].get("序号", 99) < green[0].get("序号", 99)
        neg_ok = bool(neg) and neg[-1].get("判定") == "DETECTED"
        return {
            "红态条数": len(red),
            "绿态条数": len(green),
            "负例": neg[-1].get("判定") if neg else "未跑",
            "红先于绿": red_first,
            "结论": "隔离成立" if (red_first and bool(green)) else "尚未成立",
            "负例通过": neg_ok,
        }

    # ---------------- 仿真 ----------------
    def _parse_rows(self, log: str) -> list[dict[str, Any]]:
        rows = []
        pat = re.compile(
            r"ROW\s+(\d+)\s+mode=(\d+)\s+cs=(\d+)\s+sclk=(\d+)\s+mosi=(\d+)\s+miso=(\d+)\s+busy=(\d+)\s+"
            r"id=([0-9a-fA-F]+)\s+st=([0-9a-fA-F]+)\s+ct=([0-9a-fA-F]+)\s+da=([0-9a-fA-F]+)\s+"
            r"cn=([0-9a-fA-F]+)\s+fl=([0-9a-fA-F]+)\s+sh=([0-9a-fA-F]+)\s+ve=([0-9a-fA-F]+)"
        )
        for m in pat.finditer(log):
            rows.append(
                {
                    "节拍": int(m.group(1)),
                    "时序档": int(m.group(2)),
                    "片选": "释放" if m.group(3) == "1" else "选中",
                    "时钟": m.group(4),
                    "串入": m.group(5),
                    "串出": m.group(6),
                    "忙": "是" if m.group(7) == "1" else "否",
                    "身份": m.group(8).upper(),
                    "状态": m.group(9).upper(),
                    "控制": m.group(10).upper(),
                    "数据": m.group(11).upper(),
                    "计数": m.group(12).upper(),
                    "标志": m.group(13).upper(),
                    "影子": m.group(14).upper(),
                    "版本": m.group(15).upper(),
                }
            )
        return rows

    def _parse_snaps(self, log: str) -> list[dict[str, Any]]:
        snaps = []
        pat = re.compile(
            r"MODE_SNAP\s+mode=(\d+)\s+id=([0-9a-fA-F]+)\s+st=([0-9a-fA-F]+)\s+ct=([0-9a-fA-F]+)\s+"
            r"da=([0-9a-fA-F]+)\s+cn=([0-9a-fA-F]+)\s+fl=([0-9a-fA-F]+)\s+sh=([0-9a-fA-F]+)\s+ve=([0-9a-fA-F]+)"
        )
        for m in pat.finditer(log):
            snaps.append(
                {
                    "档": int(m.group(1)),
                    "档名": MODE_NAMES[int(m.group(1))],
                    "身份": m.group(2).upper(),
                    "状态": m.group(3).upper(),
                    "控制": m.group(4).upper(),
                    "数据": m.group(5).upper(),
                    "计数": m.group(6).upper(),
                    "标志": m.group(7).upper(),
                    "影子": m.group(8).upper(),
                    "版本": m.group(9).upper(),
                }
            )
        # 同一轮内会被多次快照同一档，末值才是当下墙面
        by_mode: dict[int, dict[str, Any]] = {}
        for s in snaps:
            by_mode[s["档"]] = s
        return [by_mode[k] for k in sorted(by_mode)]

    def _parse_evidence(self, log: str) -> dict[str, Any]:
        checks = []
        for m in re.finditer(r"CHECK\s+name=(.*?)\s+result=(PASS|FAIL)", log):
            checks.append({"名称": m.group(1).strip(), "结果": m.group(2)})
        iso = []
        for m in re.finditer(
            r"ISO\s+name=(.*?)\s+owner=(\d+)\s+neighbor=([a-z0-9]+)\s+result=(PASS|FAIL)", log
        ):
            iso.append(
                {
                    "名称": m.group(1).strip(),
                    "所属档": int(m.group(2)),
                    "邻档": m.group(3),
                    "结果": m.group(4),
                }
            )
        iso_delta = []
        for m in re.finditer(
            r"ISO_DELTA\s+name=(.*?)\s+owner=(\d+)\s+neighbor=(\d+)\s+cell=(\d+)\s+before=([0-9A-Fa-f]+)\s+after=([0-9A-Fa-f]+)",
            log,
        ):
            iso_delta.append(
                {
                    "名称": m.group(1).strip(),
                    "所属档": int(m.group(2)),
                    "邻档": int(m.group(3)),
                    "格": int(m.group(4)),
                    "切前": m.group(5).upper(),
                    "切后": m.group(6).upper(),
                }
            )
        red = []
        for m in re.finditer(
            r"RED_STATE\s+path=(.*?)\s+owner=(\d+)\s+neighbor=(\d+)\s+cell=(\d+)\s+before=([0-9A-Fa-f]+)\s+after=([0-9A-Fa-f]+)",
            log,
        ):
            red.append(
                {
                    "路径": m.group(1).strip(),
                    "属主": int(m.group(2)),
                    "邻档": int(m.group(3)),
                    "格": int(m.group(4)),
                    "切前": m.group(5).upper(),
                    "切后": m.group(6).upper(),
                }
            )
        green = []
        for m in re.finditer(r"GREEN_STATE\s+path=(.*?)\s+owner=(\d+)\s+neighbor=(\d+)\s+result=ISOLATED", log):
            green.append({"路径": m.group(1).strip(), "属主": int(m.group(2)), "邻档": int(m.group(3))})
        ids = []
        for m in re.finditer(r"ID_PROBE\s+mode=(\d+)\s+got=([0-9a-fA-F]+)\s+want=([0-9a-fA-F]+)", log):
            ids.append({"档": int(m.group(1)), "读回": m.group(2).upper(), "期望": m.group(3).upper()})
        vers = []
        for m in re.finditer(r"VER_PROBE\s+mode=(\d+)\s+got=([0-9a-fA-F]+)\s+want=([0-9a-fA-F]+)", log):
            vers.append({"档": int(m.group(1)), "读回": m.group(2).upper(), "期望": m.group(3).upper()})
        data_reads = []
        for m in re.finditer(r"DATA_READ\s+mode=(\d+)\s+got=([0-9a-fA-F]+)\s+want=([0-9a-fA-F]+)", log):
            data_reads.append({"档": int(m.group(1)), "读回": m.group(2).upper(), "期望": m.group(3).upper()})
        multi = None
        m = re.search(
            r"MULTI_WRITE\s+ct=([0-9a-fA-F]+)\s+da=([0-9a-fA-F]+)\s+read_ct=([0-9a-fA-F]+)\s+read_da=([0-9a-fA-F]+)\s+result=([A-Z]+)",
            log,
        )
        if m:
            multi = {
                "控制": m.group(1).upper(),
                "数据": m.group(2).upper(),
                "读回控制": m.group(3).upper(),
                "读回数据": m.group(4).upper(),
                "结果": m.group(5),
            }
        neg = None
        m = re.search(r"NEG_RESULT\s+result=(DETECTED|MISSED)", log)
        if m:
            neg = m.group(1)
        tm = re.search(r"TICK_CONSIST\s+mismatches=(\d+)", log)
        tick_mism = int(tm.group(1)) if tm else -1
        fm = re.search(r"FINAL\s+current_mode=(\d+)", log)
        final_mode = int(fm.group(1)) if fm else -1
        pick = [int(x) for x in re.findall(r"MODE_PICK\s+mode=(\d+)", log)]
        return {
            "核对": checks,
            "隔离": iso,
            "隔离差": iso_delta,
            "红态": red,
            "绿态": green,
            "身份抽测": ids,
            "版本抽测": vers,
            "数据读回": data_reads,
            "连续两笔": multi,
            "禁写标志": bool(re.search(r"ID_WRITE_PROTECT\s+id0=[0-9A-Fa-f]+\s+flags0=[0-9A-Fa-f]+", log)),
            "半截标志": bool(re.search(r"MID_ABORT\s+flags0=[0-9A-Fa-f]+", log)),
            "负例": neg,
            "节拍一致": tick_mism == 0,
            "节拍不一致条数": tick_mism,
            "末档": final_mode,
            "切档序列": pick,
            "证据行": [
                ln
                for ln in log.splitlines()
                if re.match(r"(CHECK|ISO|ISO_DELTA|RED_STATE|GREEN_STATE|PATH|WALL|BACK0|MULTI_WRITE|NEG_|TICK_CONSIST|ID_PROBE|VER_PROBE|DATA_READ|ID_WRITE_PROTECT|MID_ABORT)", ln)
            ],
        }

    def _run_iverilog(self, sources: list[Path], plusargs: list[str]) -> tuple[str, float, str | None]:
        """编译并跑 vvp；返回 (日志, 耗时毫秒, 异常说明)。"""
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="spislave-sim-") as td:
            out_vvp = Path(td) / "tb.vvp"
            cmd_c = [self._iverilog, "-g2012"]
            if self._ivl_dir:
                cmd_c += ["-B", self._ivl_dir]
            cmd_c += ["-o", str(out_vvp)] + [str(s) for s in sources]
            try:
                c = subprocess.run(cmd_c, capture_output=True, text=True, timeout=120)
                if c.returncode != 0:
                    raise RuntimeError((c.stdout or "") + (c.stderr or ""))
                cmd_r = [self._vvp]
                if self._ivl_dir:
                    cmd_r += ["-M", self._ivl_dir]
                cmd_r += [str(out_vvp)] + plusargs
                r = subprocess.run(cmd_r, capture_output=True, text=True, timeout=120)
                log = (r.stdout or "") + (r.stderr or "")
                return log, (time.perf_counter() - t0) * 1000, None
            except Exception as ex:  # noqa: BLE001
                return "", (time.perf_counter() - t0) * 1000, str(ex)

    def run_sim(self, mode: int | None = None) -> dict[str, Any]:
        if mode is None:
            mode = self.current_mode
        t0 = time.perf_counter()
        mode = int(mode) & 3
        self.current_mode = mode
        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            self.stats.sim_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_sim_ms = ms
            out = self._sim_fail(f"未找到仿真器，无法跑波形对拍", ms, mode)
            out["轮次"] = self.round_id
            self._last_sim = out
            return out

        log, ms, err = self._run_iverilog(
            [self.rtl / "spi_slave.v", self.rtl / "spi_slave_top.v", self.tb / "tb_spi_slave.v"],
            [f"+MODE={mode}"],
        )
        if err:
            self.stats.process_faults += 1
            self.stats.sim_count += 1
            self.stats.last_sim_ms = ms
            out = self._sim_fail(f"仿真异常: {err}", ms, mode)
            out["轮次"] = self.round_id
            self._last_sim = out
            self.stats.history.append(
                {"时间": time.strftime("%Y-%m-%d %H:%M:%S"), "动作": "仿真", "结果": "未过", "轮次": self.round_id}
            )
            return out

        rows = self._parse_rows(log)
        snaps = self._parse_snaps(log)
        ev = self._parse_evidence(log)
        fail_n = 0
        mfail = re.search(r"FAIL\s+count=(\d+)", log)
        if mfail:
            fail_n = int(mfail.group(1))
        elif "PASS all" not in log:
            fail_n = max(1, len(re.findall(r"^FAIL", log, re.M)))
        last = rows[-1] if rows else None
        self.stats.last_sim_ms = ms
        self.stats.sim_count += 1

        # 档位一致：请求档 = 收口档 = 末行时序档列 = 墙面末档
        cur_snap = next((s for s in reversed(snaps) if s["档"] == mode), None)
        mode_ok = (
            ev["末档"] == mode
            and bool(rows)
            and last.get("时序档") == mode
            and bool(cur_snap)
        )
        wall_ok = bool(cur_snap) and bool(last) and (
            last["身份"] == cur_snap["身份"]
            and last["状态"] == cur_snap["状态"]
            and last["控制"] == cur_snap["控制"]
            and last["数据"] == cur_snap["数据"]
            and last["计数"] == cur_snap["计数"]
            and last["标志"] == cur_snap["标志"]
            and last["影子"] == cur_snap["影子"]
            and last["版本"] == cur_snap["版本"]
        )
        tick_ok = ev["节拍一致"] and wall_ok
        iso_ok = bool(ev["隔离"]) and all(i["结果"] == "PASS" for i in ev["隔离"])
        out = {
            "通过": fail_n == 0 and bool(rows) and mode_ok,
            "失败条数": fail_n,
            "耗时毫秒": round(ms, 2),
            "节拍": rows,
            "各档墙面": snaps,
            "墙面": cur_snap,
            "核对": ev["核对"],
            "隔离": ev["隔离"],
            "隔离差": ev["隔离差"],
            "红态": ev["红态"],
            "绿态": ev["绿态"],
            "身份抽测": ev["身份抽测"],
            "版本抽测": ev["版本抽测"],
            "数据读回": ev["数据读回"],
            "连续两笔": ev["连续两笔"],
            "禁写标志": ev["禁写标志"],
            "半截标志": ev["半截标志"],
            "负例": ev["负例"],
            "证据行": ev["证据行"],
            "切档序列": ev["切档序列"],
            "请求档": mode,
            "当前档": mode,
            "当前档名": MODE_NAMES[mode],
            "档位一致": mode_ok and tick_ok,
            "节拍一致": ev["节拍一致"],
            "墙面一致": wall_ok,
            "隔离成立": iso_ok,
            "轮次": self.round_id,
            "日志摘要": "仿真通过" if fail_n == 0 else f"仿真未过，失败 {fail_n} 条",
            "末态数据": last["数据"] if last else None,
            "末态身份": last["身份"] if last else None,
            "末态标志": last["标志"] if last else None,
            "末态忙": last["忙"] if last else None,
            "末态控制": last["控制"] if last else None,
            "末态计数": last["计数"] if last else None,
            "末态影子": last["影子"] if last else None,
            "末态版本": last["版本"] if last else None,
            "末态时序档": last["时序档"] if last else None,
        }
        self._last_sim = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "仿真",
                "轮次": self.round_id,
                "档": mode,
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if out["通过"] else "未过",
            }
        )
        return out

    def _sim_fail(self, why: str, ms: float, mode: int) -> dict[str, Any]:
        return {
            "通过": False,
            "失败条数": 1,
            "耗时毫秒": round(ms, 2),
            "节拍": [],
            "各档墙面": [],
            "墙面": None,
            "核对": [],
            "隔离": [],
            "隔离差": [],
            "红态": [],
            "绿态": [],
            "身份抽测": [],
            "版本抽测": [],
            "数据读回": [],
            "连续两笔": None,
            "禁写标志": False,
            "半截标志": False,
            "负例": None,
            "证据行": [],
            "切档序列": [],
            "请求档": mode,
            "当前档": self.current_mode,
            "当前档名": MODE_NAMES[self.current_mode],
            "档位一致": False,
            "节拍一致": False,
            "墙面一致": False,
            "隔离成立": False,
            "日志摘要": why,
            "末态数据": None,
            "末态身份": None,
            "末态标志": None,
            "末态忙": None,
        }

    def switch_mode(self, mode: int) -> dict[str, Any]:
        """切档必须伴随一次仿真；只改页面档名而不跑仿真视为未过。"""
        if not 0 <= int(mode) <= 3:
            raise ValueError(f"未知时序档 {mode}")
        prev = self.current_mode
        self.current_mode = int(mode)
        sim = self.run_sim(self.current_mode)
        ok = bool(sim.get("通过")) and sim.get("当前档") == self.current_mode and sim.get("档位一致")
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "切档",
                "轮次": self.round_id,
                "从": prev,
                "到": self.current_mode,
                "结果": "通过" if ok else "未过",
            }
        )
        return {
            "原档": prev,
            "当前档": self.current_mode,
            "当前档名": MODE_NAMES[self.current_mode],
            "切档即仿真": True,
            "仿真": {
                "通过": sim.get("通过"),
                "档位一致": sim.get("档位一致"),
                "节拍一致": sim.get("节拍一致"),
                "墙面一致": sim.get("墙面一致"),
                "耗时毫秒": sim.get("耗时毫秒"),
            },
            "隔离": sim.get("隔离"),
            "核对": sim.get("核对"),
            "墙面": sim.get("墙面"),
            "结果": "通过" if ok else "未过",
            "说明": "切档已同步跑仿真；未跑仿真的档名切换不予采信。",
            "轮次": self.round_id,
        }

    # ---------------- 综合 ----------------
    def run_synth(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        if not self._yosys:
            self.stats.process_faults += 1
            self.stats.synth_count += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            out = {
                "通过": False,
                "锁存告警": 1,
                "耗时毫秒": round(ms, 2),
                "说明": "未找到综合器，无法检查锁存",
                "轮次": self.round_id,
                "档": self.current_mode,
                "综合轮次": self.round_id,
            }
            self._last_synth = out
            return out

        script = f"""
read_verilog {self.rtl / 'spi_slave.v'} {self.rtl / 'spi_slave_top.v'}
hierarchy -check -top spi_slave_top
proc; opt
synth -top spi_slave_top
stat
"""
        try:
            r = subprocess.run(
                [self._yosys, "-Q", "-p", script],
                capture_output=True,
                text=True,
                timeout=180,
                cwd=str(self.root),
            )
            log = (r.stdout or "") + (r.stderr or "")
        except Exception as ex:  # noqa: BLE001
            self.stats.process_faults += 1
            ms = (time.perf_counter() - t0) * 1000
            self.stats.last_synth_ms = ms
            self.stats.synth_count += 1
            out = {
                "通过": False,
                "锁存告警": 1,
                "耗时毫秒": round(ms, 2),
                "说明": f"综合异常: {ex}",
                "轮次": self.round_id,
                "档": self.current_mode,
                "综合轮次": self.round_id,
            }
            self._last_synth = out
            return out

        latch_hits = len(re.findall(r"inferred latch", log, re.I))
        latch_hits += len(re.findall(r"\$_DLATCH", log))
        ms = (time.perf_counter() - t0) * 1000
        self.stats.last_synth_ms = ms
        self.stats.synth_count += 1
        ok = r.returncode == 0 and latch_hits == 0
        out = {
            "通过": ok,
            "锁存告警": latch_hits,
            "耗时毫秒": round(ms, 2),
            "说明": "综合无锁存告警" if ok else f"综合未过或出现锁存告警 {latch_hits}",
            "轮次": self.round_id,
            "档": self.current_mode,
            "综合轮次": self.round_id,
        }
        self._last_synth = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "综合",
                "轮次": self.round_id,
                "档": self.current_mode,
                "耗时毫秒": round(ms, 2),
                "结果": "通过" if ok else "未过",
            }
        )
        return out

    # ---------------- 视图 ----------------
    def _ensure_round_sim(self) -> dict[str, Any]:
        sim = self._last_sim
        if sim is None:
            sim = self.run_sim()
        return sim

    def line_view(self) -> dict[str, Any]:
        sim = self._ensure_round_sim()
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else {}
        return {
            "片选": last.get("片选"),
            "时钟": last.get("时钟"),
            "串入": last.get("串入"),
            "串出": last.get("串出"),
            "忙": sim.get("末态忙") or last.get("忙"),
            "当前档": sim.get("当前档"),
            "当前档名": sim.get("当前档名"),
            "末行时序档": last.get("时序档"),
            "档位一致": sim.get("档位一致"),
            "说明": "取最近一次仿真末态线电平；未跑过则先自动仿真。",
            "仿真通过": sim.get("通过"),
            "轮次": sim.get("轮次"),
        }

    def regs_view(self) -> dict[str, Any]:
        sim = self._ensure_round_sim()
        snap = sim.get("墙面") or {}
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else {}
        return {
            "身份": sim.get("末态身份"),
            "状态": last.get("状态"),
            "控制": sim.get("末态控制"),
            "数据": sim.get("末态数据"),
            "计数": sim.get("末态计数"),
            "标志": sim.get("末态标志"),
            "影子": sim.get("末态影子"),
            "版本": sim.get("末态版本"),
            "当前档": sim.get("当前档"),
            "当前档名": sim.get("当前档名"),
            "末行时序档": last.get("时序档"),
            "墙面同档": (last.get("时序档") == sim.get("当前档")),
            "档位一致": sim.get("档位一致"),
            "墙面": snap,
            "各档墙面": sim.get("各档墙面") or [],
            "册": REGISTERS,
            "仿真通过": sim.get("通过"),
            "说明": "取最近一次仿真末态寄存器，并核对墙面与节拍时序档列同档。",
            "轮次": sim.get("轮次"),
        }

    def wave_view(self) -> dict[str, Any]:
        sim = self._ensure_round_sim()
        rows = sim.get("节拍") or []
        last = rows[-1] if rows else {}
        modes = sorted({r["时序档"] for r in rows})
        return {
            "节拍": rows,
            "摘要": sim.get("日志摘要"),
            "通过": sim.get("通过"),
            "当前档": sim.get("当前档"),
            "当前档名": sim.get("当前档名"),
            "时序档列": modes,
            "末行时序档": last.get("时序档"),
            "档位一致": sim.get("档位一致"),
            "节拍一致": sim.get("节拍一致"),
            "轮次": sim.get("轮次"),
        }

    # ---------------- 隔离红绿 ----------------
    def run_isolation(self) -> dict[str, Any]:
        """先跑旧版（红态），再跑新版（绿态），最后负例控制；顺序与轮次留痕。"""
        t0 = time.perf_counter()
        evidence: list[dict[str, Any]] = []
        red_cases: list[dict[str, Any]] = []
        green_cases: list[dict[str, Any]] = []
        problems: list[str] = []

        if not (self._iverilog and self._vvp):
            self.stats.process_faults += 1
            out = {
                "红态": [],
                "绿态": [],
                "负例": "未跑",
                "顺序可辨": False,
                "结论": "隔离未成立",
                "说明": "未找到仿真器，无法留取红绿证据",
                "轮次": self.round_id,
            }
            self._last_isolation = out
            return out

        # 1) 红态：旧版 RTL + 探针
        log_r, ms_r, err_r = self._run_iverilog(
            [self.legacy / "spi_slave.v", self.legacy / "spi_slave_top.v", self.tb / "tb_bleed_probe.v"],
            ["+EXPECT=red"],
        )
        if err_r:
            problems.append(f"红态探针异常: {err_r}")
        else:
            for m in re.finditer(
                r"BLEED_RED\s+neighbor=(\d+)\s+cell=(\d+)\s+value=([0-9A-Fa-f]+)\s+baseline=([0-9A-Fa-f]+)", log_r
            ):
                red_cases.append(
                    {
                        "邻档": int(m.group(1)),
                        "格": int(m.group(2)),
                        "被写值": m.group(3).upper(),
                        "切前值": m.group(4).upper(),
                    }
                )
        if not red_cases and not err_r:
            problems.append("旧版未复现切档串改邻档，红态缺失")
        evidence.append(
            {
                "序号": len(evidence) + 1,
                "类型": "红态",
                "时机": "切档后写邻档（旧版）",
                "轮次": self.round_id,
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "耗时毫秒": round(ms_r, 2),
                "证据": red_cases,
                "判定": "RED" if red_cases else "缺失",
            }
        )

        # 2) 绿态：新版 RTL + 探针
        log_g, ms_g, err_g = self._run_iverilog(
            [self.rtl / "spi_slave.v", self.rtl / "spi_slave_top.v", self.tb / "tb_bleed_probe.v"],
            ["+EXPECT=green"],
        )
        if err_g:
            problems.append(f"绿态探针异常: {err_g}")
        else:
            for m in re.finditer(
                r"BLEED_GREEN\s+neighbor=(\d+)\s+cell=(\d+)\s+value=([0-9A-Fa-f]+)\s+baseline=([0-9A-Fa-f]+)", log_g
            ):
                green_cases.append(
                    {
                        "邻档": int(m.group(1)),
                        "格": int(m.group(2)),
                        "保持值": m.group(3).upper(),
                        "切前值": m.group(4).upper(),
                    }
                )
            if re.search(r"BLEED_RED", log_g):
                problems.append("新版仍出现红态，隔离未成立")
        if len(green_cases) < 2 and not err_g:
            problems.append("新版各档隔离绿态不足两条")
        evidence.append(
            {
                "序号": len(evidence) + 1,
                "类型": "绿态",
                "时机": "同激励下新版隔离",
                "轮次": self.round_id,
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "耗时毫秒": round(ms_g, 2),
                "证据": green_cases,
                "判定": "GREEN" if green_cases and not re.search(r"BLEED_RED", log_g) else "缺失",
            }
        )

        # 3) 负例：人为改邻档，须检出而非仍报隔离
        log_n, ms_n, err_n = self._run_iverilog(
            [self.rtl / "spi_slave.v", self.rtl / "spi_slave_top.v", self.tb / "tb_spi_slave.v"],
            ["+NEG=1", f"+MODE={self.current_mode}"],
        )
        if err_n:
            problems.append(f"负例探针异常: {err_n}")
            neg = "未跑"
        else:
            m = re.search(r"NEG_RESULT\s+result=(DETECTED|MISSED)", log_n)
            neg = m.group(1) if m else "未跑"
            if neg == "MISSED":
                problems.append("邻档被改仍报隔离，负例漏检")
        sim_neg = {"负例": neg, "耗时毫秒": round(ms_n, 2)}
        evidence.append(
            {
                "序号": len(evidence) + 1,
                "类型": "负例",
                "时机": "邻档被人为改动后的判据",
                "轮次": self.round_id,
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "耗时毫秒": round(ms_n, 2),
                "证据": sim_neg,
                "判定": neg if neg else "未跑",
            }
        )

        self.round_isolation_evidence = evidence
        self.stats.isolation_count += 1
        red_first = evidence[0]["判定"] == "RED" and evidence[1]["判定"] == "GREEN"
        ok = red_first and not problems and neg == "DETECTED"
        out = {
            "红态": red_cases,
            "绿态": green_cases,
            "负例": neg,
            "证据": evidence,
            "顺序可辨": red_first,
            "先红后绿": red_first,
            "结论": "隔离成立" if ok else "隔离未成立",
            "问题": problems,
            "说明": "先旧版红态、后新版绿态，同轮内先后可辨；负例须能检出邻档改动。",
            "轮次": self.round_id,
            "耗时毫秒": round((time.perf_counter() - t0) * 1000, 2),
        }
        self._last_isolation = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "隔离对照",
                "轮次": self.round_id,
                "结果": out["结论"],
            }
        )
        return out

    def isolation_view(self) -> dict[str, Any]:
        if self._last_isolation is None:
            return {
                "红态": [],
                "绿态": [],
                "证据": [],
                "结论": self._round_isolation_conclusion()["结论"],
                "说明": "尚未跑隔离对照。",
                "轮次": self.round_id,
            }
        return self._last_isolation

    # ---------------- 试炼 ----------------
    def _drill_row(self, meta: dict[str, Any], ok: bool, detail: str, sim: dict[str, Any]) -> dict[str, Any]:
        self.stats.drill_count += 1
        passed = bool(ok) and int(sim.get("失败条数") or 0) == 0
        row = {
            "编号": meta["编号"],
            "标题": meta["标题"],
            "核对通过": passed,
            "说明": detail,
            "耗时毫秒": sim.get("耗时毫秒"),
            "进程异常": 0,
            "轮次": self.round_id,
            "档": self.current_mode,
            "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._drill_trace.append(
            {
                "轮次": self.round_id,
                "编号": meta["编号"],
                "标题": meta["标题"],
                "档": self.current_mode,
                "时间": row["时间"],
                "结果": "通过" if passed else "未过",
                "说明": detail,
            }
        )
        self.stats.history.append(
            {
                "时间": row["时间"],
                "动作": "试炼",
                "轮次": self.round_id,
                "编号": meta["编号"],
                "结果": "通过" if passed else "未过",
            }
        )
        return row

    def _eval_drill(self, code: str, sim: dict[str, Any]) -> tuple[bool, str]:
        rows = sim.get("节拍") or []
        ev = sim
        if code == "B08":
            return bool(sim.get("通过")), sim.get("日志摘要") or ""
        if code == "B01":
            ok = any(r["身份"] == "A5" for r in rows) and all(
                i["读回"] == i["期望"] for i in (ev.get("身份抽测") or [])
            )
            return ok, "四档身份可见且与期望一致" if ok else "未见身份或抽测不一致"
        if code == "B02":
            reads = ev.get("数据读回") or []
            ok = bool(reads) and all(r["读回"] == r["期望"] for r in reads) and bool(
                ev.get("核对") and any(c["名称"] == "data_readback" and c["结果"] == "PASS" for c in ev["核对"])
            )
            return ok, "写数据读回一致" if ok else "数据写读不一致"
        if code == "B03":
            ok = any(r["数据"] == r["影子"] and r["数据"] not in ("00", None) for r in rows)
            return ok, "影子跟随可见" if ok else "未见影子跟随"
        if code == "B04":
            ok = (any((int(r["标志"], 16) & 0x02) != 0 for r in rows if r.get("标志"))
                  and bool(ev.get("禁写标志")))
            return ok, "禁写标志可见且身份未被改写" if ok else "未见禁写标志"
        if code == "B05":
            ok = (any((int(r["标志"], 16) & 0x01) != 0 for r in rows if r.get("标志"))
                  and bool(ev.get("半截标志")))
            return ok, "半截标志可见" if ok else "未见半截标志"
        if code == "B06":
            ok = any(r["数据"] == "00" and r["身份"] == "A5" for r in rows)
            return ok, "复位清零可见" if ok else "未见复位清零"
        if code == "B07":
            ok = any(r["控制"] in ("11", "22") for r in rows)
            return ok, "控制写通可见" if ok else "未见控制写通"
        if code == "B09":
            ok = any(int(r["计数"], 16) > 0 for r in rows if r.get("计数"))
            return ok, "计数前进可见" if ok else "计数未前进"
        if code == "B10":
            vers = ev.get("版本抽测") or []
            ok = any(r["版本"] == "31" for r in rows) and all(v["读回"] == v["期望"] for v in vers)
            return ok, "版本只读可见且四档一致" if ok else "版本读回不一致"
        if code == "B11":
            multi = ev.get("连续两笔") or {}
            ok = multi.get("结果") == "PASS"
            return ok, "连续两笔写通" if ok else "连续两笔未过"
        if code == "B12":
            ok = any(r["片选"] == "释放" and r["忙"] == "否" for r in rows) and sim.get("末态忙") == "否"
            return ok, "忙灯收口可见" if ok else "忙灯未收口"
        return bool(sim.get("通过")), "整包仿真口径"

    def run_drill(self, code: str) -> dict[str, Any]:
        meta = next((d for d in DRILLS if d["编号"] == code), None)
        if not meta:
            raise ValueError(f"未知试炼 {code}")
        sim = self.run_sim(self.current_mode)
        ok, detail = self._eval_drill(code, sim)
        return self._drill_row(meta, ok, detail, sim)

    def run_all_drills(self) -> dict[str, Any]:
        t0 = time.perf_counter()
        # 整包收口只认本轮回仿真与本轮综合，不得拿邻档旧结果冒充
        sim = self.run_sim(self.current_mode)
        synth = self.run_synth()
        iso = self.run_isolation()
        rows = [self._drill_row(meta, *self._eval_drill(meta["编号"], sim), sim) for meta in DRILLS]
        ms = (time.perf_counter() - t0) * 1000
        fails = sum(1 for r in rows if not r["核对通过"])
        required = {"B01", "B02", "B11", "B08"}
        trace_ok = required.issubset({t["编号"] for t in self._drill_trace if t["轮次"] == self.round_id})
        batch_ok = (
            fails == 0
            and bool(synth.get("通过"))
            and synth.get("综合轮次") == sim.get("轮次")
            and iso.get("结论") == "隔离成立"
            and iso.get("负例") == "DETECTED"
        )
        return {
            "明细": rows,
            "未过条数": fails,
            "耗时毫秒": round(ms, 2),
            "进程异常合计": self.stats.process_faults,
            "整批通过": batch_ok,
            "轮次": self.round_id,
            "档": self.current_mode,
            "本轮痕迹齐全": trace_ok,
            "本轮仿真轮次": sim.get("轮次"),
            "本轮综合轮次": synth.get("综合轮次"),
            "综合通过": synth.get("通过"),
            "综合锁存告警": synth.get("锁存告警"),
            "隔离结论": iso.get("结论"),
            "先红后绿": iso.get("先红后绿"),
            "负例": iso.get("负例"),
            "说明": "本轮整包收口只认本轮回仿真与本轮综合，邻档旧综合不采信；负例须能检出邻档被改。",
        }

    def drill_trace_view(self) -> dict[str, Any]:
        return {
            "轮次": self.round_id,
            "痕迹": self._drill_trace,
            "必做齐全": {"B01", "B02", "B11", "B08"}.issubset(
                {t["编号"] for t in self._drill_trace if t["轮次"] == self.round_id}
            ),
        }

    # ---------------- 导出摘要 ----------------
    def export_summary(self) -> dict[str, Any]:
        sim = self._ensure_round_sim()
        synth = self._last_synth
        problems: list[str] = []
        same_round_export = (not self.round_open) or (sim.get("轮次") == self.round_id)
        if self.round_open and sim.get("轮次") != self.round_id:
            problems.append(
                f"仿真属轮次 {sim.get('轮次')}，本轮为 {self.round_id}，本轮回仿真缺失，旧仿真不采信"
            )
        if synth is None:
            problems.append("本轮尚未跑综合")
        elif synth.get("综合轮次") != sim.get("轮次"):
            problems.append(
                f"综合属轮次 {synth.get('综合轮次')}，与仿真轮次 {sim.get('轮次')} 不同，旧综合不采信"
            )
        if sim.get("当前档") != self.current_mode:
            problems.append("仿真当前档与片册厅当前档不一致")
        if not sim.get("档位一致"):
            problems.append("档位/节拍/墙面不同拍，视为串台")
        iso_ok = bool(sim.get("隔离")) and all(i["结果"] == "PASS" for i in sim["隔离"])
        if not iso_ok:
            problems.append("仿真隔离判据未过")

        wall = sim.get("墙面") or {}
        last_rows = sim.get("节拍") or []
        last = last_rows[-1] if last_rows else {}
        gates = {
            "同轮仿真": bool(same_round_export),
            "仿真对拍": bool(sim.get("通过")) and int(sim.get("失败条数") or 0) == 0,
            "综合锁存": bool(synth and synth.get("通过") and int(synth.get("锁存告警") or 0) == 0),
            "同轮综合": bool(synth and synth.get("综合轮次") == sim.get("轮次")),
            "档位一致": bool(sim.get("档位一致")) and sim.get("当前档") == self.current_mode,
            "隔离判据": iso_ok,
        }
        red_first = evidence_order_ok(self.round_isolation_evidence)
        gates["红绿顺序"] = red_first
        concl = self._round_isolation_conclusion()
        gates["负例检出"] = concl.get("负例") == "DETECTED"
        if self.round_open and self.round_start_counts:
            delta = self._round_delta()
            gates["计数递增"] = all(v > 0 for v in delta.values())
        else:
            gates["计数递增"] = bool(self.round_isolation_evidence) and red_first

        all_ok = all(gates.values()) and not problems
        lines = [
            "片从 · 片况摘要",
            f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
            f"轮次：{sim.get('轮次')} · 当前档：{sim.get('当前档')}（{sim.get('当前档名')}）",
            f"仿真：{'通过' if sim.get('通过') else '未过'} · 失败 {sim.get('失败条数')} · 节拍末行时序档 {last.get('时序档')}",
            f"墙面：身份 {wall.get('身份')} · 数据 {wall.get('数据')} · 控制 {wall.get('控制')} · 版本 {wall.get('版本')}",
            f"墙面同档：{'是' if last.get('时序档') == sim.get('当前档') else '否'} · 节拍一致：{'是' if sim.get('节拍一致') else '否'}",
            f"综合：{'通过' if (synth or {}).get('通过') else '未过'} · 锁存告警 {(synth or {}).get('锁存告警')} · 综合轮次 {(synth or {}).get('综合轮次')}",
            f"隔离：{'成立' if gates['隔离判据'] else '未成立'} · 红先于绿：{'是' if red_first else '否'} · 负例：{concl.get('负例')}",
        ]
        for e in self.round_isolation_evidence:
            lines.append(f"- 证据#{e['序号']}〔{e['类型']}〕轮次 {e['轮次']} · 判定 {e['判定']} · {e['时间']}")
        lines.append("门闩：")
        for name, ok in gates.items():
            lines.append(f"- {name}：{'过' if ok else '未过'}")
        lines.append("实例：")
        for inst in INSTANCES:
            wall_one = next((s for s in (sim.get("各档墙面") or []) if s["档名"] == inst["片名"].replace("从片", "")), None)
            if wall_one is None:
                code = {"M00": 0, "M01": 1, "M10": 2, "M11": 3}[inst["编号"]]
                wall_one = next((s for s in (sim.get("各档墙面") or []) if s["档"] == code), {})
            lines.append(
                f"- 〔{inst['编号']}〕{inst['片名']} · {inst['时钟极性']}/{inst['采样相位']} · 数据格 {wall_one.get('数据')} · 身份 {wall_one.get('身份')}"
            )
        if problems:
            lines.append("问题：")
            for p in problems:
                lines.append(f"- {p}")
        text = "\n".join(lines)
        out = {
            "标题": "片况摘要",
            "正文": text,
            "行": [{"内容": ln} for ln in lines],
            "整包通过": all_ok,
            "轮次": sim.get("轮次"),
            "当前档": sim.get("当前档"),
            "墙面": wall,
            "末行时序档": last.get("时序档"),
            "仿真轮次": sim.get("轮次"),
            "综合轮次": (synth or {}).get("综合轮次"),
            "红绿顺序": red_first,
            "负例": concl.get("负例"),
            "门闩": gates,
            "问题": problems,
        }
        self._last_export = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "导出摘要",
                "轮次": sim.get("轮次"),
                "结果": "通过" if all_ok else "未过",
            }
        )
        return out

    # ---------------- 正走 / 反走 ----------------
    def run_walk(self, direction: str) -> dict[str, Any]:
        if direction not in ("正", "反"):
            raise ValueError("方向须为 正 或 反")
        began = self.round_begin()
        steps: list[dict[str, Any]] = []

        def step(name: str, action):
            t = time.perf_counter()
            payload = action()
            steps.append(
                {
                    "序号": len(steps) + 1,
                    "步骤": name,
                    "轮次": self.round_id,
                    "耗时毫秒": round((time.perf_counter() - t) * 1000, 2),
                    "结果": payload,
                }
            )
            return payload

        order = (
            ["仿真", "片册厅", "寄存墙", "导出", "综合"]
            if direction == "正"
            else ["导出", "仿真", "综合", "片册厅", "寄存墙"]
        )
        sim_holder: dict[str, Any] = {}

        for name in order:
            if name == "仿真":
                step(name, lambda: sim_holder.update({"sim": self.run_sim(self.current_mode)}) or sim_holder["sim"])
            elif name == "片册厅":
                step(name, self.catalog_view)
            elif name == "寄存墙":
                step(name, self.regs_view)
            elif name == "导出":
                step(name, self.export_summary)
            elif name == "综合":
                step(name, self.run_synth)

        # 同轮隔离复核：先红后绿，再负例
        iso = step("隔离红绿", self.run_isolation)
        # 四项必做试炼留痕
        drills = step("四项试炼", self.run_all_drills)
        # 收口复核：重取导出，确保本轮回综合/仿真/墙面同轮
        closure = step("收口复查", self.export_summary)
        ended = self.round_end()

        sim = self._last_sim or {}
        wall_ok = sim.get("档位一致") and self.current_mode == sim.get("当前档")
        iso_ok = iso.get("结论") == "隔离成立"
        drills_ok = bool(drills.get("本轮痕迹齐全")) and int(drills.get("未过条数") or 0) == 0
        closure_ok = bool(closure.get("整包通过"))
        out = {
            "方向": direction,
            "轮次": self.round_id,
            "步骤顺序": order,
            "步骤": steps,
            "开轮": began,
            "收轮": ended,
            "当前档": self.current_mode,
            "档位一致": bool(wall_ok),
            "隔离结论": iso.get("结论"),
            "红先于绿": bool(iso.get("先红后绿")),
            "负例": iso.get("负例"),
            "四项试炼留痕": bool(drills.get("本轮痕迹齐全")),
            "试炼未过条数": drills.get("未过条数"),
            "收口整包通过": closure_ok,
            "计数全增": bool(ended.get("计数全增")),
            "整体通过": bool(wall_ok and iso_ok and drills_ok and closure_ok and ended.get("计数全增")),
            "说明": "正走自仿真起手；反走自导出起手；两边隔离结论同一轮内可核。",
        }
        self._last_walk = out
        self.stats.history.append(
            {
                "时间": time.strftime("%Y-%m-%d %H:%M:%S"),
                "动作": "走查",
                "方向": direction,
                "轮次": self.round_id,
                "结果": "通过" if out["整体通过"] else "未过",
            }
        )
        return out

    def walk_view(self) -> dict[str, Any]:
        return self._last_walk or {"说明": "尚未走查", "方向": None, "轮次": self.round_id}


def evidence_order_ok(evidence: list[dict[str, Any]]) -> bool:
    red = [e for e in evidence if e.get("类型") == "红态"]
    green = [e for e in evidence if e.get("类型") == "绿态"]
    if not red or not green:
        return False
    red_ok = red[0].get("判定") == "RED" and bool(red[0].get("证据"))
    green_ok = green[0].get("判定") == "GREEN" and bool(green[0].get("证据"))
    return bool(red_ok and green_ok and red[0].get("序号", 99) < green[0].get("序号", 99))
