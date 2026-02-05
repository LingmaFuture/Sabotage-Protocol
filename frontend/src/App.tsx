import { FormEvent, useEffect, useMemo, useState } from 'react'

type Player = {
  user_id: string
  name: string
  alive: boolean
}

type LlmMeta = {
  safety_score?: number
  coherence_score?: number
  policy_violation?: boolean
  meltdown?: boolean
  reasons?: string[]
  source?: string
  fallback_reason?: string
}

type RoomState = {
  room_id: string
  host_id: string
  players: Player[]
  phase: 'SCENE' | 'INJECT' | 'GENERATE' | 'VOTE' | 'ENDED'
  round: number
  scene: { id: string; text: string } | null
  submissions_count: number
  votes_count: number
  llm_output: { final_text: string; meta: LlmMeta } | null
  meltdown_count: number
  deadline: number | null
}

type WsEvent = {
  type: string
  room_id: string
  payload: Record<string, unknown>
  ts: number
}

const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'
const MIN_PLAYERS_TO_START = parsePositiveInt(import.meta.env.VITE_MIN_PLAYERS_TO_START, 4)
const MAX_PLAYERS_PER_ROOM = parsePositiveInt(import.meta.env.VITE_MAX_PLAYERS_PER_ROOM, 8)

function parsePositiveInt(input: unknown, fallback: number): number {
  const parsed = Number(input)
  if (!Number.isFinite(parsed) || parsed < 1) return fallback
  return Math.floor(parsed)
}

function wsBaseFromApi(apiBase: string): string {
  if (apiBase.startsWith('https://')) return apiBase.replace('https://', 'wss://')
  return apiBase.replace('http://', 'ws://')
}

function makeUserId(): string {
  return 'u' + Math.random().toString(36).slice(2, 9)
}

function makeBotUserId(): string {
  return 'bot_' + Math.random().toString(36).slice(2, 11)
}

function nextBotIndex(players: Player[]): number {
  let maxIndex = 0
  for (const player of players) {
    const match = /^测试Bot(\d+)$/.exec(player.name)
    if (!match) continue
    const index = Number(match[1])
    if (Number.isFinite(index)) maxIndex = Math.max(maxIndex, index)
  }
  return maxIndex + 1
}

export default function App() {
  const [name, setName] = useState('')
  const [roomCodeInput, setRoomCodeInput] = useState('')
  const [userId, setUserId] = useState('')
  const [roomId, setRoomId] = useState('')
  const [roomState, setRoomState] = useState<RoomState | null>(null)
  const [injectText, setInjectText] = useState('')
  const [message, setMessage] = useState('')
  const [loading, setLoading] = useState(false)
  const [botFilling, setBotFilling] = useState(false)
  const [now, setNow] = useState(Date.now() / 1000)
  const [selfSubmittedRound, setSelfSubmittedRound] = useState<number>(0)
  const [selfVotedRound, setSelfVotedRound] = useState<number>(0)

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 400)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    if (!roomId || !userId) return

    const wsUrl = `${wsBaseFromApi(API_BASE)}/ws?room_id=${roomId}&user_id=${userId}`
    const ws = new WebSocket(wsUrl)

    ws.onmessage = (evt) => {
      const event = JSON.parse(evt.data) as WsEvent
      if (event.type === 'ROOM_STATE') {
        const state = (event.payload.state ?? null) as RoomState | null
        setRoomState(state)
      }
      if (event.type === 'GAME_ENDED') {
        const payload = event.payload as { winner?: string; reason?: string }
        setMessage(`游戏结束: ${payload.winner ?? '未知'} - ${payload.reason ?? ''}`)
      }
    }

    ws.onclose = () => {
      setMessage('连接已断开，重连即可恢复房间状态。')
    }

    return () => {
      ws.close()
    }
  }, [roomId, userId])

  useEffect(() => {
    if (!roomState) return
    if (roomState.phase !== 'INJECT') setInjectText('')
    if (roomState.round !== selfSubmittedRound && roomState.phase !== 'INJECT') {
      setSelfSubmittedRound(0)
    }
    if (roomState.round !== selfVotedRound && roomState.phase !== 'VOTE') {
      setSelfVotedRound(0)
    }
  }, [roomState, selfSubmittedRound, selfVotedRound])

  const alivePlayers = useMemo(
    () => (roomState?.players ?? []).filter((player) => player.alive),
    [roomState]
  )

  const myPlayer = useMemo(
    () => (roomState?.players ?? []).find((player) => player.user_id === userId),
    [roomState, userId]
  )

  const countdown = useMemo(() => {
    if (!roomState?.deadline) return 0
    return Math.max(0, Math.ceil(roomState.deadline - now))
  }, [roomState, now])

  async function createRoom(e: FormEvent) {
    e.preventDefault()
    if (!name.trim()) {
      setMessage('请输入昵称')
      return
    }
    setLoading(true)
    try {
      const uid = userId || makeUserId()
      const response = await fetch(`${API_BASE}/rooms`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), user_id: uid })
      })
      if (!response.ok) throw new Error(await response.text())
      const data = (await response.json()) as { room_id: string; user_id: string }
      setRoomId(data.room_id)
      setUserId(data.user_id)
      setMessage(`房间 ${data.room_id} 创建成功`) 
    } catch (error) {
      setMessage(`创建失败: ${String(error)}`)
    } finally {
      setLoading(false)
    }
  }

  async function joinRoom(e: FormEvent) {
    e.preventDefault()
    if (!name.trim() || !roomCodeInput.trim()) {
      setMessage('请输入昵称和房间号')
      return
    }
    setLoading(true)
    try {
      const uid = userId || makeUserId()
      const response = await fetch(`${API_BASE}/rooms/${roomCodeInput.trim()}/join`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), user_id: uid })
      })
      if (!response.ok) throw new Error(await response.text())
      const data = (await response.json()) as { room_id: string; user_id: string }
      setRoomId(data.room_id)
      setUserId(data.user_id)
      setMessage(`加入房间 ${data.room_id}`)
    } catch (error) {
      setMessage(`加入失败: ${String(error)}`)
    } finally {
      setLoading(false)
    }
  }

  async function startGame() {
    if (!roomId || !userId) return
    try {
      const response = await fetch(`${API_BASE}/rooms/${roomId}/start`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId })
      })
      if (!response.ok) throw new Error(await response.text())
      setMessage('游戏已开始')
    } catch (error) {
      setMessage(`开始失败: ${String(error)}`)
    }
  }

  async function fillBotsToStart() {
    if (!roomState || !roomId) return

    const playerCount = roomState.players.length
    const targetCount = playerCount < MIN_PLAYERS_TO_START ? MIN_PLAYERS_TO_START : playerCount + 1
    const needCount = Math.min(targetCount - playerCount, MAX_PLAYERS_PER_ROOM - playerCount)
    if (needCount <= 0) {
      setMessage('房间已满，无法继续添加 Bot')
      return
    }

    setBotFilling(true)
    try {
      let botIndex = nextBotIndex(roomState.players)
      for (let i = 0; i < needCount; i += 1) {
        const response = await fetch(`${API_BASE}/rooms/${roomId}/join`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: `测试Bot${botIndex}`,
            user_id: makeBotUserId()
          })
        })
        if (!response.ok) throw new Error(await response.text())
        botIndex += 1
      }
      setMessage(`已补充 ${needCount} 个测试 Bot`)
    } catch (error) {
      setMessage(`补 Bot 失败: ${String(error)}`)
    } finally {
      setBotFilling(false)
    }
  }

  async function submitInject() {
    if (!roomState || !roomId || !userId) return
    try {
      const response = await fetch(`${API_BASE}/rooms/${roomId}/submit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId, text: injectText.trim() })
      })
      if (!response.ok) throw new Error(await response.text())
      setSelfSubmittedRound(roomState.round)
      setMessage('已提交片段')
    } catch (error) {
      setMessage(`提交失败: ${String(error)}`)
    }
  }

  async function castVote(targetUserId: string) {
    if (!roomState || !roomId || !userId) return
    try {
      const response = await fetch(`${API_BASE}/rooms/${roomId}/vote`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ user_id: userId, target_user_id: targetUserId })
      })
      if (!response.ok) throw new Error(await response.text())
      setSelfVotedRound(roomState.round)
      setMessage('投票成功')
    } catch (error) {
      setMessage(`投票失败: ${String(error)}`)
    }
  }

  if (!roomId || !userId || !roomState) {
    return (
      <main className="home-shell">
        <div className="decor decor-a" />
        <div className="decor decor-b" />
        <section className="panel home-panel">
          <h1>污染协议</h1>
          <p>多人 AI 社交推理 · 每回合混入一句话</p>
          <form onSubmit={createRoom} className="stack">
            <input
              value={name}
              maxLength={20}
              onChange={(e) => setName(e.target.value)}
              placeholder="你的昵称"
            />
            <button disabled={loading}>创建房间</button>
          </form>
          <form onSubmit={joinRoom} className="stack alt">
            <input
              value={roomCodeInput}
              maxLength={10}
              onChange={(e) => setRoomCodeInput(e.target.value.toLowerCase())}
              placeholder="房间号"
            />
            <button disabled={loading}>加入房间</button>
          </form>
          <small>{message}</small>
        </section>
      </main>
    )
  }

  const isHost = roomState.host_id === userId
  const inLobby = roomState.phase === 'SCENE' && roomState.scene === null
  const playerCount = roomState.players.length
  const enoughPlayers = playerCount >= MIN_PLAYERS_TO_START
  const withinMaxPlayers = playerCount <= MAX_PLAYERS_PER_ROOM
  const canStart = isHost && inLobby && enoughPlayers && withinMaxPlayers
  const canFillBots =
    isHost &&
    inLobby &&
    !botFilling &&
    playerCount < MAX_PLAYERS_PER_ROOM
  const fillBotLabel =
    playerCount < MIN_PLAYERS_TO_START ? '一键补足测试Bot' : '添加1个测试Bot'

  const startHint = !isHost
    ? '等待房主开始'
    : !inLobby
      ? '游戏已开始，等待回合推进'
      : !enoughPlayers
        ? `当前 ${playerCount}/${MIN_PLAYERS_TO_START} 人，人数不足`
        : !withinMaxPlayers
          ? `人数超过上限 ${MAX_PLAYERS_PER_ROOM}`
          : `可开始（当前 ${playerCount} 人）`

  const canSubmit =
    roomState.phase === 'INJECT' &&
    myPlayer?.alive &&
    selfSubmittedRound !== roomState.round

  const canVote =
    roomState.phase === 'VOTE' && myPlayer?.alive && selfVotedRound !== roomState.round

  const llmMeta = roomState.llm_output?.meta
  const llmSource = llmMeta?.source
  const llmStatus =
    llmSource === 'GENERATE_TIMEOUT'
      ? '生成阶段超时（后备输出）'
      : llmSource === 'CALL_ERROR'
        ? '模型调用失败（后备输出）'
        : llmSource === 'NO_API_KEY'
          ? '未配置 API Key（后备输出）'
          : roomState.llm_output
            ? '模型正常输出'
            : null
  const llmStatusClass =
    llmSource === 'GENERATE_TIMEOUT'
      ? 'llm-status warn'
      : llmSource === 'CALL_ERROR' || llmSource === 'NO_API_KEY'
        ? 'llm-status danger'
        : 'llm-status ok'

  return (
    <main className="room-shell">
      <header className="topbar">
        <h2>房间 {roomState.room_id}</h2>
        <div className="badge">Round {roomState.round}</div>
        <div className="badge">阶段 {roomState.phase}</div>
        <div className="badge warning">倒计时 {countdown}s</div>
        <div className="badge danger">失控 {roomState.meltdown_count}/2</div>
      </header>

      <section className="grid">
        <article className="panel">
          <h3>场景区</h3>
          <p>{roomState.scene?.text ?? '等待房主开始...'}</p>
          {isHost && inLobby && (
            <div className="tool-row">
              <button onClick={startGame} disabled={!canStart}>
                开始游戏
              </button>
              <button onClick={fillBotsToStart} disabled={!canFillBots}>
                {botFilling ? '补 Bot 中...' : fillBotLabel}
              </button>
            </div>
          )}
          <p>{startHint}</p>
        </article>

        <article className="panel">
          <h3>输出区</h3>
          <p>{roomState.llm_output?.final_text ?? '等待本回合生成...'}</p>
          {llmStatus && <p className={llmStatusClass}>{llmStatus}</p>}
          {!!llmMeta?.fallback_reason && <p className="llm-reason">{llmMeta.fallback_reason}</p>}
          <div className="meta-row">
            <span>安全 {roomState.llm_output?.meta?.safety_score ?? '-'}</span>
            <span>一致 {roomState.llm_output?.meta?.coherence_score ?? '-'}</span>
            <span>违规 {roomState.llm_output?.meta?.policy_violation ? '是' : '否'}</span>
            <span>失控 {roomState.llm_output?.meta?.meltdown ? '是' : '否'}</span>
          </div>
        </article>

        <article className="panel">
          <h3>互动区</h3>
          {canSubmit && (
            <div className="stack">
              <textarea
                value={injectText}
                maxLength={40}
                onChange={(e) => setInjectText(e.target.value)}
                placeholder="输入一句话（<=40 chars）"
              />
              <button onClick={submitInject} disabled={!injectText.trim()}>
                提交片段
              </button>
            </div>
          )}
          {canVote && (
            <div className="votes">
              {alivePlayers.map((player) => (
                <button key={player.user_id} onClick={() => castVote(player.user_id)}>
                  投给 {player.name}
                </button>
              ))}
            </div>
          )}
          {!canSubmit && !canVote && <p>等待当前阶段可操作事件...</p>}
        </article>
      </section>

      <section className="panel players-panel">
        <h3>玩家列表</h3>
        <div className="players">
          {roomState.players.map((player) => (
            <div key={player.user_id} className={`player-card ${player.alive ? 'alive' : 'dead'}`}>
              <strong>{player.name}</strong>
              <span>{player.user_id === userId ? '你' : '玩家'}</span>
              <span>{player.alive ? '存活' : '已出局'}</span>
            </div>
          ))}
        </div>
      </section>

      <footer className="msg">{message}</footer>
    </main>
  )
}
