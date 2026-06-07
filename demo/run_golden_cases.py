#!/usr/bin/env python3
"""
Run Golden Case checks for the demo ReAct Agent.

The checks intentionally validate structured behavior rather than exact prose:
planner mode, schedule shape, required POIs/types, tool calls, warnings,
availability error types, total duration, and execution time.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import time
import types
from pathlib import Path
from typing import Any


DEMO_DIR = Path(__file__).resolve().parent
CASE_PATH = DEMO_DIR / "data" / "golden_cases.json"


def _disable_llm() -> None:
    # Empty values also prevent llm_client._load_env_file() from filling keys
    # via setdefault(), keeping Golden Case runs deterministic and offline.
    os.environ["LLM_API_KEY"] = ""
    os.environ["OPENAI_API_KEY"] = ""


def _install_web_stubs_if_needed() -> None:
    if importlib.util.find_spec("fastapi") and importlib.util.find_spec("uvicorn"):
        return

    class DummyFastAPI:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def mount(self, *args: Any, **kwargs: Any) -> None:
            pass

        def get(self, *args: Any, **kwargs: Any):
            return lambda fn: fn

        def post(self, *args: Any, **kwargs: Any):
            return lambda fn: fn

    class DummyResponse:
        def __init__(self, content: Any = None, **kwargs: Any) -> None:
            self.content = content
            self.kwargs = kwargs

    class DummyStaticFiles:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

    fastapi = types.ModuleType("fastapi")
    fastapi.FastAPI = DummyFastAPI
    fastapi.Request = object

    responses = types.ModuleType("fastapi.responses")
    responses.HTMLResponse = DummyResponse
    responses.JSONResponse = DummyResponse
    responses.StreamingResponse = DummyResponse

    staticfiles = types.ModuleType("fastapi.staticfiles")
    staticfiles.StaticFiles = DummyStaticFiles

    uvicorn = types.ModuleType("uvicorn")
    uvicorn.run = lambda *args, **kwargs: None

    sys.modules.setdefault("fastapi", fastapi)
    sys.modules.setdefault("fastapi.responses", responses)
    sys.modules.setdefault("fastapi.staticfiles", staticfiles)
    sys.modules.setdefault("uvicorn", uvicorn)


def _load_agent():
    _disable_llm()
    _install_web_stubs_if_needed()
    sys.path.insert(0, str(DEMO_DIR))
    from app import _run_react_agent

    return _run_react_agent


def _names(schedule: list[dict[str, Any]]) -> list[str]:
    return [str(item.get("name", "")) for item in schedule]


def _contains_name(actual_names: list[str], expected_name: str) -> bool:
    expected = expected_name.lower()
    return any(expected in name.lower() or name.lower() in expected for name in actual_names)


def _tool_names(tool_calls: list[dict[str, Any]]) -> list[str]:
    return [str(call.get("tool", "")) for call in tool_calls]


def _collect_result_types(value: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(value, dict):
        if value.get("type"):
            found.add(str(value["type"]))
        for child in value.values():
            found.update(_collect_result_types(child))
    elif isinstance(value, list):
        for item in value:
            found.update(_collect_result_types(item))
    return found


def _total_hours(schedule: list[dict[str, Any]]) -> float:
    total = 0.0
    for item in schedule:
        total += float(item.get("duration_hours") or 0)
        total += float(item.get("travel_to_next_minutes") or 0) / 60
    return total


def _failures_for(case: dict[str, Any], result: dict[str, Any], elapsed: float) -> list[str]:
    expected = case["expected"]
    plan = result.get("plan", {})
    schedule = plan.get("schedule", [])
    tool_calls = plan.get("tool_calls", [])
    warnings = plan.get("warnings", [])

    failures: list[str] = []
    if result.get("success") is not True:
        failures.append("success is not true")

    actual_mode = result.get("planner_mode") or plan.get("planner_mode")
    expected_mode = expected.get("planner_mode")
    if expected_mode and actual_mode != expected_mode and not expected.get("allow_fallback", False):
        failures.append(f"planner_mode={actual_mode!r}, expected {expected_mode!r}")

    if elapsed > float(expected.get("max_execution_seconds", 30)):
        failures.append(f"execution took {elapsed:.2f}s")

    if len(schedule) < int(expected.get("min_schedule_steps", 0)):
        failures.append(f"schedule has {len(schedule)} steps")

    max_total = expected.get("max_total_hours")
    if max_total is not None:
        total = _total_hours(schedule)
        if total > float(max_total):
            failures.append(f"total hours {total:.2f} > {float(max_total):.2f}")

    actual_tool_names = _tool_names(tool_calls)
    for tool in expected.get("must_include_tools", []):
        if tool not in actual_tool_names:
            failures.append(f"missing tool call: {tool}")

    actual_names = _names(schedule)
    for poi in expected.get("must_include_pois", []):
        if not _contains_name(actual_names, poi):
            failures.append(f"missing schedule POI: {poi}")

    for poi in expected.get("forbidden_schedule_pois", []):
        if _contains_name(actual_names, poi):
            failures.append(f"forbidden POI still scheduled: {poi}")

    actual_types = {str(item.get("type", "")) for item in schedule}
    for item_type in expected.get("must_include_types", []):
        if item_type not in actual_types:
            failures.append(f"missing schedule type: {item_type}")

    warning_text = "\n".join(str(w) for w in warnings)
    for keyword in expected.get("must_have_warning_keywords", []):
        if keyword not in warning_text:
            failures.append(f"missing warning keyword: {keyword}")

    all_result_types = set()
    for call in tool_calls:
        all_result_types.update(_collect_result_types(call.get("result")))
    for result_type in expected.get("must_have_tool_result_types", []):
        if result_type not in all_result_types:
            failures.append(f"missing tool result type: {result_type}")

    service_names = [str(service.get("name", "")) for service in plan.get("extra_services_available", [])]
    for service in expected.get("must_include_services", []):
        if not _contains_name(service_names, service):
            failures.append(f"missing service: {service}")

    for flag, required_value in expected.get("must_have_detail_flags", {}).items():
        bad_items = [
            item.get("name", "")
            for item in schedule
            if (item.get("detail") or {}).get(flag) != required_value
        ]
        if bad_items:
            failures.append(f"detail flag {flag} != {required_value!r} for: {', '.join(bad_items)}")

    return failures


def main() -> int:
    run_react_agent = _load_agent()
    cases = json.loads(CASE_PATH.read_text(encoding="utf-8"))
    failures: list[tuple[str, list[str]]] = []

    for case in cases:
        started = time.perf_counter()
        result = run_react_agent(case["input"])
        elapsed = time.perf_counter() - started
        case_failures = _failures_for(case, result, elapsed)

        plan = result.get("plan", {})
        schedule = plan.get("schedule", [])
        tool_names = _tool_names(plan.get("tool_calls", []))
        total = _total_hours(schedule)
        status = "PASS" if not case_failures else "FAIL"
        print(f"{status} {case['id']} ({elapsed:.2f}s, total={total:.2f}h, mode={result.get('planner_mode')})")
        print("  schedule:", " -> ".join(_names(schedule)) or "<empty>")
        print("  tools:", ", ".join(tool_names) or "<none>")
        if plan.get("warnings"):
            print("  warnings:", " | ".join(plan["warnings"]))
        if case_failures:
            for failure in case_failures:
                print(f"  - {failure}")
            failures.append((case["id"], case_failures))

    if failures:
        print(f"\nGolden Cases failed: {len(failures)}/{len(cases)}")
        return 1

    print(f"\nGolden Cases passed: {len(cases)}/{len(cases)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
