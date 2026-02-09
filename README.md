# 污染协议 MVP

基于 FastAPI + WebSocket + React + OpenRouter 的多人 AI 社交推理游戏。

## 已实现能力

- 4-8 人房间（可配置），双阵营 + 功能位身份（预言家 / 守卫 / 煽动者 / 伪装者）
- 回合状态机：`SCENE -> INJECT -> GENERATE -> SKILL -> VOTE`
- INJECT / SKILL / VOTE 阶段超时自动推进
- OpenRouter 生成：`final_text + meta`
- 服务器侧失控判定：
  - `policy_violation == true` 或
  - `safety_score < 40` 或
  - `coherence_score < 35`
- 胜负判定：
  - 守护者：淘汰所有污染者
  - 污染者：`meltdown_count >= 2` 或污染者人数 >= 守护者人数
- WebSocket 事件广播（ROOM_STATE / PHASE_CHANGED / LLM_RESULT 等）
- 技能系统（主动技 + 被动技）：
  - 预言家：每回合扫描（首轮强检）
  - 守卫：全局 2 次护盾（一次性免死）
  - 煽动者：双倍投票（出局复仇标记）
  - 伪装者：全局 2 次干扰预言家（首次伪装）
- 防作弊最小版：
  - 每回合每人只提交一次
  - 提交长度限制 <= 40 chars
  - 元信息关键词过滤
- 前端 Home / Room 页面，移动端可用
- 后端单元测试覆盖状态机、胜负判定、身份技能

## 目录

- `backend/` FastAPI 后端
- `frontend/` React + Vite 前端

## 环境配置

后端读取 `backend/.env`：

- `OPENROUTER_API_KEY`
- `OPENROUTER_MODEL`（默认 `arcee-ai/trinity-large-preview:free`）
- `OPENROUTER_TIMEOUT_SECONDS`（默认 `25`）
- `GENERATE_PHASE_SECONDS`（默认 `20`）
- `SKILL_PHASE_SECONDS`（默认 `20`）
- `MIN_PLAYERS_TO_START`（默认 `4`）
- `MAX_PLAYERS_PER_ROOM`（默认 `8`）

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

如需让前端显示一致的开局人数门槛（例如本地单人调试）：

```bash
cd frontend
VITE_MIN_PLAYERS_TO_START=1 VITE_MAX_PLAYERS_PER_ROOM=8 npm run dev
```

## 本地联机测试建议

- 默认规则是至少 `4` 人才能开始；不满足人数时，房主“开始游戏”按钮会置灰并提示当前人数。
- 房主在大厅可用 Bot 按钮：人数不足时“一键补足测试Bot”，达到开局线后可“添加1个测试Bot”（直到房间满员）。
- 输出区会显示本回合状态：模型正常输出 / 生成超时回退 / 模型调用失败回退。
- 房间内会显示你的个人阵营与身份，终局才公开全员身份。
- 新增 `SKILL` 阶段：按身份释放技能，并在互动区查看技能剩余次数与私有提示（预言家扫描结果）。
- 一台机器可开多个浏览器实例测试：
  - Chrome 普通窗口 + 无痕窗口 + Safari + Firefox（每个窗口视为一个独立玩家）
- 仅做流程验证时，可把后端 `MIN_PLAYERS_TO_START` 和前端 `VITE_MIN_PLAYERS_TO_START` 都设置为 `1` 或 `2`。
- 恢复正式对局前，把以上变量改回默认值（`4`）。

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

模型调用健康检查：

```bash
cd backend
python3 scripts/check_openrouter.py
```
