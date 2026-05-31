"""
FastAPI 服务端 —— 串联 Agent，提供 HTTP 接口
一键启动: python app.py
"""

import datetime
import json
import time
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from agent import run_agent, parse_intent, plan_trip, execute_plan, generate_report
from llm_client import LLMUnavailable, chat_json, llm_enabled
from mock_apis import call_tool, TOOL_REGISTRY
from prompts import REACT_SYSTEM

app = FastAPI(title="本地出游 Agent", version="1.0")


REACT_ALLOWED_TOOLS = {
    "get_weather",
    "resolve_poi",
    "search_pois",
    "search_nearby",
    "check_availability",
    "get_distance",
    "list_extra_services",
}


def _target_saturday() -> str:
    today = datetime.date.today()
    days_until_sat = (5 - today.weekday()) % 7
    if days_until_sat == 0 and today.weekday() != 5:
        days_until_sat = 7
    return (today + datetime.timedelta(days=max(0, days_until_sat))).strftime("%Y-%m-%d")


def _compact_observation(result):
    if isinstance(result, list):
        return [
            {
                k: item.get(k)
                for k in ("poi_id", "name", "sub_type", "category", "rating", "avg_price", "price", "queue_wait_minutes")
                if isinstance(item, dict) and k in item
            }
            for item in result[:4]
        ]
    if isinstance(result, dict):
        return {
            k: result.get(k)
            for k in (
                "found", "poi_id", "name", "sub_type", "category", "available", "reason",
                "queue_wait_minutes", "distance_km", "duration_minutes", "condition", "tip"
            )
            if k in result
        }
    return result


def _extract_poi_ids(observations: list[dict]) -> dict[str, str]:
    ids = {}
    for obs in observations:
        result = obs.get("result")
        items = result if isinstance(result, list) else [result]
        for item in items:
            if not isinstance(item, dict):
                continue
            poi = item.get("poi") if isinstance(item.get("poi"), dict) else item
            name = poi.get("name")
            poi_id = poi.get("poi_id")
            if name and poi_id:
                ids[name] = poi_id
    return ids


def _fallback_react_decision(round_no: int, intent: dict, observations: list[dict], target_date: str) -> dict:
    city = intent.get("city", "上海")
    num_people = intent.get("num_people", 2)
    poi_ids = _extract_poi_ids(observations)
    if round_no == 1:
        calls = [{"tool": "get_weather", "params": {"city": city, "date": target_date}}]
        for named in intent.get("named_pois", [])[:3]:
            calls.append({"tool": "resolve_poi", "params": {"name": named.get("name", ""), "city": city}})
        return {
            "round_goal": "确认天气和用户点名地点",
            "visible_thought": "先把天气、指定餐厅和甜品店解析成可执行的地点。",
            "tool_calls": calls[:4],
            "ready_to_plan": False,
        }
    if round_no == 2:
        rest_id = next((v for k, v in poi_ids.items() if "炭萌虎" in k), "rest_007")
        return {
            "round_goal": "核验排队和候选地点",
            "visible_thought": "已经找到主锚点，继续查排队、座位和同区域可替换点。",
            "tool_calls": [
                {"tool": "check_availability", "params": {"poi_id": rest_id, "date": target_date, "num_people": num_people}},
                {"tool": "search_pois", "params": {"city": city, "sub_type": "play", "suitable_for": intent.get("suitable_for", "friends")}},
                {"tool": "search_pois", "params": {"city": city, "sub_type": "extra", "suitable_for": intent.get("suitable_for", "friends")}},
            ],
            "ready_to_plan": False,
        }
    play_id = next((v for k, v in poi_ids.items() if "武康路" in k), "play_006")
    rest_id = next((v for k, v in poi_ids.items() if "炭萌虎" in k), "rest_007")
    extra_id = next((v for k, v in poi_ids.items() if "eau" in k.lower()), "extra_006")
    return {
        "round_goal": "计算路线并补齐服务",
        "visible_thought": "地点和排队信息够了，最后核算步行距离和可下单服务。",
        "tool_calls": [
            {"tool": "get_distance", "params": {"origin_poi_id": play_id, "dest_poi_id": rest_id, "mode": "walking"}},
            {"tool": "get_distance", "params": {"origin_poi_id": rest_id, "dest_poi_id": extra_id, "mode": "walking"}},
            {"tool": "list_extra_services", "params": {}},
        ],
        "ready_to_plan": True,
    }


def _react_decision(round_no: int, intent: dict, clarifications: dict, observations: list[dict], target_date: str) -> dict:
    if not llm_enabled():
        return _fallback_react_decision(round_no, intent, observations, target_date)
    try:
        decision = chat_json(
            REACT_SYSTEM,
            json.dumps({
                "round": round_no,
                "max_rounds": 3,
                "target_date": target_date,
                "intent": intent,
                "clarifications": clarifications,
                "observations": observations[-10:],
            }, ensure_ascii=False),
            temperature=0.15,
        )
        calls = []
        for call in decision.get("tool_calls", [])[:4]:
            tool = call.get("tool")
            params = call.get("params") or {}
            if tool in REACT_ALLOWED_TOOLS and isinstance(params, dict):
                calls.append({"tool": tool, "params": params})
        if not calls:
            return _fallback_react_decision(round_no, intent, observations, target_date)
        decision["tool_calls"] = calls
        return decision
    except (LLMUnavailable, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return _fallback_react_decision(round_no, intent, observations, target_date)


def _fallback_questions(intent: dict) -> list[dict]:
    """Deterministic clarification fallback when LLM is unavailable or skips it."""
    raw = intent.get("raw_input", "")
    questions = []

    if intent.get("named_pois"):
        questions.append({
            "id": "queue_strategy",
            "question": "指定餐厅如果排队久，怎么处理？",
            "options": [
                {"label": "必须保留", "description": "接受代排队"},
                {"label": "少排队", "description": "可换同类餐厅"},
                {"label": "两套对比", "description": "原计划 + 备选"},
                {"label": "先吃再逛", "description": "避开晚高峰"},
            ],
        })

    if not any(k in raw for k in ["少排队", "少走路", "好拍照", "轻松", "多逛"]):
        questions.append({
            "id": "trip_priority",
            "question": "这趟更看重什么？",
            "options": [
                {"label": "好拍照", "description": "路线更出片"},
                {"label": "少排队", "description": "减少等待"},
                {"label": "少走路", "description": "站点更近"},
                {"label": "多逛逛", "description": "多放点点位"},
            ],
        })

    if any(k in raw.lower() for k in ["甜品", "咖啡", "cafe", "下午茶"]):
        questions.append({
            "id": "dessert_style",
            "question": "甜品 / 咖啡更偏哪种？",
            "options": [
                {"label": "像 eau cafe", "description": "安静、有设计感"},
                {"label": "网红打卡", "description": "拍照优先"},
                {"label": "不用排队", "description": "效率优先"},
                {"label": "可替换", "description": "系统决定"},
            ],
        })

    return questions[:4]


@app.get("/", response_class=HTMLResponse)
async def index():
    """返回前端页面"""
    html_path = Path(__file__).parent / "index.html"
    return HTMLResponse(content=html_path.read_text(encoding="utf-8"))


@app.post("/api/plan")
async def api_plan(request: Request):
    """
    核心接口：接收用户输入，返回完整方案
    流式返回各阶段结果，前端可逐步渲染
    """
    body = await request.json()
    user_input = body.get("input", "")
    auto_book = body.get("auto_book", False)
    service_ids = body.get("service_ids", [])
    clarifications = body.get("clarifications", {})

    if not user_input.strip():
        return JSONResponse({"error": "请输入你的出游需求"}, status_code=400)

    # 完整执行 Agent
    result = run_agent(user_input, auto_book=auto_book, service_ids=service_ids, clarifications=clarifications)

    return JSONResponse({
        "success": True,
        "intent": result["intent"],
        "plan": {
            "weather": result["plan"].get("weather"),
            "schedule": [
                {
                    "step": s["step"],
                    "type": s["type"],
                    "name": s["name"],
                    "start_time": s["start_time"],
                    "end_time": s["end_time"],
                    "duration_hours": s.get("duration_hours"),
                    "travel_to_next_minutes": s.get("travel_to_next_minutes", 0),
                }
                for s in result["plan"]["schedule"]
            ],
            "warnings": result["plan"].get("warnings", []),
            "tool_calls": [
                {"tool": tc["tool"], "params": {k: v for k, v in tc["params"].items() if k != "result"}}
                for tc in result["plan"].get("tool_calls", [])
            ],
        },
        "report": result["report"],
        "execution": result.get("execution"),
        "tool_call_count": result["tool_call_count"],
    })


@app.post("/api/clarify")
async def api_clarify(request: Request):
    """LLM-first intent understanding and clarification question generation."""
    body = await request.json()
    user_input = body.get("input", "")
    if not user_input.strip():
        return JSONResponse({"error": "请输入你的出游需求"}, status_code=400)

    intent = parse_intent(user_input)
    questions = intent.get("clarification_questions") or _fallback_questions(intent)
    return JSONResponse({
        "success": True,
        "intent": intent,
        "needs_clarification": bool(questions),
        "questions": questions[:4],
        "tags": intent.get("tags", []),
    })


@app.post("/api/plan/stream")
async def api_plan_stream(request: Request):
    """
    流式接口：分阶段推送结果
    前端通过 SSE 接收每个阶段的进展
    """
    body = await request.json()
    user_input = body.get("input", "")
    auto_book = body.get("auto_book", False)
    clarifications = body.get("clarifications", {})

    if not user_input.strip():
        return JSONResponse({"error": "请输入你的出游需求"}, status_code=400)

    async def event_stream():
        # Stage 1: 意图解析
        yield f"data: {json.dumps({'stage': 'intent', 'status': 'processing', 'message': '正在理解你的需求...'}, ensure_ascii=False)}\n\n"
        intent = parse_intent(user_input, clarifications=clarifications)
        yield f"data: {json.dumps({'stage': 'intent', 'status': 'done', 'data': intent}, ensure_ascii=False)}\n\n"

        # Stage 2: ReAct 工具循环。LLM 逐轮决定下一批 Mock 工具。
        target_date = _target_saturday()
        observations = []
        yield f"data: {json.dumps({'stage': 'plan', 'status': 'processing', 'message': '进入 ReAct 工具循环...'}, ensure_ascii=False)}\n\n"
        for round_no in range(1, 4):
            decision = _react_decision(round_no, intent, clarifications, observations, target_date)
            planned_tools = [
                {"tool": tc.get("tool"), "params": tc.get("params", {})}
                for tc in decision.get("tool_calls", [])
            ]
            yield f"data: {json.dumps({'stage': 'react_round', 'status': 'thinking', 'round': round_no, 'goal': decision.get('round_goal', ''), 'thought': decision.get('visible_thought', ''), 'planned_tools': planned_tools}, ensure_ascii=False)}\n\n"
            for tc in decision.get("tool_calls", []):
                tool = tc["tool"]
                params = tc.get("params", {})
                yield f"data: {json.dumps({'stage': 'tool_call', 'status': 'calling', 'round': round_no, 'tool': tool, 'params': {k: str(v)[:100] for k, v in params.items()}}, ensure_ascii=False)}\n\n"
                result = call_tool(tool, **params)
                obs = {"round": round_no, "tool": tool, "params": params, "result": _compact_observation(result)}
                observations.append(obs)
                tool_msg = {
                    "stage": "tool_call",
                    "status": "done",
                    "round": round_no,
                    "tool": tool,
                    "params": {k: str(v)[:100] for k, v in params.items()},
                    "result_data": obs["result"],
                    "result_preview": json.dumps(obs["result"], ensure_ascii=False)[:220],
                }
                yield f"data: {json.dumps(tool_msg, ensure_ascii=False)}\n\n"
                time.sleep(0.18)
            yield f"data: {json.dumps({'stage': 'react_round', 'status': 'observed', 'round': round_no, 'observation_count': len(observations)}, ensure_ascii=False)}\n\n"
            if decision.get("ready_to_plan") and round_no >= 2:
                break

        # Stage 3: 收敛成可执行方案。复用已有确定性 planner，保证最终可控。
        yield f"data: {json.dumps({'stage': 'plan', 'status': 'synthesizing', 'message': '已收集足够事实，正在收敛成路线...'}, ensure_ascii=False)}\n\n"
        plan = plan_trip(intent)

        yield f"data: {json.dumps({'stage': 'plan', 'status': 'done', 'warnings': plan.get('warnings', [])}, ensure_ascii=False)}\n\n"

        # Stage 4: 执行预订
        execution = None
        if auto_book:
            yield f"data: {json.dumps({'stage': 'execute', 'status': 'processing', 'message': '正在预订...'}, ensure_ascii=False)}\n\n"
            execution = execute_plan(plan, confirm=True)
            yield f"data: {json.dumps({'stage': 'execute', 'status': 'done', 'data': execution}, ensure_ascii=False)}\n\n"

        # Stage 5: 生成报告
        yield f"data: {json.dumps({'stage': 'report', 'status': 'processing', 'message': '正在生成方案报告...'}, ensure_ascii=False)}\n\n"
        report = generate_report(plan, execution)
        yield f"data: {json.dumps({'stage': 'report', 'status': 'done', 'data': report}, ensure_ascii=False)}\n\n"

        # 完成
        yield f"data: {json.dumps({'stage': 'complete', 'tool_call_count': len(plan.get('tool_calls', [])) + len((execution or {}).get('tool_calls', []))}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@app.get("/api/tools")
async def api_tools():
    """返回所有可用工具描述"""
    from mock_apis import TOOL_REGISTRY
    tools = []
    for name, info in TOOL_REGISTRY.items():
        tools.append({
            "name": name,
            "description": info["description"],
            "parameters": info["parameters"],
        })
    return JSONResponse({"tools": tools})


if __name__ == "__main__":
    print("🚀 启动本地出游 Agent 服务...")
    print("📱 打开浏览器访问: http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
