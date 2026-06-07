"""
FastAPI 服务端 —— ReAct Agent 主流程与 HTTP 接口
一键启动: python app.py
"""

import datetime
import json
import os
import re
import sys
import time
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent import parse_intent, plan_trip, execute_plan, generate_report
from llm_client import LLMUnavailable, chat_json, llm_enabled
from mock_apis import call_tool, TOOL_REGISTRY
from prompts import REACT_SYSTEM
from react_runtime import execute_tool_calls_parallel, public_plan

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

SUB_TYPE_ALIASES = {
    "activity": "play",
    "attraction": "play",
    "walk": "play",
    "citywalk": "play",
    "restaurant": "eat",
    "dining": "eat",
    "food": "eat",
    "cafe": "extra",
    "coffee": "extra",
    "dessert": "extra",
    "甜品": "extra",
    "咖啡": "extra",
}

CATEGORY_ALIASES = {
    "dessert": "甜品",
    "cafe": "咖啡",
    "coffee": "咖啡",
    "restaurant": "eat",
    "dining": "eat",
    "activity": "play",
    "citywalk": "citywalk",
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
                for k in (
                    "poi_id", "name", "sub_type", "category", "rating", "avg_price", "price",
                    "queue_wait_minutes", "avg_visit_hours", "avg_dining_hours"
                )
                if isinstance(item, dict) and k in item
            }
            for item in result[:4]
        ]
    if isinstance(result, dict):
        compact = {
            k: result.get(k)
            for k in (
                "found", "poi_id", "name", "sub_type", "category", "available", "reason",
                "type", "queue_wait_minutes", "distance_km", "duration_minutes", "condition", "tip", "error"
            )
            if k in result
        }
        poi = result.get("poi")
        if isinstance(poi, dict):
            for k in (
                "poi_id", "name", "sub_type", "category", "rating", "avg_price", "price",
                "queue_wait_minutes", "avg_visit_hours", "avg_dining_hours"
            ):
                if k in poi:
                    compact.setdefault(k, poi.get(k))
        return compact
    return result


def _normalize_sub_type(value: str) -> str:
    raw = (value or "").strip()
    return SUB_TYPE_ALIASES.get(raw.lower(), raw)


def _normalize_tags(value) -> list[str] | None:
    if value is None or value == "":
        return None
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    return [v for v in re.split(r"[,，/、\s]+", str(value)) if v]


def _coerce_int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _coerce_float(value, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _extract_observed_pois(observations: list[dict]) -> list[dict]:
    pois = {}
    for obs in observations:
        result = obs.get("result")
        items = result if isinstance(result, list) else [result]
        for item in items:
            if not isinstance(item, dict):
                continue
            poi = item.get("poi") if isinstance(item.get("poi"), dict) else item
            poi_id = poi.get("poi_id")
            if not poi_id:
                continue
            merged = dict(pois.get(poi_id, {}))
            merged.update(poi)
            pois[poi_id] = merged
    return list(pois.values())


def _extract_poi_ids(observations: list[dict]) -> dict[str, str]:
    ids = {}
    for poi in _extract_observed_pois(observations):
        name = poi.get("name")
        poi_id = poi.get("poi_id")
        if name and poi_id:
            ids[name] = poi_id
    return ids


def _poi_id_from_value(value, observations: list[dict]) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if re.match(r"^(attr|rest|extra|play)_\d+$", text):
        return text
    for poi in _extract_observed_pois(observations):
        name = str(poi.get("name", "")).lower()
        if text.lower() in name or name in text.lower():
            return poi.get("poi_id")
    return None


def _intent_role_for_name(name: str, intent: dict) -> str:
    lower_name = (name or "").lower()
    for named in intent.get("named_pois", []):
        if not isinstance(named, dict):
            continue
        needle = str(named.get("name", "")).lower()
        if needle and (needle in lower_name or lower_name in needle):
            role = named.get("role", "")
            if role == "restaurant":
                return "eat"
            if role == "activity":
                return "play"
            if role == "dessert":
                return "extra"
    return ""


def _role_from_observed_poi(poi: dict, intent: dict) -> str:
    named_role = _intent_role_for_name(poi.get("name", ""), intent)
    if named_role:
        return named_role
    if poi.get("sub_type") == "eat":
        return "eat"
    category = str(poi.get("category", "")).lower()
    name = str(poi.get("name", "")).lower()
    raw = str(intent.get("raw_input", "")).lower()
    if poi.get("sub_type") == "play":
        return "play"
    if "citywalk" in category or "漫步" in name or ("citywalk" in raw and poi.get("sub_type") == "extra"):
        return "play"
    return "extra"


def _observed_by_role(observations: list[dict], intent: dict) -> dict[str, list[dict]]:
    by_role = {"play": [], "eat": [], "extra": []}
    seen = set()
    for poi in _extract_observed_pois(observations):
        poi_id = poi.get("poi_id")
        if poi_id in seen:
            continue
        seen.add(poi_id)
        role = _role_from_observed_poi(poi, intent)
        by_role.setdefault(role, []).append(poi)
    for role in by_role:
        by_role[role].sort(key=lambda p: p.get("rating", 0), reverse=True)
    return by_role


def _checked_availability_ids(observations: list[dict]) -> set[str]:
    checked = set()
    for obs in observations:
        if obs.get("tool") != "check_availability":
            continue
        params = obs.get("params", {})
        result = obs.get("result")
        poi_id = params.get("poi_id")
        if isinstance(result, dict):
            poi_id = result.get("poi_id") or poi_id
        if poi_id:
            checked.add(poi_id)
    return checked


def _availability_by_id(observations: list[dict]) -> dict[str, dict]:
    availability = {}
    for obs in observations:
        if obs.get("tool") != "check_availability":
            continue
        result = obs.get("result")
        if not isinstance(result, dict):
            continue
        poi_id = result.get("poi_id") or obs.get("params", {}).get("poi_id")
        if poi_id:
            availability[poi_id] = result
    return availability


def _needs_unavailable_alternative(role: str, by_role: dict[str, list[dict]], availability: dict[str, dict]) -> bool:
    candidates = by_role.get(role, [])
    if not candidates:
        return False
    checked = [
        availability[p["poi_id"]]
        for p in candidates
        if p.get("poi_id") in availability
    ]
    return bool(checked) and all(not item.get("available") for item in checked)


def _search_params_for_role(role: str, intent: dict) -> dict:
    raw = str(intent.get("raw_input", "")).lower()
    params = {
        "city": intent.get("city", "上海"),
        "sub_type": role,
        "suitable_for": intent.get("suitable_for", ""),
    }
    if intent.get("has_kids"):
        params["kid_friendly"] = True
    if role == "eat" and intent.get("has_diet_person"):
        params["diet_friendly"] = True
    if role == "play" and any(k in raw for k in ("citywalk", "漫步", "街区", "逛")):
        params["tags"] = ["citywalk"]
    if role == "eat" and any(k in raw for k in ("烧烤", "烤肉")):
        params["keyword"] = "烧烤"
    if role == "eat" and any(k in raw for k in ("火锅",)):
        params["keyword"] = "火锅"
    if role == "extra" and any(k in raw for k in ("甜品", "咖啡", "cafe", "下午茶")):
        params["keyword"] = "咖啡 甜品"
    for named in intent.get("named_pois", []):
        if not isinstance(named, dict):
            continue
        if role == "extra" and named.get("role") == "dessert":
            params.setdefault("keyword", "咖啡 甜品")
        if role == "eat" and named.get("role") == "restaurant":
            name = str(named.get("name", ""))
            if "烧烤" in name or "烤肉" in name:
                params.setdefault("keyword", "烧烤")
    return {k: v for k, v in params.items() if v not in ("", None)}


def _alternative_search_params_for_role(role: str, intent: dict) -> dict:
    params = _search_params_for_role(role, intent)
    # When a required named POI is unavailable, broaden the search to find a
    # feasible substitute instead of repeating the exact unavailable category.
    params.pop("keyword", None)
    if role == "play":
        params.pop("tags", None)
    return params


def _normalize_tool_call(tool: str, params: dict, intent: dict, observations: list[dict], target_date: str) -> dict | None:
    params = dict(params or {})
    city = str(params.get("city") or intent.get("city") or "上海")
    num_people = _coerce_int(params.get("num_people"), int(intent.get("num_people") or 2))

    if tool == "get_weather":
        return {"city": city, "date": str(params.get("date") or target_date)}

    if tool == "resolve_poi":
        name = str(params.get("name") or params.get("query") or "").strip()
        if not name:
            return None
        return {"name": name, "city": city}

    if tool == "search_pois":
        normalized = {"city": city}
        sub_type = _normalize_sub_type(str(params.get("sub_type") or params.get("type") or ""))
        if sub_type:
            normalized["sub_type"] = sub_type
        if params.get("keyword"):
            normalized["keyword"] = str(params["keyword"])
        tags = _normalize_tags(params.get("tags"))
        if tags:
            normalized["tags"] = tags
        if params.get("suitable_for") or intent.get("suitable_for"):
            normalized["suitable_for"] = str(params.get("suitable_for") or intent.get("suitable_for"))
        if params.get("budget_max") or intent.get("budget_per_person"):
            normalized["budget_max"] = _coerce_int(params.get("budget_max"), int(intent.get("budget_per_person") or 0))
        for key in ("kid_friendly", "diet_friendly"):
            if key in params:
                normalized[key] = bool(params[key])
        return normalized

    if tool == "search_nearby":
        anchor = _poi_id_from_value(params.get("anchor_poi_id") or params.get("poi_id") or params.get("anchor"), observations)
        if not anchor:
            return None
        category = str(params.get("category") or params.get("keyword") or "").strip()
        category = CATEGORY_ALIASES.get(category.lower(), category)
        normalized = {
            "anchor_poi_id": anchor,
            "category": category,
            "radius_km": _coerce_float(params.get("radius_km"), 2.0),
        }
        tags = _normalize_tags(params.get("tags"))
        if tags:
            normalized["tags"] = tags
        return normalized

    if tool == "check_availability":
        poi_id = _poi_id_from_value(params.get("poi_id") or params.get("name"), observations)
        if not poi_id:
            return None
        return {"poi_id": poi_id, "date": str(params.get("date") or target_date), "num_people": num_people}

    if tool == "get_distance":
        origin = _poi_id_from_value(params.get("origin_poi_id") or params.get("origin") or params.get("from"), observations)
        dest = _poi_id_from_value(params.get("dest_poi_id") or params.get("destination") or params.get("to"), observations)
        if not origin or not dest or origin == dest:
            return None
        return {"origin_poi_id": origin, "dest_poi_id": dest, "mode": str(params.get("mode") or "walking")}

    if tool == "list_extra_services":
        return {}

    return None


def _fallback_react_decision(round_no: int, intent: dict, observations: list[dict], target_date: str) -> dict:
    city = intent.get("city", "上海")
    num_people = intent.get("num_people", 2)
    if round_no == 1:
        calls = [{"tool": "get_weather", "params": {"city": city, "date": target_date}}]
        named_pois = [n for n in intent.get("named_pois", []) if isinstance(n, dict) and n.get("name")]
        if named_pois:
            for named in named_pois[:3]:
                calls.append({"tool": "resolve_poi", "params": {"name": named.get("name", ""), "city": city}})
        else:
            calls.extend([
                {"tool": "search_pois", "params": _search_params_for_role("play", intent)},
                {"tool": "search_pois", "params": _search_params_for_role("eat", intent)},
                {"tool": "search_pois", "params": _search_params_for_role("extra", intent)},
            ])
        return {
            "round_goal": "确认基础事实",
            "visible_thought": "先确认天气，并把用户点名地点或基础候选查出来。",
            "tool_calls": calls[:4],
            "ready_to_plan": False,
        }

    by_role = _observed_by_role(observations, intent)
    checked_ids = _checked_availability_ids(observations)
    availability = _availability_by_id(observations)

    if round_no == 2:
        calls = []
        roles_with_candidates = set()
        for role in ("play", "eat", "extra"):
            candidates = by_role.get(role, [])
            if candidates:
                roles_with_candidates.add(role)
            unchecked = [p for p in candidates if p.get("poi_id") not in checked_ids]
            if unchecked:
                calls.append({
                    "tool": "check_availability",
                    "params": {"poi_id": unchecked[0]["poi_id"], "date": target_date, "num_people": num_people},
                })
            else:
                calls.append({
                    "tool": "search_pois",
                    "params": _search_params_for_role(role, intent),
                })
        eat_anchor = by_role.get("eat", [{}])[0].get("poi_id") if by_role.get("eat") else None
        if eat_anchor and len(calls) < 4 and not by_role.get("extra"):
            calls.append({"tool": "search_nearby", "params": {"anchor_poi_id": eat_anchor, "category": "甜品", "radius_km": 2.0}})
        for role in ("play", "eat"):
            if role in roles_with_candidates and len(calls) < 4:
                calls.append({"tool": "search_pois", "params": _search_params_for_role(role, intent)})
        return {
            "round_goal": "补齐可用性和缺失候选",
            "visible_thought": "已有候选后先核验是否可用；还缺的环节继续搜索，而不是按固定顺序硬排。",
            "tool_calls": calls[:4],
            "ready_to_plan": False,
        }

    play = (by_role.get("play") or [None])[0]
    rest = (by_role.get("eat") or [None])[0]
    extra = (by_role.get("extra") or [None])[0]
    calls = []
    for role in ("play", "eat", "extra"):
        if _needs_unavailable_alternative(role, by_role, availability):
            calls.append({
                "tool": "search_pois",
                "params": _alternative_search_params_for_role(role, intent),
            })
    if play and rest:
        calls.append({"tool": "get_distance", "params": {"origin_poi_id": play["poi_id"], "dest_poi_id": rest["poi_id"], "mode": "walking"}})
    if rest and extra:
        calls.append({"tool": "get_distance", "params": {"origin_poi_id": rest["poi_id"], "dest_poi_id": extra["poi_id"], "mode": "walking"}})
    for poi in (play, rest, extra):
        if poi and poi.get("poi_id") not in checked_ids and len(calls) < 3:
            calls.append({"tool": "check_availability", "params": {"poi_id": poi["poi_id"], "date": target_date, "num_people": num_people}})
    calls.append({"tool": "list_extra_services", "params": {}})
    return {
        "round_goal": "计算路线并补齐服务",
        "visible_thought": "地点和排队信息基本够了，最后核算站点间通勤，并确认可以一键执行的服务。",
        "tool_calls": calls[:4],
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
            timeout=float(os.getenv("LLM_REACT_TIMEOUT", "4")),
        )
        calls = []
        for call in decision.get("tool_calls", [])[:4]:
            tool = call.get("tool")
            params = call.get("params") or {}
            if tool in REACT_ALLOWED_TOOLS and isinstance(params, dict):
                normalized = _normalize_tool_call(tool, params, intent, observations, target_date)
                if normalized is not None:
                    calls.append({"tool": tool, "params": normalized})
        if not calls:
            return _fallback_react_decision(round_no, intent, observations, target_date)
        decision["tool_calls"] = calls
        return decision
    except (LLMUnavailable, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return _fallback_react_decision(round_no, intent, observations, target_date)


def _as_items(value):
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _collect_react_evidence(raw_observations: list[dict]) -> dict:
    evidence = {
        "weather": {},
        "pois": {},
        "availability": {},
        "distances": {},
        "services": [],
        "unknown_pois": [],
        "errors": [],
        "tool_calls": [],
    }

    for obs in raw_observations:
        tool = obs.get("tool")
        params = obs.get("params", {})
        result = obs.get("result")
        evidence["tool_calls"].append({
            "tool": tool,
            "params": params,
            "result": _compact_observation(result),
        })

        if tool == "get_weather" and isinstance(result, dict):
            evidence["weather"] = result
            continue

        if isinstance(result, dict) and result.get("error"):
            evidence["errors"].append({
                "tool": tool,
                "params": params,
                "error": result.get("error"),
            })
            continue

        if tool == "resolve_poi" and isinstance(result, dict) and not result.get("found"):
            evidence["unknown_pois"].append({
                "query": result.get("query") or params.get("name"),
                "reason": result.get("reason", "mock 数据未收录"),
                "fallback_strategy": result.get("fallback_strategy", "search_similar"),
            })
            continue

        if tool == "check_availability" and isinstance(result, dict):
            poi_id = result.get("poi_id") or params.get("poi_id")
            if poi_id:
                evidence["availability"][poi_id] = result
            continue

        if tool == "get_distance" and isinstance(result, dict):
            origin = params.get("origin_poi_id")
            dest = params.get("dest_poi_id")
            if origin and dest:
                evidence["distances"][(origin, dest)] = result
            continue

        if tool == "list_extra_services" and isinstance(result, list):
            evidence["services"] = result
            continue

        for item in _as_items(result):
            if not isinstance(item, dict):
                continue
            poi = item.get("poi") if isinstance(item.get("poi"), dict) else item
            poi_id = poi.get("poi_id")
            if poi_id:
                merged = dict(evidence["pois"].get(poi_id, {}))
                merged.update(poi)
                evidence["pois"][poi_id] = merged

    return evidence


def _named_role_map(intent: dict) -> dict[str, str]:
    roles = {}
    for named in intent.get("named_pois", []):
        if isinstance(named, dict) and named.get("name"):
            roles[named["name"].lower()] = named.get("role", "")
    return roles


def _role_for_poi(poi: dict, role_map: dict[str, str]) -> str:
    name = (poi.get("name") or "").lower()
    aliases = [a.lower() for a in poi.get("aliases", [])]
    for needle, role in role_map.items():
        if needle in name or any(needle in alias or alias in needle for alias in aliases):
            if role == "activity":
                return "play"
            if role == "restaurant":
                return "eat"
            if role == "dessert":
                return "extra"

    if poi.get("sub_type") == "eat":
        return "eat"
    tags = set(poi.get("tags", []))
    category = str(poi.get("category", "")).lower()
    if "citywalk" in tags or "citywalk" in category:
        return "play"
    if poi.get("sub_type") == "play":
        return "play"
    return "extra"


def _availability_ok(evidence: dict, poi_id: str) -> bool:
    avail = evidence["availability"].get(poi_id)
    return True if not avail else bool(avail.get("available"))


def _pick_poi(candidates: list[dict], evidence: dict, prefer_required: bool = False) -> dict | None:
    if not candidates:
        return None
    available = [p for p in candidates if _availability_ok(evidence, p["poi_id"])]
    pool = available or candidates
    return sorted(pool, key=lambda p: (p.get("rating", 0), -p.get("queue_wait_minutes", 0)), reverse=True)[0]


def _pick_play_poi(candidates: list[dict], evidence: dict, intent: dict) -> dict | None:
    if not candidates:
        return None
    raw = intent.get("raw_input", "")
    pool = [p for p in candidates if _availability_ok(evidence, p["poi_id"])] or candidates
    if re.search(r"citywalk|Citywalk|漫步|街区|逛", raw):
        citywalk = [
            p for p in pool
            if "citywalk" in p.get("tags", []) or "citywalk" in str(p.get("category", "")).lower()
        ]
        if citywalk:
            pool = citywalk
    if intent.get("time_window_hours", 3) <= 3:
        short = [p for p in pool if float(p.get("avg_visit_hours", 1.0)) <= 2.0]
        if short:
            pool = short
    return sorted(pool, key=lambda p: p.get("rating", 0), reverse=True)[0]


def _duration_for(role: str, poi: dict, intent: dict) -> float:
    if role == "play":
        duration = float(poi.get("avg_visit_hours", 1.2))
        if intent.get("time_window_hours", 3) <= 3:
            return min(duration, 0.75 if "citywalk" in [*poi.get("tags", []), str(poi.get("category", "")).lower()] else 1.0)
        return min(duration, 2.0)
    if role == "eat":
        return min(float(poi.get("avg_dining_hours", 1.0)), 1.0 if intent.get("time_window_hours", 3) <= 3 else 1.5)
    return min(float(poi.get("avg_visit_hours", 0.6)), 0.6 if intent.get("time_window_hours", 3) <= 3 else 1.0)


def _format_time(hour_float: float) -> str:
    hour = int(hour_float)
    minute = int(round((hour_float - hour) * 60))
    if minute >= 60:
        hour += 1
        minute -= 60
    return f"{hour:02d}:{minute:02d}"


def _travel_minutes(evidence: dict, origin_id: str, dest_id: str, default: int = 10) -> int:
    dist = evidence["distances"].get((origin_id, dest_id)) or evidence["distances"].get((dest_id, origin_id))
    if isinstance(dist, dict) and dist.get("duration_minutes"):
        return int(dist["duration_minutes"])
    return default


def _plan_from_react_observations(intent: dict, raw_observations: list[dict], target_date: str) -> dict | None:
    """Build the final plan from facts gathered by the ReAct loop, not from the fixed plan_trip pipeline."""
    evidence = _collect_react_evidence(raw_observations)
    role_map = _named_role_map(intent)
    by_role = {"play": [], "eat": [], "extra": []}

    for poi in evidence["pois"].values():
        role = _role_for_poi(poi, role_map)
        if role in by_role:
            by_role[role].append(poi)

    selected_play = _pick_play_poi(by_role["play"], evidence, intent)
    selected_rest = _pick_poi(by_role["eat"], evidence)
    selected_extra = _pick_poi([p for p in by_role["extra"] if p.get("poi_id") != (selected_play or {}).get("poi_id")], evidence)

    if not selected_rest or not (selected_play or selected_extra):
        return None

    ordered = []
    if selected_play:
        ordered.append(("play", selected_play))
    ordered.append(("eat", selected_rest))
    if selected_extra:
        ordered.append(("extra", selected_extra))

    current_time = float(int(intent.get("start_time", "14:00").split(":")[0]))
    try:
        h, m = map(int, intent.get("start_time", "14:00").split(":"))
        current_time = h + m / 60
    except (ValueError, TypeError):
        current_time = 14.0
    start_time_value = current_time

    schedule = []
    warnings = []
    evidence_notes = []
    recovery_actions = []
    num_people = intent.get("num_people", 2)

    weather = evidence["weather"]
    if weather:
        evidence_notes.append(f"天气：{weather.get('condition')}，{weather.get('tip', '')}")
    for unknown in evidence["unknown_pois"]:
        msg = f"{unknown.get('query')}：{unknown.get('reason')}，已转为替代搜索"
        evidence_notes.append(msg)
        warnings.append(f"ℹ️ {msg}")
        recovery_actions.append(f"库外门店「{unknown.get('query')}」不编造事实，改用同偏好 Mock 候选继续规划")
    for error in evidence["errors"]:
        warnings.append(f"⚠️ {error.get('tool')} 工具返回异常：{error.get('error')}")
        recovery_actions.append(f"{error.get('tool')} 异常时保留已收集 observation，并用兜底候选继续收敛")
    for poi_id, avail in evidence["availability"].items():
        if avail.get("available") is not False:
            continue
        poi = evidence["pois"].get(poi_id, {})
        poi_name = poi.get("name") or poi_id
        warning = f"⚠️ {poi_name}：{avail.get('reason', '当前不可用')}"
        if warning not in warnings:
            warnings.append(warning)
            evidence_notes.append(warning)
        recovery_actions.append(f"{poi_name} 不可用，继续使用同类可执行候选完成路线")

    for idx, (role, poi) in enumerate(ordered, start=1):
        duration = _duration_for(role, poi, intent)
        start = _format_time(current_time)
        end_time = current_time + duration
        end = _format_time(end_time)
        next_item = ordered[idx] if idx < len(ordered) else None
        travel = _travel_minutes(evidence, poi["poi_id"], next_item[1]["poi_id"]) if next_item else 0

        avail = evidence["availability"].get(poi["poi_id"])
        detail = dict(poi)
        if avail:
            detail["_avail"] = avail
            if avail.get("queue_wait_minutes") is not None:
                detail["queue_wait_minutes"] = avail["queue_wait_minutes"]
                evidence_notes.append(f"{poi['name']}：排队约{avail['queue_wait_minutes']}分钟")
                if int(avail["queue_wait_minutes"]) >= 25:
                    recovery_actions.append(f"{poi['name']} 排队偏久，提示提前到达或使用代排队服务")
            if not avail.get("available"):
                warning = f"⚠️ {poi['name']}：{avail.get('reason', '当前不可用')}"
                warnings.append(warning)
                evidence_notes.append(warning)
                recovery_actions.append(f"{poi['name']} 当前不可用，保留 warning 并从同类候选中选择可执行替代")

        schedule.append({
            "step": idx,
            "type": role,
            "name": poi["name"],
            "poi_id": poi["poi_id"],
            "start_time": start,
            "end_time": end,
            "duration_hours": duration,
            "travel_to_next_minutes": travel,
            "detail": detail,
        })
        current_time = end_time + travel / 60

    total_window = current_time - start_time_value
    if total_window > intent.get("time_window_hours", 3) + 0.25:
        warnings.append(f"⏰ ReAct 方案预计约{total_window:.1f}小时，略超出用户窗口，建议现场压缩第一站停留")
        recovery_actions.append("总时长略超窗口，建议压缩第一站停留或在分享确认页替换备选点")

    alternatives = {
        "attractions": [p for p in by_role["play"] if selected_play and p["poi_id"] != selected_play["poi_id"]][:2],
        "restaurants": [p for p in by_role["eat"] if p["poi_id"] != selected_rest["poi_id"]][:2],
        "extras": [p for p in by_role["extra"] if selected_extra and p["poi_id"] != selected_extra["poi_id"]][:2],
    }

    return {
        "intent": intent,
        "target_date": target_date,
        "weather": weather,
        "schedule": schedule,
        "alternatives": alternatives,
        "warnings": warnings,
        "extra_services_available": evidence["services"],
        "tool_calls": evidence["tool_calls"],
        "distances": {f"{a}->{b}": v for (a, b), v in evidence["distances"].items()},
        "react_observations": [_compact_observation(obs.get("result")) for obs in raw_observations],
        "evidence_notes": evidence_notes,
        "recovery_actions": recovery_actions,
        "planner_mode": "react_observation_plan",
    }


def _run_react_agent(user_input: str, auto_book: bool = False, service_ids: list[str] = None, clarifications: dict | None = None) -> dict:
    clarifications = clarifications or {}
    intent = parse_intent(user_input, clarifications=clarifications)
    target_date = _target_saturday()
    observations = []
    raw_observations = []

    for round_no in range(1, 4):
        decision = _react_decision(round_no, intent, clarifications, observations, target_date)
        round_observations, round_raw_observations = execute_tool_calls_parallel(round_no, decision.get("tool_calls", []), _compact_observation)
        observations.extend(round_observations)
        raw_observations.extend(round_raw_observations)
        if decision.get("ready_to_plan") and round_no >= 2:
            break

    plan = _plan_from_react_observations(intent, raw_observations, target_date)
    if plan is None:
        plan = plan_trip(intent)
        plan["planner_mode"] = "fallback_plan_trip"
        plan["react_observations"] = observations
        plan["warnings"] = [
            "⚠️ ReAct observation 不足以生成完整路线，已回退到确定性 planner 保证演示成功",
            *plan.get("warnings", []),
        ]
        plan["recovery_actions"] = [
            "ReAct observation 不足时切换到确定性 planner，保证端到端 Pass@1",
            *plan.get("recovery_actions", []),
        ]

    execution = None
    if auto_book:
        execution = execute_plan(plan, confirm=True, service_ids=service_ids or intent.get("extra_services", []))

    report = generate_report(plan, execution)
    return {
        "success": True,
        "intent": intent,
        "plan": plan,
        "execution": execution,
        "report": report,
        "tool_call_count": len(plan.get("tool_calls", [])) + len((execution or {}).get("tool_calls", [])),
        "planner_mode": plan.get("planner_mode"),
    }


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

    # 完整执行 ReAct Agent。旧的 Intent -> Plan -> Execute -> Report 只保留为 fallback。
    result = _run_react_agent(user_input, auto_book=auto_book, service_ids=service_ids, clarifications=clarifications)

    return JSONResponse({
        "success": True,
        "intent": result["intent"],
        "plan": public_plan(result["plan"]),
        "report": result["report"],
        "execution": result.get("execution"),
        "tool_call_count": result["tool_call_count"],
    })


@app.post("/api/execute")
async def api_execute(request: Request):
    """Execute an already generated public plan through backend Mock tools."""
    body = await request.json()
    plan = body.get("plan") or {}
    service_ids = body.get("service_ids", [])
    if not plan.get("schedule"):
        return JSONResponse({"error": "缺少可执行方案"}, status_code=400)
    execution = execute_plan(plan, confirm=True, service_ids=service_ids)
    return JSONResponse({"success": True, "execution": execution})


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
        raw_observations = []
        yield f"data: {json.dumps({'stage': 'plan', 'status': 'processing', 'message': '进入 ReAct 工具循环...'}, ensure_ascii=False)}\n\n"
        for round_no in range(1, 4):
            decision = _react_decision(round_no, intent, clarifications, observations, target_date)
            planned_tools = [
                {"tool": tc.get("tool"), "params": tc.get("params", {})}
                for tc in decision.get("tool_calls", [])
            ]
            parallel_group = f"round-{round_no}"
            yield f"data: {json.dumps({'stage': 'react_round', 'status': 'thinking', 'round': round_no, 'goal': decision.get('round_goal', ''), 'thought': decision.get('visible_thought', ''), 'planned_tools': planned_tools, 'parallel_group': parallel_group}, ensure_ascii=False)}\n\n"
            tool_calls = decision.get("tool_calls", [])
            for tc in tool_calls:
                tool = tc["tool"]
                params = tc.get("params", {})
                yield f"data: {json.dumps({'stage': 'tool_call', 'status': 'calling', 'round': round_no, 'parallel_group': parallel_group, 'parallel': len(tool_calls) > 1, 'tool': tool, 'params': {k: str(v)[:100] for k, v in params.items()}}, ensure_ascii=False)}\n\n"
            round_observations, round_raw_observations = execute_tool_calls_parallel(round_no, tool_calls, _compact_observation)
            for obs, raw_obs in zip(round_observations, round_raw_observations):
                observations.append(obs)
                raw_observations.append(raw_obs)
                tool = obs["tool"]
                params = obs.get("params", {})
                tool_msg = {
                    "stage": "tool_call",
                    "status": "done",
                    "round": round_no,
                    "parallel_group": parallel_group,
                    "parallel": len(tool_calls) > 1,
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

        # Stage 3: 收敛成可执行方案。主路径只使用 ReAct 循环返回的 observation。
        yield f"data: {json.dumps({'stage': 'plan', 'status': 'synthesizing', 'message': 'ReAct observation 已收集完成，正在基于工具事实收敛成路线...'}, ensure_ascii=False)}\n\n"
        plan = _plan_from_react_observations(intent, raw_observations, target_date)
        if plan is None:
            plan = plan_trip(intent)
            plan["planner_mode"] = "fallback_plan_trip"
            plan["react_observations"] = observations
            plan["warnings"] = [
                "⚠️ ReAct observation 不足以生成完整路线，已回退到确定性 planner 保证演示成功",
                *plan.get("warnings", []),
            ]

        yield f"data: {json.dumps({'stage': 'plan', 'status': 'done', 'data': public_plan(plan), 'warnings': plan.get('warnings', [])}, ensure_ascii=False)}\n\n"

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
