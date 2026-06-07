"""Small runtime helpers for ReAct tool execution and response shaping."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from mock_apis import call_tool


def execute_tool_call(round_no: int, tool_call: dict, compact_observation: Callable) -> tuple[dict, dict]:
    tool = tool_call["tool"]
    params = tool_call.get("params", {})
    result = call_tool(tool, **params)
    obs = {"round": round_no, "tool": tool, "params": params, "result": compact_observation(result)}
    raw_obs = {"round": round_no, "tool": tool, "params": params, "result": result}
    return obs, raw_obs


def execute_tool_calls_parallel(round_no: int, tool_calls: list[dict], compact_observation: Callable) -> tuple[list[dict], list[dict]]:
    if not tool_calls:
        return [], []
    max_workers = min(4, len(tool_calls))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        pairs = list(pool.map(lambda tc: execute_tool_call(round_no, tc, compact_observation), tool_calls))
    observations = [obs for obs, _ in pairs]
    raw_observations = [raw_obs for _, raw_obs in pairs]
    return observations, raw_observations


def public_plan(plan: dict) -> dict:
    return {
        "intent": plan.get("intent", {}),
        "target_date": plan.get("target_date"),
        "planner_mode": plan.get("planner_mode"),
        "react_observation_count": len(plan.get("react_observations", [])),
        "weather": plan.get("weather"),
        "schedule": [
            {
                "step": s["step"],
                "type": s["type"],
                "name": s["name"],
                "poi_id": s.get("poi_id"),
                "start_time": s["start_time"],
                "end_time": s["end_time"],
                "duration_hours": s.get("duration_hours"),
                "travel_to_next_minutes": s.get("travel_to_next_minutes", 0),
                "detail": {
                    "address": s.get("detail", {}).get("address", ""),
                    "avg_price": s.get("detail", {}).get("avg_price"),
                    "price": s.get("detail", {}).get("price"),
                },
            }
            for s in plan.get("schedule", [])
        ],
        "warnings": plan.get("warnings", []),
        "recovery_actions": plan.get("recovery_actions", []),
        "extra_services_available": plan.get("extra_services_available", []),
        "tool_calls": [
            {"tool": tc["tool"], "params": {k: v for k, v in tc["params"].items() if k != "result"}}
            for tc in plan.get("tool_calls", [])
        ],
    }
