# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import DRILLS, INSTANCES
from .workspace import MODE_NAMES, SpiWorkspace

ROOT = Path(
    os.environ.get("片从目录")
    or os.environ.get("SPISLAVE_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SIM_MS_LIMIT = float(os.environ.get("仿真耗时上限毫秒") or 15000)
SYNTH_MS_LIMIT = float(os.environ.get("综合耗时上限毫秒") or 30000)

app = FastAPI(title="片从")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = SpiWorkspace(ROOT)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


class ModeBody(BaseModel):
    档: int = Field(ge=0, le=3)


class WalkBody(BaseModel):
    方向: str = Field(pattern="^(正|反)$")


def _gates(extra: dict[str, Any] | None = None) -> dict[str, Any]:
    extra = extra or {}
    sim = extra.get("仿真") or ws._last_sim
    synth = extra.get("综合") or ws._last_synth
    if sim is None:
        sim = {"通过": False, "失败条数": 1, "耗时毫秒": ws.stats.last_sim_ms}
    if synth is None:
        synth = {"通过": False, "锁存告警": 1, "耗时毫秒": ws.stats.last_synth_ms}
    fail_n = int(extra.get("未过条数", sim.get("失败条数") or 0))
    faults = int(extra.get("进程异常合计", ws.stats.process_faults))
    sim_ms = float(sim.get("耗时毫秒") or 0)
    synth_ms = float(synth.get("耗时毫秒") or 0)
    latch = int(synth.get("锁存告警") or 0)
    same_round = synth.get("综合轮次") == sim.get("轮次") if sim.get("轮次") is not None else False
    mode_ok = bool(sim.get("档位一致")) and sim.get("当前档") == ws.current_mode
    iso_ok = bool(sim.get("隔离")) and all(i.get("结果") == "PASS" for i in sim["隔离"])
    return {
        "进程异常": {"通过": faults == 0, "实际": faults, "上限": 0, "说明": "仿真/综合不得异常退出"},
        "仿真对拍": {
            "通过": bool(sim.get("通过")) and fail_n == 0,
            "实际": fail_n,
            "上限": 0,
            "说明": "波形节拍与期望寄存器须一致",
        },
        "锁存告警": {
            "通过": latch == 0 and bool(synth.get("通过")),
            "实际": latch,
            "上限": 0,
            "说明": "综合不得推断锁存",
        },
        "同轮一致": {
            "通过": bool(same_round),
            "仿真轮次": sim.get("轮次"),
            "综合轮次": synth.get("综合轮次"),
            "说明": "摘要、墙面、时序档列与综合须同轮，不得拿邻档旧综合冒充",
        },
        "档位隔离": {
            "通过": bool(mode_ok and iso_ok),
            "当前档": ws.current_mode,
            "当前档名": MODE_NAMES[ws.current_mode],
            "说明": "片册厅当前档、墙面册值、节拍时序档列须同拍一致，串台即失败",
        },
        "仿真耗时": {
            "通过": sim_ms <= SIM_MS_LIMIT,
            "实际毫秒": round(sim_ms, 2),
            "上限毫秒": SIM_MS_LIMIT,
            "说明": "单次仿真耗时",
        },
        "综合耗时": {
            "通过": synth_ms <= SYNTH_MS_LIMIT,
            "实际毫秒": round(synth_ms, 2),
            "上限毫秒": SYNTH_MS_LIMIT,
            "说明": "单次综合耗时",
        },
    }


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "片从"}


@app.get("/api/status")
def status():
    view = ws.status_view()
    tools = ws.tool_status()
    view["仿真器就绪"] = tools["仿真器"]
    view["综合器就绪"] = tools["综合器"]
    view["说明"] = "片从观测台运行中。片册、线态、寄存墙、隔离红绿与综合闸均可查看。"
    return view


@app.get("/api/catalog")
def catalog():
    return ws.catalog_view()


@app.get("/api/lines")
def lines():
    return ws.line_view()


@app.get("/api/regs")
def regs():
    return ws.regs_view()


@app.get("/api/wave")
def wave():
    return ws.wave_view()


@app.get("/api/isolation")
def isolation():
    return ws.isolation_view()


@app.post("/api/isolation/run")
def isolation_run():
    return ws.run_isolation()


@app.post("/api/sim/run")
def sim_run():
    sim = ws.run_sim(ws.current_mode)
    gates = _gates({"仿真": sim})
    return {"仿真": sim, "门槛": gates, "当前档": ws.current_mode}


@app.post("/api/synth/run")
def synth_run():
    synth = ws.run_synth()
    gates = _gates({"综合": synth})
    return {"综合": synth, "门槛": gates}


@app.post("/api/mode/switch")
def mode_switch(body: ModeBody):
    try:
        return ws.switch_mode(body.档)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/limits")
def limits():
    return {"门槛": _gates({}), "工具": ws.tool_status()}


@app.get("/api/drills")
def drills():
    return {"试炼": DRILLS, "痕迹": ws.drill_trace_view()}


@app.post("/api/drill/run")
def drill_run(body: DrillBody):
    try:
        row = ws.run_drill(body.编号)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    gates = _gates({"未过条数": 0 if row["核对通过"] else 1, "仿真": ws._last_sim})
    return {"结果": row, "门槛": gates, "痕迹": ws.drill_trace_view()}


@app.post("/api/drill/run-all")
def drill_all():
    batch = ws.run_all_drills()
    gates = _gates(
        {
            "未过条数": batch["未过条数"],
            "进程异常合计": batch["进程异常合计"],
            "仿真": ws._last_sim,
            "综合": ws._last_synth,
        }
    )
    batch["门槛"] = gates
    batch["整批通过"] = all(g["通过"] for g in gates.values()) and int(batch["未过条数"]) == 0
    batch["痕迹"] = ws.drill_trace_view()
    return batch


@app.post("/api/round/begin")
def round_begin():
    return ws.round_begin()


@app.post("/api/round/end")
def round_end():
    return ws.round_end()


@app.get("/api/export/summary")
def export_summary():
    return ws.export_summary()


@app.post("/api/walk/run")
def walk_run(body: WalkBody):
    try:
        return ws.run_walk(body.方向)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e


@app.get("/api/walk")
def walk():
    return ws.walk_view()
