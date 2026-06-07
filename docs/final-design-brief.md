# 两页内设计文档：周末本地探索 ReAct Agent

## 1. 目标与策略

项目面向美团 AI Hackathon 命题六「本地探索：周末闲时活动规划」。核心目标不是生成一份静态路线，而是把用户一句自然语言需求转成可执行的本地周末方案：理解意图、查找 POI、验证排队/票量、规划路线、确认预订、生成分享报告。

系统采用“LLM 做决策、Mock API 给事实”的策略。LLM 可以判断下一步缺什么信息、选择要调用的工具，但不能编造门店、座位、票量、距离或订单结果；所有关键事实必须来自工具 observation。这样既能体现 Agent 自主编排，也能保证演示和评测可复现。

## 2. Agent 链路

主路径已经从固定 `Intent -> Plan -> Execute -> Report` 流水线改为 ReAct Agent：

```text
Intent Parse
  -> ReAct Loop
     -> Thought：判断当前还缺哪些事实
     -> Action：选择并调用工具，同轮无依赖工具并行执行
     -> Observation：沉淀 POI、可用性、距离、天气、服务等事实
  -> Observation Planner：只基于 observation 收敛路线
  -> Execute：用户确认后调用 Mock 预约/下单 API
  -> Report：生成可读方案、恢复动作和分享内容
```

`plan_trip` 保留为 observation 不足时的 fallback，保证 Demo Pass@1，但不再是主规划路径。前端会流式展示 ReAct round、并行工具调用、observation、最终方案和确认后的执行结果。

## 3. 工具与边界

Mock API 是事实来源：

- `resolve_poi`：解析用户点名地点；库外门店明确返回未收录。
- `search_pois` / `search_nearby`：搜索玩、吃、甜品和附近替代候选。
- `check_availability`：验证座位、排队、票量、门票可用性。
- `get_distance`：计算站点间通勤时间。
- `list_extra_services`：推荐代排队、提前点单等附加服务。
- `make_reservation` / `order_extra_service`：确认后执行 Mock 履约。

ReAct 每轮最多 4 个工具调用，并对工具参数做归一化，减少 LLM 输出漂移。同一轮内天气、POI 解析、候选搜索、可用性检查等无依赖调用会并行执行，提升 30 秒内出方案的稳定性。LLM 设置短超时：intent 6s、ReAct 4s、report 6s；超时后快速 fallback。

## 4. 异常恢复链路

系统显式覆盖评审容易关注的异常恢复：

- 餐厅满座/排队：`check_availability` 返回不可用或排队偏久，方案展示 warning，并推荐预约、提前到达或代排队服务。
- 景点无票：票量为 0 时保留不可用 evidence，并触发同类可执行替代搜索。
- 库外门店：`resolve_poi` 不命中时透明提示“不编造事实”，改用同偏好候选继续规划。
- 总时长超窗：路线超出用户时间窗口时提示压缩停留或替换备选点。

这些恢复动作会进入 `recovery_actions` 和前端展示，形成“发现异常 -> 记录 evidence -> 调整路线/服务 -> 给用户解释”的闭环。

## 5. 评分项对齐与验证

完整性：覆盖「玩 -> 吃 -> 后续活动/甜品 -> 分享确认」链路，支持朋友局、亲子短时、指定门店、甜品/咖啡偏好和确认后 Mock 预订。

执行质量：ReAct 动态选择工具，工具调用可并行，结构化 observation 驱动路线收敛；不是写死的玩/吃/额外活动顺序。

可靠性：短超时、fallback、参数归一化和 Golden Case 共同保证演示稳定。

Golden Cases 位于 `demo/data/golden_cases.json`，运行：

```bash
python3 demo/run_golden_cases.py
```

当前覆盖 5 类精品场景：朋友 Citywalk + 烧烤 + 甜品、亲子短时、餐厅满座替代、景点无票替代、库外门店透明 fallback。评测检查 planner mode、schedule、关键工具、关键 POI、warning、总时长和运行耗时；当前结果为 `Golden Cases passed: 5/5`。
