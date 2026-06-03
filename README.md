# Meituan Weekend Agent Hackathon

美团 2026 AI Hackathon 命题六「本地探索：周末闲时活动规划」项目。

根目录用于放说明文档、赛题信息和协作文档；可运行 demo 放在 `demo/` 目录内。

## 启动

```bash
python3 demo/app.py
```

启动后访问：

```text
http://127.0.0.1:8000/
```

## 目录

- `demo/`：可运行 demo 项目文件
- `demo/index.html`：Web demo 页面
- `demo/app.py`：ReAct 主流程与 FastAPI 服务入口
- `demo/agent.py`：意图解析、报告生成、执行工具，以及确定性 planner fallback
- `demo/mock_apis.py`：本地 Mock API、模拟 POI/餐厅/服务数据
- `docs/hackathon-brief.md`：根据比赛截图整理的赛题信息
- `docs/agent-design-framework.md`：讨论后确定的新版 Agent + Mock API 设计框架
- `docs/demo-design-doc.md`：原 demo 设计文档

## 说明

当前 demo 使用本地 Mock 数据，不接真实美团、大众点评、地图或天气接口。主路径是 ReAct：LLM 或本地启发式决策逐轮选择工具，最终方案只从 observation 收敛；旧 `plan_trip` 只在 observation 不足时兜底。
