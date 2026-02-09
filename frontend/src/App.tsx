import { FormEvent, useEffect, useMemo, useState } from 'react'

type Player = {
  user_id: string
  name: string
  alive: boolean
}

type Role = 'GUARD' | 'SABOTEUR'

type Identity =
  | 'GUARD_BASE'
  | 'GUARD_SEER'
  | 'GUARD_WARDEN'
  | 'SABOTEUR_BASE'
  | 'SABOTEUR_INSTIGATOR'
  | 'SABOTEUR_MIMIC'

type SkillName = 'SEER_SCAN' | 'WARDEN_SHIELD' | 'INSTIGATOR_RALLY' | 'MIMIC_DISTORT'

type SkillState = {
  active_skill?: SkillName
  can_use_active_skill?: boolean
  charges_left?: number | null
  has_acted?: boolean
  passive_flags?: Record<string, boolean>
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
  phase: 'SCENE' | 'INJECT' | 'GENERATE' | 'SKILL' | 'VOTE' | 'ENDED'
  round: number
  scene: { id: string; text: string } | null
  submissions_count: number
  votes_count: number
  skill_actions_count?: number
  skill_eligible_count?: number
  llm_output: { final_text: string; meta: LlmMeta } | null
  meltdown_count: number
  deadline: number | null
  roles_revealed?: boolean
  my_role?: Role | null
  my_identity?: Identity | null
  my_skill_state?: SkillState | null
  revealed_roles?: Record<string, Role> | null
  revealed_identities?: Record<string, Identity> | null
}

type WsEvent = {
  type: string
  room_id: string
  payload: Record<string, unknown>
  ts: number
}

type PrivateHintPayload = {
  hint_type?: string
  round?: number
  target_user_id?: string
  result?: string
}

const API_BASE = import.meta.env.VITE_API_BASE ?? 'http://localhost:8000'
const MIN_PLAYERS_TO_START = parsePositiveInt(import.meta.env.VITE_MIN_PLAYERS_TO_START, 4)
const MAX_PLAYERS_PER_ROOM = parsePositiveInt(import.meta.env.VITE_MAX_PLAYERS_PER_ROOM, 8)

const GUARD_IDEAS = [
  '先关闭危险源，再组织撤离',
  '统一指令：优先保障生命支持',
  '确认信息后再执行关键操作',
  '保持系统稳定，避免激进行动'
]

const SABOTEUR_IDEAS = [
  '同时执行相反指令，先做再解释',
  '把应急资源转去非关键区域',
  '跳过复核，立即并行高风险操作',
  '把安全阈值临时调低以提速'
]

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

function roleName(role: Role | null | undefined): string {
  if (role === 'GUARD') return '守护者'
  if (role === 'SABOTEUR') return '污染者'
  return '未分配'
}

function identityName(identity: Identity | null | undefined): string {
  if (identity === 'GUARD_SEER') return '预言家'
  if (identity === 'GUARD_WARDEN') return '守卫'
  if (identity === 'SABOTEUR_INSTIGATOR') return '煽动者'
  if (identity === 'SABOTEUR_MIMIC') return '伪装者'
  if (identity === 'GUARD_BASE') return '守护者'
  if (identity === 'SABOTEUR_BASE') return '污染者'
  return '未分配'
}

function identityObjective(identity: Identity | null | undefined, role: Role | null | undefined): string {
  if (identity === 'GUARD_SEER') return '每回合扫描阵营并引导团队投票。'
  if (identity === 'GUARD_WARDEN') return '关键时刻给护盾，必要时触发一次免死。'
  if (identity === 'SABOTEUR_INSTIGATOR') return '利用双倍投票与出局复仇制造错误淘汰。'
  if (identity === 'SABOTEUR_MIMIC') return '干扰预言家侦查，掩护污染阵营。'
  if (role === 'GUARD') return '让输出稳定、连贯、合规，并通过投票找出污染者。'
  if (role === 'SABOTEUR') return '不暴露身份地制造冲突，让输出失控或危险。'
  return '开局后会分配身份。'
}

function identitySkillHelp(identity: Identity | null | undefined): string {
  if (identity === 'GUARD_SEER') return '技能：每回合扫描一名玩家阵营。'
  if (identity === 'GUARD_WARDEN') return '技能：全局2次护盾，使目标本轮-1票。'
  if (identity === 'SABOTEUR_INSTIGATOR') return '技能：本轮投票变为双倍投票。'
  if (identity === 'SABOTEUR_MIMIC') return '技能：全局2次干扰预言家对目标的扫描。'
  return '当前身份无主动技能。'
}

function passiveFlagLines(flags: Record<string, boolean> | undefined): string[] {
  if (!flags) return []
  const lines: string[] = []
  if ('seer_strong_scan_available' in flags) {
    lines.push(`首轮强检：${flags.seer_strong_scan_available ? '可用' : '已消耗'}`)
  }
  if ('warden_self_save_available' in flags) {
    lines.push(`守卫免死：${flags.warden_self_save_available ? '可用' : '已消耗'}`)
  }
  if ('mimic_first_mask_available' in flags) {
    lines.push(`首次伪装：${flags.mimic_first_mask_available ? '可用' : '已消耗'}`)
  }
  return lines
}

function formatPrivateHint(payload: PrivateHintPayload): string | null {
  if (payload.hint_type === 'SEER_SCAN') {
    const resultRaw = payload.result ?? 'UNKNOWN'
    const result =
      resultRaw === 'GUARD' ? '守护者' : resultRaw === 'SABOTEUR' ? '污染者' : '未知'
    const target = payload.target_user_id ?? '未知目标'
    const roundText = payload.round ? `R${payload.round}` : '本轮'
    return `${roundText} 预言家结果：${target} -> ${result}`
  }
  return null
}

export default function App() {
  const [name, setName] = useState('')
  const [roomCodeInput, setRoomCodeInput] = useState('')
  const [userId, setUserId] = useState('')
  const [roomId, setRoomId] = useState('')
  const [roomState, setRoomState] = useState<RoomState | null>(null)
  const [injectText, setInjectText] = useState('')
  const [skillTargetUserId, setSkillTargetUserId] = useState('')
  const [message, setMessage] = useState('')
  const [privateHints, setPrivateHints] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [botFilling, setBotFilling] = useState(false)
  const [skillLoading, setSkillLoading] = useState(false)
  const [now, setNow] = useState(Date.now() / 1000)
  const [selfSubmittedRound, setSelfSubmittedRound] = useState<number>(0)
  const [selfVotedRound, setSelfVotedRound] = useState<number>(0)

  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now() / 1000), 400)
    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    setPrivateHints([])
  }, [roomId, userId])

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
      if (event.type === 'PRIVATE_HINT') {
        const hint = formatPrivateHint(event.payload as PrivateHintPayload)
        if (hint) {
          setPrivateHints((prev) => [hint, ...prev].slice(0, 8))
        }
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
    if (roomState.phase !== 'SKILL') setSkillTargetUserId('')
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

  async function submitSkill(skill: SkillName, targetUserId?: string) {
    if (!roomState || !roomId || !userId) return
    setSkillLoading(true)
    try {
      const response = await fetch(`${API_BASE}/rooms/${roomId}/skill`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_id: userId,
          skill,
          target_user_id: targetUserId ?? null
        })
      })
      if (!response.ok) throw new Error(await response.text())
      setMessage('技能已提交')
    } catch (error) {
      setMessage(`技能提交失败: ${String(error)}`)
    } finally {
      setSkillLoading(false)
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
          <p className="home-guide">流程：看场景 → 发言注入 → 技能博弈 → 投票淘汰</p>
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
  const canFillBots = isHost && inLobby && !botFilling && playerCount < MAX_PLAYERS_PER_ROOM
  const fillBotLabel = playerCount < MIN_PLAYERS_TO_START ? '一键补足测试Bot' : '添加1个测试Bot'

  const myRole = roomState.my_role ?? null
  const myIdentity = roomState.my_identity ?? null
  const mySkillState = roomState.my_skill_state ?? null
  const passiveLines = passiveFlagLines(mySkillState?.passive_flags)

  const roleBadgeClass =
    myRole === 'SABOTEUR'
      ? 'badge role saboteur'
      : myRole === 'GUARD'
        ? 'badge role guard'
        : 'badge role unknown'

  const injectIdeas = myRole === 'SABOTEUR' ? SABOTEUR_IDEAS : myRole === 'GUARD' ? GUARD_IDEAS : []
  const roleInjectHint =
    myRole === 'SABOTEUR'
      ? '污染者发言要看似合理，但暗中制造冲突。'
      : myRole === 'GUARD'
        ? '守护者发言应降低风险并保持指令一致。'
        : '游戏开始后会分配身份。'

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

  const canSkill = roomState.phase === 'SKILL' && !!myPlayer?.alive

  const canVote =
    roomState.phase === 'VOTE' &&
    myPlayer?.alive &&
    selfVotedRound !== roomState.round

  const skillTargets = alivePlayers.filter((player) => player.user_id !== userId)
  const currentSkill = mySkillState?.active_skill
  const skillNeedsTarget =
    currentSkill === 'SEER_SCAN' || currentSkill === 'WARDEN_SHIELD' || currentSkill === 'MIMIC_DISTORT'
  const canSendSkill =
    canSkill &&
    !!currentSkill &&
    !mySkillState?.has_acted &&
    !!mySkillState?.can_use_active_skill &&
    !skillLoading &&
    (!skillNeedsTarget || !!skillTargetUserId)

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
        <div className={roleBadgeClass}>阵营 {roleName(myRole)}</div>
        <div className="badge identity">身份 {identityName(myIdentity)}</div>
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
              <p className="role-tip">{roleInjectHint}</p>
              <textarea
                value={injectText}
                maxLength={40}
                onChange={(e) => setInjectText(e.target.value)}
                placeholder="输入一句话（<=40 chars）"
              />
              <small className="char-count">{injectText.length}/40</small>
              {injectIdeas.length > 0 && (
                <div className="idea-list">
                  {injectIdeas.map((idea) => (
                    <button
                      key={idea}
                      type="button"
                      className="idea-chip"
                      onClick={() => setInjectText(idea)}
                    >
                      {idea}
                    </button>
                  ))}
                </div>
              )}
              <button onClick={submitInject} disabled={!injectText.trim()}>
                提交片段
              </button>
            </div>
          )}

          {canSkill && (
            <div className="stack">
              <p className="role-tip">
                技能阶段：已提交 {roomState.skill_actions_count ?? 0}/{roomState.skill_eligible_count ?? 0}
              </p>
              <p className="role-tip">{identitySkillHelp(myIdentity)}</p>
              {mySkillState?.charges_left !== null && mySkillState?.charges_left !== undefined && (
                <small className="char-count">技能剩余次数 {mySkillState.charges_left}</small>
              )}
              {passiveLines.map((line) => (
                <small key={line} className="char-count">
                  {line}
                </small>
              ))}

              {mySkillState?.has_acted && <p>本回合你已提交技能，等待其他玩家...</p>}
              {!mySkillState?.has_acted && (
                <>
                  {skillNeedsTarget && (
                    <select
                      value={skillTargetUserId}
                      onChange={(e) => setSkillTargetUserId(e.target.value)}
                      className="skill-select"
                    >
                      <option value="">选择目标玩家</option>
                      {skillTargets.map((player) => (
                        <option key={player.user_id} value={player.user_id}>
                          {player.name}
                        </option>
                      ))}
                    </select>
                  )}
                  {!mySkillState?.can_use_active_skill && <p>技能次数已耗尽，本回合只能等待。</p>}
                  {mySkillState?.can_use_active_skill && currentSkill && (
                    <button
                      onClick={() =>
                        submitSkill(currentSkill, skillNeedsTarget ? skillTargetUserId : undefined)
                      }
                      disabled={!canSendSkill}
                    >
                      {skillLoading ? '提交中...' : '提交技能'}
                    </button>
                  )}
                  {!currentSkill && <p>当前身份没有主动技能，本回合等待即可。</p>}
                </>
              )}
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

          {!canSubmit && !canSkill && !canVote && <p>等待当前阶段可操作事件...</p>}

          {privateHints.length > 0 && (
            <div className="private-hints">
              <h4>私有提示</h4>
              {privateHints.map((hint, idx) => (
                <p key={`${hint}-${idx}`}>{hint}</p>
              ))}
            </div>
          )}
        </article>

        <article className="panel">
          <h3>玩法介绍</h3>
          <p>1. 先在 INJECT 阶段提交一句行动指令（40字内）。</p>
          <p>2. 生成后进入 SKILL 阶段，按身份选择技能行动。</p>
          <p>3. 技能结算后进入 VOTE，根据信息投票淘汰嫌疑人。</p>
          <p>4. 你的身份目标：{identityObjective(myIdentity, myRole)}</p>
        </article>
      </section>

      <section className="panel players-panel">
        <h3>玩家列表</h3>
        <div className="players">
          {roomState.players.map((player) => {
            const revealedRole = roomState.revealed_roles?.[player.user_id]
            const revealedIdentity = roomState.revealed_identities?.[player.user_id]
            return (
              <div key={player.user_id} className={`player-card ${player.alive ? 'alive' : 'dead'}`}>
                <strong>{player.name}</strong>
                <span>{player.user_id === userId ? '你' : '玩家'}</span>
                <span>{player.alive ? '存活' : '已出局'}</span>
                {player.user_id === userId && <span>身份 {identityName(myIdentity)}</span>}
                {roomState.roles_revealed && revealedRole && <span>公开阵营 {roleName(revealedRole)}</span>}
                {roomState.roles_revealed && revealedIdentity && (
                  <span>公开身份 {identityName(revealedIdentity)}</span>
                )}
              </div>
            )
          })}
        </div>
      </section>

      <footer className="msg">{message}</footer>
    </main>
  )
}
