"""
Agent shared modules —— 对齐赛题06：周末闲时活动规划

主 ReAct 编排在 app.py：Intent -> ReAct Loop -> Observation Planner -> Execute -> Report。
本文件保留意图解析、执行、报告生成，以及 plan_trip 确定性 planner 兜底。
"""

import re
import json
import datetime
import os
from mock_apis import call_tool, TOOL_REGISTRY
from llm_client import LLMUnavailable, chat_json, llm_enabled
from prompts import INTENT_SYSTEM, REPORT_SYSTEM

# ============================================================
# Stage 1: Intent 意图解析
# ============================================================

def parse_intent_rules(user_input: str) -> dict:
    """
    解析自然语言输入，提取结构化意图
    支持：家庭场景（孩子年龄/减肥约束）、朋友场景（人数/性别比）
    """
    intent = {
        "raw_input": user_input,
        "scenario": "general",       # family / friends / general
        "city": "上海",
        "time_window_hours": 5,
        "start_time": "14:00",       # 默认下午2点出发
        "budget_per_person": None,
        "num_people": 2,
        "constraints": [],
        "tags": [],
        # 人群画像
        "has_kids": False,
        "kid_age": None,
        "has_diet_person": False,
        "gender_mix": None,          # "2M2F" 等
        "suitable_for": "",
        # 需求链路
        "need_play": True,
        "need_eat": True,
        "need_extra": True,          # 额外活动
        "need_nearby": False,        # 别离家太远
        "extra_services": [],        # 蛋糕/鲜花
    }

    raw = user_input

    # === 场景识别 ===
    family_kw = ["孩子", "小孩", "宝宝", "娃", "带娃", "亲子", "儿童", "小朋友", "老婆", "媳妇", "太太", "一家"]
    friends_kw = ["朋友", "同事", "聚会", "哥们", "闺蜜", "兄弟", "伙伴", "男生", "女生"]

    if any(kw in raw for kw in family_kw):
        intent["scenario"] = "family"
        intent["suitable_for"] = "family"
        intent["has_kids"] = True
    elif any(kw in raw for kw in friends_kw):
        intent["scenario"] = "friends"
        intent["suitable_for"] = "friends"

    # === 孩子年龄 ===
    age_m = re.search(r"(?:孩子|小孩|宝宝|娃|小朋友|儿子|女儿)(\d+)岁", raw)
    if age_m:
        intent["kid_age"] = int(age_m.group(1))
    elif intent["has_kids"]:
        intent["kid_age"] = 5  # 默认

    # === 减肥/饮食约束 ===
    if any(kw in raw for kw in ["减肥", "减脂", "低卡", "健康饮食", "轻食", "瘦", "控制体重"]):
        intent["has_diet_person"] = True
        intent["constraints"].append("diet_friendly")

    # === 性别比 ===
    gender_m = re.search(r"(\d+)\s*个?\s*男[生的人].*?(\d+)\s*个?\s*女[生的人]", raw)
    if not gender_m:
        gender_m = re.search(r"(\d+)\s*个?\s*女[生的人].*?(\d+)\s*个?\s*男[生的人]", raw)
        if gender_m:
            intent["gender_mix"] = f"{gender_m.group(2)}M{gender_m.group(1)}F"
    if gender_m and not intent.get("gender_mix"):
        intent["gender_mix"] = f"{gender_m.group(1)}M{gender_m.group(2)}F"

    # === 人数（性别比优先，其次显式人数，再次默认） ===
    if intent.get("gender_mix"):
        nums = re.findall(r"(\d+)", intent["gender_mix"])
        intent["num_people"] = sum(int(n) for n in nums)
    else:
        # "总共X人" / "X个人" 优先
        total_m = re.search(r"(?:总共|一共|共)\s*(?:有)?\s*(\d+)\s*[个人口]", raw)
        people_m = re.search(r"(\d+)\s*个\s*(?:人|朋友|同事|好友)", raw)
        if total_m:
            intent["num_people"] = int(total_m.group(1))
        elif people_m:
            n = int(people_m.group(1))
            # "和3个朋友"实际是4人（含自己）
            if any(kw in raw for kw in ["和", "跟", "同"]):
                intent["num_people"] = n + 1
            else:
                intent["num_people"] = n
        elif intent["scenario"] == "family":
            intent["num_people"] = 3

    # === 时间窗口 ===
    time_m = re.search(r"(\d+)[\s~\-到至]*(\d+)?\s*[个小]?小时", raw)
    if time_m:
        t1 = int(time_m.group(1))
        t2 = int(time_m.group(2)) if time_m.group(2) else t1
        intent["time_window_hours"] = (t1 + t2) / 2

    # === 出发时间 ===
    start_m = re.search(r"(?:下午|上午)?\s*(\d{1,2})\s*[点时:：]", raw)
    if start_m:
        h = int(start_m.group(1))
        if "下午" in raw and h < 12:
            h += 12
        intent["start_time"] = f"{h:02d}:00"

    # === 预算 ===
    budget_m = re.search(r"预算[约大概]?\s*(\d+)", raw)
    if budget_m:
        intent["budget_per_person"] = int(budget_m.group(1))

    # === 城市 ===
    city_m = re.search(r"(上海|北京|广州|深圳|杭州|成都|南京|武汉|重庆|西安)", raw)
    if city_m:
        intent["city"] = city_m.group(1)

    # === 特殊约束 ===
    if any(kw in raw for kw in ["室内", "下雨", "雨天"]):
        intent["constraints"].append("prefer_indoor")
        intent["tags"].append("室内")
    if any(kw in raw for kw in ["免费", "不花钱"]):
        intent["constraints"].append("free_only")
    if any(kw in raw for kw in ["别离.*远", "别太远", "近一点", "不要太远", "离家近"]):
        intent["need_nearby"] = True
    if "离" in raw and "远" in raw:
        intent["need_nearby"] = True
    if any(kw in raw for kw in ["蛋糕", "生日"]):
        intent["extra_services"].append("svc_001")
    if any(kw in raw for kw in ["鲜花", "花束", "花"]):
        intent["extra_services"].append("svc_002")

    # 常见中文模糊时长兜底
    if "两三小时" in raw or "两三个小时" in raw:
        intent["time_window_hours"] = 2.5

    return intent


def _parse_time_window(value) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if not value:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", str(value))
    return float(m.group(1)) if m else None


def _normalize_llm_question(q: dict) -> dict | None:
    options = q.get("options") or []
    normalized = []
    for opt in options[:4]:
        if isinstance(opt, str):
            normalized.append({"label": opt, "description": ""})
        elif isinstance(opt, dict) and opt.get("label"):
            normalized.append({
                "label": str(opt.get("label", ""))[:24],
                "description": str(opt.get("description", ""))[:60],
            })
    if not q.get("id") or not q.get("question") or not normalized:
        return None
    return {
        "id": str(q["id"])[:40],
        "question": str(q["question"])[:80],
        "options": normalized,
    }


def _as_list(value) -> list:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        return [value]
    return [str(value)]


def _append_named_poi_once(named_pois: list, name: str, role: str, required: bool) -> None:
    name = (name or "").strip(" ，,。；;")
    if not name:
        return
    for existing in named_pois:
        if not isinstance(existing, dict):
            continue
        existing_name = str(existing.get("name", ""))
        if name in existing_name or existing_name in name:
            if role and existing.get("role") in ("", "unknown", None):
                existing["role"] = role
            if len(name) > len(existing_name):
                existing["name"] = name
            existing["required"] = bool(existing.get("required") or required)
            return
    named_pois.append({"name": name, "role": role, "required": required})


def parse_intent(user_input: str, clarifications: dict | None = None) -> dict:
    """LLM-first intent parser with deterministic fallback.

    The fallback keeps the demo runnable without an API key. When an LLM key is
    configured, the model enriches the old fields with named POIs, route needs,
    and clarification questions.
    """
    intent = parse_intent_rules(user_input)
    clarifications = clarifications or {}

    # Clarification answers mean the intent stage has already happened in
    # /api/clarify. Skip a second LLM call here so the demo does not wait twice.
    if llm_enabled() and not clarifications:
        try:
            llm_result = chat_json(
                INTENT_SYSTEM,
                json.dumps({
                    "query": user_input,
                    "clarifications": clarifications,
                    "current_date": datetime.date.today().isoformat(),
                    "mock_boundary": "只能基于 Mock API 做事实判断；未知门店需要标记为未收录或待解析。",
                }, ensure_ascii=False),
                timeout=float(os.getenv("LLM_INTENT_TIMEOUT", "6")),
            )
            if isinstance(llm_result, dict):
                city = llm_result.get("city")
                if city in ("上海", "北京", "广州", "深圳", "杭州", "成都", "南京", "武汉", "重庆", "西安"):
                    intent["city"] = city
                intent["scenario"] = llm_result.get("scenario") or intent["scenario"]
                intent["suitable_for"] = intent["scenario"] if intent["scenario"] in ("friends", "family", "couple") else intent.get("suitable_for", "")
                intent["num_people"] = int(llm_result.get("num_people") or intent["num_people"] or 2)
                tw = _parse_time_window(llm_result.get("time_window_hours"))
                if tw:
                    intent["time_window_hours"] = tw
                intent["start_time"] = llm_result.get("start_time") or intent["start_time"]
                intent["hard_constraints"] = _as_list(llm_result.get("hard_constraints"))
                intent["soft_preferences"] = _as_list(llm_result.get("soft_preferences"))
                intent["named_pois"] = llm_result.get("named_pois", [])
                intent["route_needed"] = bool(llm_result.get("route_needed", True))
                intent["clarification_questions"] = [
                    q for q in (_normalize_llm_question(x) for x in llm_result.get("clarification_questions", [])) if q
                ][:4]
                intent["needs_clarification"] = bool(llm_result.get("needs_clarification") and intent["clarification_questions"])
                if llm_result.get("tags"):
                    intent["tags"] = list(dict.fromkeys(intent.get("tags", []) + _as_list(llm_result.get("tags"))))
        except (LLMUnavailable, KeyError, TypeError, ValueError, json.JSONDecodeError):
            intent["llm_fallback"] = True

    if clarifications:
        intent["clarifications"] = clarifications
        for value in clarifications.values():
            text = str(value)
            if "少排队" in text and "avoid_queue" not in intent["constraints"]:
                intent["constraints"].append("avoid_queue")
            if "必须保留" in text:
                intent["constraints"].append("must_keep_named_poi")

    # Deterministic named-entity fallback for golden demo cases.
    named_pois = list(intent.get("named_pois", []))
    raw = user_input.lower()
    if "炭萌虎" in user_input:
        _append_named_poi_once(named_pois, "炭萌虎烧烤", "restaurant", True)
    if "海底捞" in user_input:
        _append_named_poi_once(named_pois, "海底捞火锅(陆家嘴店)", "restaurant", True)
    if "迪士尼" in user_input:
        _append_named_poi_once(named_pois, "上海迪士尼乐园", "activity", True)
    if "eau" in raw:
        _append_named_poi_once(named_pois, "eau cafe 风格甜品店", "dessert", False)
    if "武康路" in user_input or "安福路" in user_input or "citywalk" in raw:
        _append_named_poi_once(named_pois, "武康路-安福路街区漫步", "activity", False)

    for pattern, role in (
        (r"(?:想吃|要吃|吃)\s*([^，,。；;]{2,18}?(?:烧烤|烤肉|火锅|餐厅|小馆|饭店))", "restaurant"),
        (r"(?:想去|要去|去|想喝|喝)\s*([^，,。；;]{2,18}?(?:咖啡店|咖啡|甜品店|甜品|cafe))", "dessert"),
    ):
        for match in re.finditer(pattern, user_input, flags=re.IGNORECASE):
            _append_named_poi_once(named_pois, match.group(1), role, required=(role == "restaurant"))
    intent["named_pois"] = named_pois
    if "两三小时" in user_input or "两三个小时" in user_input:
        intent["time_window_hours"] = 2.5

    intent.setdefault("named_pois", [])
    intent.setdefault("hard_constraints", [])
    intent.setdefault("soft_preferences", [])
    intent.setdefault("clarification_questions", [])
    intent.setdefault("needs_clarification", False)
    return intent


# ============================================================
# Fallback Planner: 确定性方案规划（三段式：玩→吃→额外活动）
# ============================================================

def plan_trip(intent: dict) -> dict:
    city = intent["city"]
    tool_calls = []
    plan = {"intent": intent, "tool_calls": [], "schedule": [], "alternatives": {}, "warnings": [], "extra_services_available": []}

    today = datetime.date.today()
    # 赛题是周六
    days_until_sat = (5 - today.weekday()) % 7
    if days_until_sat == 0 and today.weekday() != 5:
        days_until_sat = 7
    target_sat = today + datetime.timedelta(days=max(0, days_until_sat))
    target_date = target_sat.strftime("%Y-%m-%d")
    plan["target_date"] = target_date

    num_people = intent["num_people"]
    start_hour, start_min = map(int, intent["start_time"].split(":"))
    current_time = start_hour + start_min / 60

    # --- Step 1: 天气 ---
    weather = call_tool("get_weather", city=city, date=target_date)
    plan["weather"] = weather
    tool_calls.append({"tool": "get_weather", "params": {"city": city, "date": target_date}, "result": weather})

    if weather.get("condition") == "阵雨":
        if "prefer_indoor" not in intent["constraints"]:
            intent["constraints"].append("prefer_indoor")
            intent["tags"].append("室内")
        plan["warnings"].append(f"🌧 {city}当天有阵雨，已优先推荐室内活动")

    # --- Step 1.5: 解析用户明确提到的门店/地点 ---
    named_play = None
    named_rest = None
    named_extra = None
    for named in intent.get("named_pois", [])[:5]:
        name = named.get("name") if isinstance(named, dict) else str(named)
        role = named.get("role", "") if isinstance(named, dict) else ""
        if not name:
            continue
        resolved = call_tool("resolve_poi", name=name, city=city)
        tool_calls.append({"tool": "resolve_poi", "params": {"name": name, "city": city}, "result": resolved})
        if not resolved.get("found"):
            plan["warnings"].append(f"ℹ️ {name} 未收录在当前 Mock 门店库，已按偏好寻找可执行替代")
            continue
        poi = resolved.get("poi", {})
        if role == "activity":
            named_play = poi
        elif role == "dessert":
            named_extra = poi
        elif poi.get("sub_type") == "eat":
            named_rest = poi
        elif poi.get("sub_type") == "play":
            named_play = poi
        elif poi.get("sub_type") == "extra":
            # 用户提到的甜品/咖啡优先放到额外活动位；citywalk 也可承接为活动位。
            named_extra = poi

    # --- Step 2: 搜索景点（玩） ---
    search_params = {"city": city, "sub_type": "play", "suitable_for": intent["suitable_for"]}
    if intent["has_kids"]:
        search_params["kid_friendly"] = True

    attr_results = call_tool("search_pois", **search_params)
    tool_calls.append({"tool": "search_pois", "params": search_params, "result": f"找到{len(attr_results)}个景点"})

    # 先检查用户是否明确提到某景点
    explicit_attr = None
    for a in attr_results:
        name_parts = [a["name"], a["name"].replace("上海", "")]
        for part in name_parts:
            for seg in [part, part.replace("乐园", ""), part.replace("博物馆", ""), part.replace("公园", "")]:
                if len(seg) >= 2 and seg in intent["raw_input"]:
                    explicit_attr = a
                    break

    if explicit_attr:
        avail = call_tool("check_availability", poi_id=explicit_attr["poi_id"], date=target_date, num_people=num_people)
        tool_calls.append({"tool": "check_availability", "params": {"poi_id": explicit_attr["poi_id"]}, "result": avail})
        if not avail.get("available"):
            plan["warnings"].append(f"⚠️ {explicit_attr['name']}：{avail.get('reason', '不可用')}，{avail.get('suggestion', '已为你推荐替代方案')}")

    # 时间窗口过滤（玩的时间最多占总时间65%，留时间吃饭和额外活动）
    max_play_hours = intent["time_window_hours"] * 0.65
    valid_attrs = []
    for a in attr_results:
        if a.get("avg_visit_hours", 0) > max_play_hours:
            if a == explicit_attr:
                plan["warnings"].append(f"⚠️ {a['name']}建议游玩{a['avg_visit_hours']}小时，超出时间窗口，已推荐替代")
            continue
        if "prefer_indoor" in intent["constraints"] and "室内" not in a.get("tags", []):
            continue
        valid_attrs.append(a)

    valid_attrs.sort(key=lambda x: x.get("rating", 0), reverse=True)

    # 检查距离和可用性，选定景点
    selected_attr = None
    attr_alts = []

    if named_play:
        selected_attr = named_play

    for attr in valid_attrs[:5]:
        # 离家远近检查
        if intent["need_nearby"]:
            dist_home = call_tool("get_distance_from_home", poi_id=attr["poi_id"], mode="driving")
            tool_calls.append({"tool": "get_distance_from_home", "params": {"poi_id": attr["poi_id"]}, "result": dist_home})
            if not dist_home.get("is_nearby", True):
                plan["warnings"].append(f"📍 {attr['name']}距家较远（{dist_home.get('distance_km')}km），已跳过")
                continue

        avail = call_tool("check_availability", poi_id=attr["poi_id"], date=target_date, num_people=num_people)
        tool_calls.append({"tool": "check_availability", "params": {"poi_id": attr["poi_id"]}, "result": avail})

        if avail.get("available"):
            if not selected_attr:
                selected_attr = attr
                selected_attr["_avail"] = avail
            else:
                attr_alts.append(attr)
        elif attr == explicit_attr:
            plan["warnings"].append(f"⚠️ {attr['name']}：{avail.get('reason')}")

    # --- Step 3: 搜索餐厅（吃） ---
    rest_params = {"city": city, "sub_type": "eat", "suitable_for": intent["suitable_for"]}
    if intent["has_kids"]:
        rest_params["kid_friendly"] = True
    if intent["has_diet_person"]:
        rest_params["diet_friendly"] = True

    rest_results = call_tool("search_pois", **rest_params)
    tool_calls.append({"tool": "search_pois", "params": rest_params, "result": f"找到{len(rest_results)}家餐厅"})

    valid_rests = rest_results[:]
    if intent.get("budget_per_person"):
        valid_rests = [r for r in valid_rests if r.get("avg_price", 0) <= intent["budget_per_person"]]
    valid_rests.sort(key=lambda x: x.get("rating", 0), reverse=True)

    selected_rest = None
    rest_alts = []

    if named_rest and named_rest in valid_rests:
        avail = call_tool("check_availability", poi_id=named_rest["poi_id"], date=target_date, num_people=num_people)
        tool_calls.append({"tool": "check_availability", "params": {"poi_id": named_rest["poi_id"], "source": "named_poi"}, "result": avail})
        if avail.get("available"):
            selected_rest = named_rest
            selected_rest["_avail"] = avail
        else:
            plan["warnings"].append(f"⚠️ {named_rest['name']}：{avail.get('reason')}，将继续寻找附近同类备选")

    for rest in valid_rests[:5]:
        if selected_rest and rest["poi_id"] == selected_rest["poi_id"]:
            continue
        avail = call_tool("check_availability", poi_id=rest["poi_id"], date=target_date, num_people=num_people)
        tool_calls.append({"tool": "check_availability", "params": {"poi_id": rest["poi_id"]}, "result": avail})

        if avail.get("available"):
            if not selected_rest:
                selected_rest = rest
                selected_rest["_avail"] = avail
            else:
                rest_alts.append(rest)
        elif rest == named_rest:
            wait = avail.get("queue_wait_minutes", 0)
            plan["warnings"].append(f"⚠️ {rest['name']}：{avail.get('reason')}（等位约{wait}分钟），{avail.get('suggestion', '')}")

    # --- Step 4: 搜索额外活动 ---
    extra_params = {"city": city, "sub_type": "extra", "suitable_for": intent["suitable_for"]}
    if intent["has_kids"]:
        extra_params["kid_friendly"] = True

    extra_results = call_tool("search_pois", **extra_params)
    tool_calls.append({"tool": "search_pois", "params": extra_params, "result": f"找到{len(extra_results)}个额外活动"})

    # 选离餐厅近的额外活动
    selected_extra = None
    if named_extra and named_extra in extra_results:
        selected_extra = named_extra

    if extra_results and selected_rest and not selected_extra:
        best_extra = None
        best_dist = 999
        for ex in extra_results:
            d = call_tool("get_distance", origin_poi_id=selected_rest["poi_id"], dest_poi_id=ex["poi_id"], mode="walking")
            tool_calls.append({"tool": "get_distance", "params": {"from": selected_rest["poi_id"], "to": ex["poi_id"]}, "result": d})
            dist_km = d.get("distance_km", 999)
            if dist_km < best_dist:
                best_dist = dist_km
                best_extra = ex
                best_extra["_dist_from_rest"] = d
        if best_extra:
            selected_extra = best_extra

    # --- Step 5: 计算段间距离 ---
    distances = {}
    if selected_attr and selected_rest:
        d1 = call_tool("get_distance", origin_poi_id=selected_attr["poi_id"], dest_poi_id=selected_rest["poi_id"], mode="driving")
        tool_calls.append({"tool": "get_distance", "params": {"from": selected_attr["name"], "to": selected_rest["name"]}, "result": d1})
        distances["play_to_eat"] = d1

    if selected_rest and selected_extra:
        d2 = call_tool("get_distance", origin_poi_id=selected_rest["poi_id"], dest_poi_id=selected_extra["poi_id"], mode="walking")
        tool_calls.append({"tool": "get_distance", "params": {"from": selected_rest["name"], "to": selected_extra["name"]}, "result": d2})
        distances["eat_to_extra"] = d2

    # --- Step 6: 编排时间表 ---
    schedule = []
    step_num = 1

    if selected_attr:
        visit_h = selected_attr.get("avg_visit_hours", 2)
        if intent["time_window_hours"] <= 3 and selected_attr.get("category", "").lower() == "citywalk":
            visit_h = min(visit_h, 0.75)
        s_time = f"{int(current_time):02d}:{int((current_time % 1) * 60):02d}"
        end_time_val = current_time + visit_h
        e_time = f"{int(end_time_val):02d}:{int((end_time_val % 1) * 60):02d}"
        travel_min = distances.get("play_to_eat", {}).get("duration_minutes", 30)

        schedule.append({
            "step": step_num, "type": "play", "name": selected_attr["name"],
            "poi_id": selected_attr["poi_id"], "start_time": s_time, "end_time": e_time,
            "duration_hours": visit_h, "travel_to_next_minutes": travel_min, "detail": selected_attr,
        })
        current_time = end_time_val + travel_min / 60
        step_num += 1

    if selected_rest:
        s_time = f"{int(current_time):02d}:{int((current_time % 1) * 60):02d}"
        dining_h = selected_rest.get("avg_dining_hours", 1)
        if intent["time_window_hours"] <= 3:
            dining_h = min(dining_h, 1.0)
        end_time_val = current_time + dining_h
        e_time = f"{int(end_time_val):02d}:{int((end_time_val % 1) * 60):02d}"
        travel_min = distances.get("eat_to_extra", {}).get("duration_minutes", 10)

        schedule.append({
            "step": step_num, "type": "eat", "name": selected_rest["name"],
            "poi_id": selected_rest["poi_id"], "start_time": s_time, "end_time": e_time,
            "duration_hours": dining_h, "travel_to_next_minutes": travel_min, "detail": selected_rest,
        })
        current_time = end_time_val + travel_min / 60
        step_num += 1

    if selected_extra:
        s_time = f"{int(current_time):02d}:{int((current_time % 1) * 60):02d}"
        extra_h = min(selected_extra.get("avg_visit_hours", 1), 1.5)
        if intent["time_window_hours"] <= 3:
            extra_h = min(extra_h, 0.5)
        end_time_val = current_time + extra_h
        e_time = f"{int(end_time_val):02d}:{int((end_time_val % 1) * 60):02d}"

        schedule.append({
            "step": step_num, "type": "extra", "name": selected_extra["name"],
            "poi_id": selected_extra["poi_id"], "start_time": s_time, "end_time": e_time,
            "duration_hours": extra_h, "travel_to_next_minutes": 0, "detail": selected_extra,
        })

    # --- Step 7: 冲突检查 ---
    if len(schedule) >= 2:
        conflict = call_tool("check_time_conflict", schedule=schedule)
        tool_calls.append({"tool": "check_time_conflict", "params": {"steps": len(schedule)}, "result": conflict})
        if conflict.get("has_conflict"):
            for c in conflict["conflicts"]:
                plan["warnings"].append(f"⏰ {c['issue']} → {c['suggestion']}")

    # --- Step 8: 附加服务 ---
    services = call_tool("list_extra_services")
    plan["extra_services_available"] = services
    tool_calls.append({"tool": "list_extra_services", "params": {}, "result": f"{len(services)}个服务可用"})

    plan["schedule"] = schedule
    plan["alternatives"] = {
        "attractions": attr_alts[:2],
        "restaurants": rest_alts[:2],
    }
    plan["tool_calls"] = tool_calls
    plan["distances"] = distances

    return plan


# ============================================================
# Stage 3: Execute 执行
# ============================================================

def execute_plan(plan: dict, confirm: bool = True, service_ids: list[str] = None) -> dict:
    """执行预订 + 附加服务下单"""
    results = {"reservations": [], "services": [], "tool_calls": []}
    target_date = plan.get("target_date", datetime.date.today().strftime("%Y-%m-%d"))
    num_people = plan["intent"]["num_people"]

    # 预订行程中的每个环节
    for item in plan["schedule"]:
        poi_id = item["poi_id"]
        time_slot = item["start_time"]

        if confirm:
            res = call_tool("make_reservation", poi_id=poi_id, date=target_date, time_slot=time_slot, num_people=num_people)
            results["tool_calls"].append({"tool": "make_reservation", "params": {"poi_id": poi_id, "time": time_slot}, "result": res})
            results["reservations"].append(res)
        else:
            results["reservations"].append({"status": "待确认", "poi_name": item["name"]})

    # 附加服务
    if service_ids and confirm:
        rest_item = next((s for s in plan["schedule"] if s["type"] == "eat"), None)
        delivery_addr = rest_item["detail"]["address"] if rest_item else "待定"
        delivery_time = rest_item["start_time"] if rest_item else "待定"

        for sid in service_ids:
            res = call_tool("order_extra_service", service_id=sid, delivery_address=delivery_addr, delivery_time=delivery_time, note="")
            results["tool_calls"].append({"tool": "order_extra_service", "params": {"service_id": sid}, "result": res})
            results["services"].append(res)

    return results


# ============================================================
# Stage 4: Report 报告生成
# ============================================================

def generate_report(plan: dict, execution: dict = None) -> dict:
    intent = plan["intent"]
    schedule = plan["schedule"]
    weather = plan.get("weather", {})

    report = {
        "title": "",
        "summary": "",
        "scenario_label": "",
        "persona_summary": "",
        "weather_tip": "",
        "schedule_cards": [],
        "warnings": plan.get("warnings", []),
        "alternatives": [],
        "reservations": [],
        "services": [],
        "extra_services_available": plan.get("extra_services_available", []),
        "evidence_notes": plan.get("evidence_notes", []),
        "recovery_actions": plan.get("recovery_actions", []),
        "planner_mode": plan.get("planner_mode", "legacy_plan_trip"),
        "react_observation_count": len(plan.get("react_observations", [])),
        "total_budget": 0,
        "share_text": "",
    }

    # 场景标签
    scenario_map = {"family": "👨‍👩‍👧 亲子出游", "friends": "👫 朋友聚会", "general": "🏖 周末出游"}
    report["scenario_label"] = scenario_map.get(intent["scenario"], "🏖 周末出游")
    report["title"] = f"{intent['city']}{report['scenario_label']}方案"

    # 人群画像摘要
    persona_parts = [f"{intent['num_people']}人"]
    if intent["has_kids"]:
        persona_parts.append(f"带{intent.get('kid_age', '')}岁小朋友")
    if intent["has_diet_person"]:
        persona_parts.append("有减肥需求")
    if intent.get("gender_mix"):
        persona_parts.append(intent["gender_mix"].replace("M", "男").replace("F", "女"))
    if intent["need_nearby"]:
        persona_parts.append("不要离家太远")
    report["persona_summary"] = "，".join(persona_parts)

    # 天气
    if weather:
        report["weather_tip"] = f"🌤 {weather.get('city', '')}当天{weather.get('condition', '')}，{weather.get('temp_low', '')}~{weather.get('temp_high', '')}°C。{weather.get('tip', '')}"

    # 行程卡片
    total_cost = 0
    type_labels = {"play": "🎯 玩", "eat": "🍜 吃", "extra": "🎉 逛"}

    for item in schedule:
        detail = item.get("detail", {})
        price = detail.get("price", detail.get("avg_price", 0))
        item_cost = price * intent["num_people"]
        total_cost += item_cost

        card = {
            "step": item["step"],
            "type": item["type"],
            "type_label": type_labels.get(item["type"], "📍"),
            "name": item["name"],
            "time": f"{item['start_time']} - {item['end_time']}",
            "address": detail.get("address", ""),
            "price_info": f"{'¥' + str(price) + '/人' if price > 0 else '免费'}（{intent['num_people']}人共¥{item_cost}）",
            "highlights": detail.get("highlights", []),
            "reviews": detail.get("recent_reviews", [])[:2],
            "rating": detail.get("rating", 0),
            "tips": [],
            "diet_info": "",
        }

        # 餐厅额外信息
        if item["type"] == "eat":
            wait = detail.get("queue_wait_minutes", 0)
            if wait > 0:
                card["tips"].append(f"预计等位{wait}分钟，建议提前到达或使用代排队服务")
            if detail.get("has_kids_chair"):
                card["tips"].append("✅ 有儿童餐椅")
            if detail.get("diet_friendly") and detail.get("diet_options"):
                card["diet_info"] = "🥗 减肥友好：" + "、".join(detail["diet_options"][:3])

        if item.get("travel_to_next_minutes", 0) > 0:
            card["tips"].append(f"到下一站约{item['travel_to_next_minutes']}分钟")

        report["schedule_cards"].append(card)

    report["total_budget"] = total_cost

    # 摘要
    if schedule:
        chain = " → ".join([f"{s['name']}" for s in schedule])
        total_hours = sum(s.get("duration_hours", 0) for s in schedule)
        report["summary"] = f"为你规划了{len(schedule)}个环节：{chain}。预计总花费¥{total_cost}，时长约{total_hours:.1f}小时。{intent['start_time']}出发，轻松搞定！"
    else:
        report["summary"] = "抱歉，暂未找到完全匹配的方案，请尝试调整条件。"

    # 备选
    for cat, items in plan.get("alternatives", {}).items():
        for item in items:
            if isinstance(item, dict) and "name" in item:
                report["alternatives"].append({
                    "name": item["name"], "category": item.get("category", ""),
                    "rating": item.get("rating", 0),
                    "price": item.get("price", item.get("avg_price", 0)),
                })

    # 预订和服务结果
    if execution:
        report["reservations"] = execution.get("reservations", [])
        report["services"] = execution.get("services", [])

    # 生成分享文案
    share_result = call_tool("generate_share_text", plan_summary=report)
    report["share_text"] = share_result.get("text", "")

    if llm_enabled() and schedule:
        try:
            llm_report = chat_json(
                REPORT_SYSTEM,
                json.dumps({
                    "intent": intent,
                    "schedule": schedule,
                    "weather": weather,
                    "warnings": report["warnings"],
                    "evidence_notes": report["evidence_notes"],
                    "recovery_actions": report["recovery_actions"],
                    "planner_mode": report["planner_mode"],
                    "total_budget": report["total_budget"],
                    "reservations": report["reservations"],
                    "services": report["services"],
                    "fallback_report": report,
                }, ensure_ascii=False),
                temperature=0.35,
                timeout=float(os.getenv("LLM_REPORT_TIMEOUT", "6")),
            )
            for key in ("title", "summary", "share_text"):
                if llm_report.get(key):
                    report[key] = llm_report[key]
        except (LLMUnavailable, KeyError, TypeError, ValueError, json.JSONDecodeError):
            report["llm_report_fallback"] = True

    return report


# ============================================================
# 主流程入口
# ============================================================

def run_agent(user_input: str, auto_book: bool = False, service_ids: list[str] = None, clarifications: dict | None = None) -> dict:
    intent = parse_intent(user_input, clarifications=clarifications)
    plan = plan_trip(intent)

    execution = None
    if auto_book:
        execution = execute_plan(plan, confirm=True, service_ids=service_ids or intent.get("extra_services", []))

    report = generate_report(plan, execution)

    total_tool_calls = len(plan.get("tool_calls", []))
    if execution:
        total_tool_calls += len(execution.get("tool_calls", []))

    return {
        "intent": intent,
        "plan": plan,
        "execution": execution,
        "report": report,
        "tool_call_count": total_tool_calls,
    }


# ============================================================
# CLI Demo
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("🏖  本地出游 Agent —— 帮你把事情做完")
    print("=" * 60)

    cases = [
        "今天下午是空的，想和老婆孩子出去玩几个小时，孩子5岁，老婆最近在减肥，别离家太远，帮我安排一下",
        "今天下午和3个朋友出去玩，2个男生2个女生，4-6小时，帮我安排吃喝玩",
    ]

    for i, case in enumerate(cases):
        print(f"\n{'='*60}")
        print(f"📝 场景 {i+1}: {case}")
        print("=" * 60)

        result = run_agent(case, auto_book=True)
        r = result["report"]

        print(f"\n{r['title']}")
        print(f"👥 {r['persona_summary']}")
        print(f"{r['weather_tip']}")
        print(f"\n📌 {r['summary']}")

        for card in r["schedule_cards"]:
            print(f"\n{card['type_label']} Step {card['step']}: {card['name']}")
            print(f"   ⏰ {card['time']}")
            print(f"   📍 {card['address']}")
            print(f"   💰 {card['price_info']}  ⭐ {card['rating']}")
            for h in card["highlights"]:
                print(f"   ✨ {h}")
            for rv in card["reviews"]:
                print(f"   💬 \"{rv}\"")
            if card.get("diet_info"):
                print(f"   {card['diet_info']}")
            for t in card["tips"]:
                print(f"   💡 {t}")

        if r["warnings"]:
            print(f"\n⚠️ 异常与提醒:")
            for w in r["warnings"]:
                print(f"   {w}")

        if r["reservations"]:
            print(f"\n📋 预订结果:")
            for rv in r["reservations"]:
                if rv.get("success"):
                    print(f"   ✅ {rv['message']} (订单号: {rv['order_id']})")
                else:
                    print(f"   ❌ {rv.get('error', '')} → {rv.get('suggestion', '')}")

        if r.get("services"):
            print(f"\n🎁 附加服务:")
            for sv in r["services"]:
                if sv.get("success"):
                    print(f"   ✅ {sv['message']}")

        print(f"\n🔧 共调用 {result['tool_call_count']} 次工具")
        print(f"\n📤 分享文案:")
        print(r.get("share_text", "")[:300])
