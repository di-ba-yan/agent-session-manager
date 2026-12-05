export type Message = {
  id: string
  role: string
  content: string
  timestamp: string | null
}

export type Session = {
  id: string
  source: string
  title: string
  project: string
  cwd: string | null
  startedAt: string | null
  updatedAt: string | null
  messageCount: number
  promptPreview: string
  firstPromptPreview?: string
  responsePreview: string
  preview: string
  matchPreview?: string | null
  matchRole?: string | null
  matchCount?: number
  starred?: boolean
  messages?: Message[]
}

export type ProjectSummary = {
  name: string
  count: number
}

export function tokenizeQuery(query: string): string[] {
  const seen: string[] = []
  for (const part of query.trim().split(/\s+/)) {
    const lower = part.toLowerCase()
    if (lower && !seen.includes(lower)) seen.push(lower)
  }
  return seen
}

export function consumeLegacyStarredIds(): string[] {
  try {
    const raw = window.localStorage.getItem('session-manager:starred')
    if (!raw) return []
    const parsed = JSON.parse(raw)
    window.localStorage.removeItem('session-manager:starred')
    return Array.isArray(parsed) ? parsed.filter((item): item is string => typeof item === 'string') : []
  } catch {
    return []
  }
}

export function loadViewMode(): 'card' | 'compact' {
  try {
    return window.localStorage.getItem('session-manager:view') === 'compact' ? 'compact' : 'card'
  } catch {
    return 'card'
  }
}

export function saveViewMode(mode: 'card' | 'compact'): void {
  try {
    window.localStorage.setItem('session-manager:view', mode)
  } catch {
    // Ignore storage errors.
  }
}

export function loadSidebarWidth(fallback = 224): number {
  try {
    const raw = Number(window.localStorage.getItem('session-manager:sidebar-width'))
    return Number.isFinite(raw) && raw >= 180 && raw <= 380 ? raw : fallback
  } catch {
    return fallback
  }
}

export function saveSidebarWidth(width: number): void {
  try {
    window.localStorage.setItem('session-manager:sidebar-width', String(Math.round(width)))
  } catch {
    // Ignore storage errors.
  }
}

export function visibleMessages(session: Session): Message[] {
  return (session.messages || []).filter((message) => !message.content.trimStart().startsWith('<environment_context>'))
}

const SOURCE_LABELS: Record<string, string> = {
  codex: 'Codex',
  claude: 'Claude Code',
  pi: 'Pi Agent',
  opencode: 'OpenCode',
  'deepseek-harness': 'DeepSeek Harness',
  'antigravity-cli': 'Antigravity CLI',
}

function roleLabel(role: string, source: Session['source']): string {
  if (role === 'user') return '你的输入'
  if (role === 'system') return '系统'
  if (role === 'tool') return '工具输出'
  return SOURCE_LABELS[source] || source
}

export function sessionToMarkdown(session: Session, messages = visibleMessages(session)): string {
  const metadata = [
    `- 来源：${roleLabel('assistant', session.source)}`,
    `- 项目：${session.project || '本地项目'}`,
    session.cwd ? `- 工作目录：${session.cwd}` : '',
    session.updatedAt ? `- 更新时间：${session.updatedAt}` : '',
  ].filter(Boolean)

  const conversation = messages.map((message) => {
    const timestamp = message.timestamp ? ` · ${message.timestamp}` : ''
    return `## ${roleLabel(message.role, session.source)}${timestamp}\n\n${message.content.trim()}`
  })

  return [`# ${session.title || '未命名会话'}`, metadata.join('\n'), ...conversation].filter(Boolean).join('\n\n') + '\n'
}

export function sessionToJson(session: Session, messages = visibleMessages(session)): string {
  const { messages: _messages, ...metadata } = session
  return JSON.stringify({ ...metadata, messages }, null, 2) + '\n'
}

export async function copyText(value: string): Promise<boolean> {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
      return true
    }
  } catch {
    // Fall back to the textarea method for browsers that deny clipboard access.
  }

  const textarea = document.createElement('textarea')
  try {
    textarea.value = value
    textarea.setAttribute('readonly', '')
    textarea.style.position = 'fixed'
    textarea.style.opacity = '0'
    document.body.appendChild(textarea)
    textarea.select()
    return document.execCommand('copy')
  } catch {
    return false
  } finally {
    textarea.remove()
  }
}

function filenamePart(value: string): string {
  return value
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 72)
}

export function downloadSession(session: Session, format: 'markdown' | 'json', content: string): void {
  const extension = format === 'markdown' ? 'md' : 'json'
  const mimeType = format === 'markdown' ? 'text/markdown;charset=utf-8' : 'application/json;charset=utf-8'
  const name = filenamePart(session.title) || filenamePart(session.project) || 'session'
  const blob = new Blob([content], { type: mimeType })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${name}-${session.id.slice(0, 8)}.${extension}`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}
