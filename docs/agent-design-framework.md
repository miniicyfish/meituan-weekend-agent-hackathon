# Agent Demo 设计框架

## 设计结论

本项目不追求模拟全量真实美团门店数据。更合理的方向是做一个可稳定演示的「有限世界 Agent」：

- LLM 负责理解、规划、工具编排、异常恢复和最终文案。
- Mock API 负责提供可控的门店、路线、座位、排队、库存、预订等事实数据。
- 前端展示 Agent 的执行过程，而不只是展示最终推荐列表。
- 对 Mock 数据未收录的真实门店做优雅降级，不胡编库存、座位和订单信息。

这套方案符合赛题「帮用户把事情做完」的核心：不是单点推荐，而是从用户一句自然语言目标出发，完成约束理解、查找、排程、异常处理、确认和执行。

## 为什么不做全量假数据库

用户可以自由输入真实门店，但我们没有美团真实接口，也不可能提前整理全上海所有餐厅、咖啡、甜品和活动点。

因此不要靠堆数据解决问题，而要明确系统边界：

```text
当前 demo 使用 Mock API 演示完整链路；真实门店搜索、库存、排队、预订在生产环境接美团内部服务。
```

当用户输入 Mock 库外门店时，系统应识别为「未收录实体」，再根据门店名和上下文推断类型、商圈和偏好，启动替代策略。

## 角色分工

### LLM 负责「脑子」

- 意图理解：城市、人数、关系、时间窗口、预算、出发时间。
- 约束抽取：指定门店、指定商圈、必须做的事、不能接受的条件。
- 偏好理解：Citywalk、烧烤、甜品、咖啡、适合拍照、朋友聚会。
- 工具调用编排：根据当前上下文决定下一步调用哪个工具。
- 异常恢复：无座、无票、闭店、太远、超时、未收录门店。
- 报告生成：把结构化计划变成用户可读、可分享的方案文案。

### Mock API 负责「事实」

- POI 搜索与详情。
- 指定门店解析。
- 附近同类门店搜索。
- 座位、排队、营业时间、票量检查。
- 路线距离和通勤时间。
- 天气。
- 预订、下单、代排队、附加服务。

LLM 不能凭空决定某家店是否有座、距离是否很近、是否能预订。这些必须来自工具返回。

## 核心链路

```text
用户自由输入
  -> LLM 结构化意图解析
  -> 识别硬约束和软偏好
  -> ReAct Loop
     -> Thought：判断已知事实和下一步缺口
     -> Action：LLM 动态选择 resolve_poi / search_pois / check_availability / get_distance 等工具
     -> Observation：Mock API 返回事实，进入下一轮上下文
  -> Observation Planner：只基于 ReAct observation 收敛成可执行路线
  -> 用户确认
  -> Mock 预订、下单、代排队
  -> LLM 生成确认后报告和分享文案
```

当前实现中，`plan_trip` 只作为 ReAct observation 不足时的 fallback，主路径不再用固定「玩 -> 吃 -> 后续」流水线生成最终方案。

## 库外门店处理策略

当用户说「想吃炭萌虎烧烤」或「类似 eau cafe 的小甜品」时，系统先调用 `resolve_poi`。

### 命中 Mock 数据

如果 Mock 库中存在该 POI，直接进入后续可用性检查：

```json
{
  "found": true,
  "poi_id": "rest_tanmenghu",
  "name": "炭萌虎烧烤",
  "confidence": 0.98
}
```

### 未命中 Mock 数据

如果 Mock 库未收录，工具返回明确边界和替代策略：

```json
{
  "found": false,
  "query": "炭萌虎烧烤",
  "reason": "mock 数据中未收录该门店",
  "inferred_category": "烧烤",
  "inferred_preferences": ["朋友聚餐", "烧烤", "晚餐"],
  "fallback_strategy": "search_similar"
}
```

前端展示：

```text
识别到指定餐厅：炭萌虎烧烤
调用 Mock 门店库：未收录
推断偏好：烧烤 / 朋友聚餐 / 晚餐
启动替代策略：搜索同商圈同类型可订餐厅
```

这样既支持自由输入，又不假装拥有真实全量接口。

## Mock 数据策略

不做全上海全量数据，只做 2-3 个高密度商圈的数据包。每个商圈数据要少而完整，覆盖完整链路。

建议优先商圈：

- 武康路-安福路
- 愚园路-静安寺
- 新天地-淮海中路
- 豫园-外滩

每个商圈准备：

- Citywalk 点位 3-5 个
- 正餐餐厅 6-10 个
- 咖啡/甜品 5-8 个
- 后续活动 3-5 个
- 备选点位 3-5 个
- 异常状态：无座、排队、闭店、太远、时间冲突

重点不是数据量，而是每条数据要能支撑「查找 -> 检查 -> 排程 -> 异常恢复 -> 执行」。

## 必备 Mock API

### POI 与实体解析

- `resolve_poi(name, city, area?)`
- `search_pois(city, category, area?, tags?, suitable_for?)`
- `search_nearby(anchor_poi_id, category, radius_km?, tags?)`
- `get_poi_detail(poi_id)`

### 可用性与约束检查

- `check_availability(poi_id, date, time_slot, party_size)`
- `check_business_hours(poi_id, date, time_slot)`
- `check_queue_status(poi_id, time_slot)`
- `check_time_conflict(schedule)`

### 路线与时间

- `get_route(origin_poi_id, dest_poi_id, mode)`
- `estimate_total_duration(schedule)`

### 执行类工具

- `make_reservation(poi_id, date, time_slot, party_size)`
- `order_queue_service(poi_id, arrival_time)`
- `order_extra_service(service_id, delivery_address, delivery_time)`
- `generate_share_link(plan_id)`

### 环境类工具

- `get_weather(city, date)`
- `list_extra_services(area?)`

## 数据文件建议

第一阶段不需要真实数据库，建议使用 JSON 数据文件，便于迭代和评审：

```text
demo/data/
  pois.json
  availability.json
  routes.json
  services.json
  golden_cases.json
```

后续如果要更像后台服务，可以迁移到 SQLite：

```text
pois
availability
routes
reservations
orders
tool_traces
demo_sessions
```

当前阶段不建议过早上数据库。黑客松优先级是演示稳定、链路清楚、异常可控。

## 推荐代码结构

```text
demo/
  app.py
  index.html
  requirements.txt
  .env.example

  agent/
    orchestrator.py
    prompts.py
    schemas.py
    planner.py
    reporter.py
    recovery.py

  tools/
    registry.py
    poi_tools.py
    booking_tools.py
    route_tools.py
    weather_tools.py
    service_tools.py

  data/
    pois.json
    availability.json
    routes.json
    services.json
    golden_cases.json

  tests/
    test_agent_cases.py
```

## LLM API 接入位置

通过 `.env` 控制：

```bash
LLM_API_KEY=
LLM_MODEL=
USE_LLM=true
USE_REAL_API=false
```

LLM 用在三处：

1. 意图解析：自然语言 -> 结构化 Intent JSON。
2. ReAct 决策：基于上一轮 observation 动态决定下一批工具调用。
3. 报告生成：输出用户可读方案和分享文案。

工具事实仍由 Mock API 提供。

## 前端展示重点

前端要展示 Agent 的「办事过程」，而不是只展示结果：

```text
1. 识别需求：上海 / 朋友 / 2-3 小时 / 烧烤 / 甜品 / Citywalk
2. 识别硬约束：用户指定炭萌虎烧烤
3. 调用 resolve_poi：匹配指定门店
4. 调用 check_availability：检查座位和排队
5. 调用 search_nearby：查附近甜品和 Citywalk 点
6. 调用 get_route：计算步行距离
7. 检查总时长：是否超过 3 小时
8. 自动调整：压缩 Citywalk 或替换甜品点
9. 输出方案
10. 用户确认后一键执行
```

这能直接对应评分规则里的工具调用、异常处理、端到端执行和交互体验。

## 黄金演示 Case

需要预置 3-5 条高质量输入，确保现场演示稳定。

示例：

```text
今天想和朋友一起在上海 Citywalk，我们想吃炭萌虎烧烤，行程大概两三小时吧，还可以打卡一些类似 eau cafe 之类的小甜品。
```

这条 case 需要在 Mock 数据中准备：

- 炭萌虎烧烤
- eau cafe 或同风格甜品店
- 武康路-安福路 Citywalk 点位
- 附近备选烧烤 2-3 家
- 附近甜品/咖啡 3-5 家
- 可控异常，例如无座、排队、闭店或超时

## MVP 实现范围

第一版目标：

- 支持 LLM 结构化意图解析。
- 支持 `resolve_poi` 命中和未命中两种分支。
- 支持 1 个高密度商圈：武康路-安福路。
- 支持 Citywalk -> 甜品/咖啡 -> 正餐 或 Citywalk -> 正餐 -> 甜品。
- 支持 3 类异常：无座、超时、未收录 POI。
- 前端展示完整工具调用过程。
- 用户确认后模拟预订和分享文案生成。

不在第一版做：

- 全上海真实门店搜索。
- 真实美团/点评/地图接口。
- 多城市完整覆盖。
- 复杂多人协同确认。

## 评审叙事

演示时要主动说明：

```text
我们没有假装接入全量真实门店，而是用 Mock API 构造了一个可控的本地生活服务环境。LLM 负责理解用户目标、编排工具和处理异常；工具层负责返回事实。生产环境中，Mock API 可以替换为美团内部搜索、库存、排队和交易服务。
```

这样可以把「没有真实接口」从缺陷转化为「系统边界清晰、工程结构可替换」的设计亮点。
