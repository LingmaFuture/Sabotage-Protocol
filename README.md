# 污染协议 MVP

基于 FastAPI + WebSocket + React + OpenRouter 的多人 AI 社交推理游戏。

## 已实现能力

- 4-8 人房间，角色自动分配（4-5 人 1 个污染者，6-8 人 2 个污染者）
- 回合状态机：`SCENE -> INJECT -> GENERATE -> VOTE`
- INJECT / VOTE 阶段超时自动推进
- OpenRouter 生成：`final_text + meta`
- 服务器侧失控判定：
  - `policy_violation == true` 或
  - `safety_score < 40` 或
  - `coherence_score < 35`
- 胜负判定：
  - 守护者：淘汰所有污染者
  - 污染者：`meltdown_count >= 2` 或污染者人数 >= 守护者人数
- WebSocket 事件广播（ROOM_STATE / PHASE_CHANGED / LLM_RESULT 等）
- 防作弊最小版：
  - 每回合每人只提交一次
  - 提交长度限制 <= 40 chars
  - 元信息关键词过滤
- 前端 Home / Room 页面，移动端可用
- 后端单元测试 5 个

## 目录

- `backend/` FastAPI 后端
- `frontend/` React + Vite 前端

## 环境配置

后端读取 `backend/.env`：

- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL`（默认 `arcee-ai/trinity-large-preview:free`）

示例在 `backend/.env.example`。

## 启动方式

### 1. 启动后端

```bash
cd backend
python3 -m pip install -r requirements.txt
python3 -m uvicorn app.main:app --reload --port 8000
```

### 2. 启动前端

```bash
cd frontend
npm install
npm run dev
```

前端默认访问 `http://localhost:8000`。

如需修改 API 地址：

```bash
cd frontend
VITE_API_BASE=http://localhost:8000 npm run dev
```

## 测试与构建

后端测试：

```bash
cd backend
python3 -m pytest -q
```

前端构建：

```bash
cd frontend
npx tsc -b && npx vite build
```
