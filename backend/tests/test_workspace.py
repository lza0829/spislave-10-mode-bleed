# -*- coding: utf-8 -*-
"""片从后端回归：切档隔离、同轮一致、旧综合不冒充、负例、轮次计数。

运行：  python3 -m unittest backend.tests.test_workspace
若本机没有 iverilog/yosys，相关用例会自动跳过（skipped）而非失败。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from backend.app.workspace import MODE_NAMES, SpiWorkspace  # noqa: E402

ws_probe = SpiWorkspace(ROOT)
HAS_SIM = ws_probe.tool_status()["仿真器"] and ws_probe.tool_status()["综合器"]


@unittest.skipUnless(HAS_SIM, "需要 iverilog 与 yosys 工具链")
class IsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = SpiWorkspace(ROOT)

    def test_red_then_green_same_round(self) -> None:
        self.ws.round_begin()
        iso = self.ws.run_isolation()
        self.assertEqual(iso["结论"], "隔离成立")
        self.assertTrue(iso["先红后绿"])
        self.assertEqual(iso["负例"], "DETECTED")
        red = [e for e in iso["证据"] if e["类型"] == "红态"]
        green = [e for e in iso["证据"] if e["类型"] == "绿态"]
        self.assertTrue(red and green)
        self.assertLess(red[0]["序号"], green[0]["序号"])
        self.assertTrue(red[0]["证据"])
        self.assertEqual(red[0]["轮次"], self.ws.round_id)
        self.assertEqual(green[0]["轮次"], self.ws.round_id)

    def test_path_a_and_b_isolation(self) -> None:
        sim = self.ws.run_sim(0)
        names = {c["名称"]: c["结果"] for c in sim["核对"]}
        self.assertEqual(names.get("path_a_iso"), "PASS")
        self.assertEqual(names.get("path_b_iso"), "PASS")
        self.assertEqual(names.get("back0_no_mode1"), "PASS")
        self.assertEqual(names.get("mode2_not_on_mode1_wall"), "PASS")
        self.assertTrue(sim["隔离成立"])

    def test_four_mode_id_probe(self) -> None:
        sim = self.ws.run_sim(0)
        self.assertEqual(len(sim["身份抽测"]), 4)
        for p in sim["身份抽测"]:
            self.assertEqual(p["读回"], "A5")
        for p in sim["版本抽测"]:
            self.assertEqual(p["读回"], "31")

    def test_switch_requires_sim(self) -> None:
        before = self.ws.stats.sim_count
        res = self.ws.switch_mode(1)
        self.assertGreater(self.ws.stats.sim_count, before)
        self.assertEqual(res["当前档"], 1)
        self.assertTrue(res["切档即仿真"])
        self.assertEqual(res["结果"], "通过")

    def test_mode_wall_and_tick_same_round(self) -> None:
        for mode in range(4):
            sim = self.ws.run_sim(mode)
            self.assertEqual(sim["当前档"], mode)
            self.assertTrue(sim["档位一致"], MODE_NAMES[mode])
            self.assertTrue(sim["墙面一致"], MODE_NAMES[mode])

    def test_stale_synth_rejected_in_export(self) -> None:
        self.ws.round_begin()
        self.ws.run_sim(self.ws.current_mode)
        self.ws.run_synth()
        self.ws.run_isolation()
        fresh = self.ws.export_summary()
        self.ws._last_synth["综合轮次"] = 0  # 冒充邻档旧综合
        stale = self.ws.export_summary()
        self.assertFalse(stale["整包通过"])
        self.assertTrue(any("旧综合不采信" in p for p in stale["问题"]))
        self.assertNotEqual(fresh["综合轮次"], stale["综合轮次"])

    def test_drill_trace_and_batch_closure(self) -> None:
        self.ws.round_begin()
        batch = self.ws.run_all_drills()
        self.assertGreaterEqual(self.ws.stats.drill_count, len(batch["明细"]))
        self.assertTrue(batch["本轮痕迹齐全"])
        self.assertEqual(batch["本轮仿真轮次"], batch["本轮综合轮次"])
        ids = {t["编号"] for t in self.ws.drill_trace_view()["痕迹"] if t["轮次"] == self.ws.round_id}
        self.assertTrue({"B01", "B02", "B11", "B08"}.issubset(ids))

    def test_round_counts_all_increase(self) -> None:
        begin = self.ws.round_begin()
        self.ws.run_sim(self.ws.current_mode)
        self.ws.run_synth()
        self.ws.run_isolation()
        self.ws.run_all_drills()
        end = self.ws.round_end()
        self.assertTrue(end["计数全增"], end)
        for k in ("仿真", "综合", "试炼"):
            self.assertGreater(end["计数增量"][k], 0)
        self.assertGreater(self.ws.stats.sim_count, begin["开始计数"]["仿真"])
        self.assertGreater(self.ws.stats.synth_count, begin["开始计数"]["综合"])
        self.assertGreater(self.ws.stats.drill_count, begin["开始计数"]["试炼"])

    def test_walk_forward_and_reverse(self) -> None:
        fwd = self.ws.run_walk("正")
        self.assertEqual(fwd["步骤顺序"], ["仿真", "片册厅", "寄存墙", "导出", "综合"])
        self.assertTrue(fwd["整体通过"])
        rev = self.ws.run_walk("反")
        self.assertEqual(rev["步骤顺序"], ["导出", "仿真", "综合", "片册厅", "寄存墙"])
        self.assertTrue(rev["整体通过"])
        self.assertEqual(fwd["隔离结论"], rev["隔离结论"])
        self.assertNotEqual(fwd["轮次"], rev["轮次"])

    def test_negative_control_detects_injected_change(self) -> None:
        # 代码级负例：邻档被人为改动时，隔离核对必须报 FAIL（不得仍报 PASS）
        self.ws.round_begin()
        sim = self.ws.run_sim(0)
        self.assertTrue(sim["隔离成立"])
        # 复用探针负例模式，确认检出能力
        iso = self.ws.run_isolation()
        self.assertEqual(iso["负例"], "DETECTED")


@unittest.skipUnless(HAS_SIM, "需要 iverilog 与 yosys 工具链")
class LatencyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = SpiWorkspace(ROOT)

    def test_sim_and_synth_within_budget(self) -> None:
        sim = self.ws.run_sim(0)
        synth = self.ws.run_synth()
        self.assertLessEqual(sim["耗时毫秒"], 15000)
        self.assertLessEqual(synth["耗时毫秒"], 30000)
        self.assertEqual(synth["锁存告警"], 0)
        self.assertEqual(self.ws.stats.process_faults, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
