import { useEffect, useRef, useState } from 'react'
import {
  Archive, ArrowLeft, Bot, ChevronDown, Clock3, Command, FileCode2,
  Folder, Inbox, LoaderCircle, MessageSquare, PanelLeft, RefreshCw,
  Search, Sparkles, Terminal, User, X,
} from 'lucide-react'

type Source = 'all' | 'codex' | 'claude'
type Message = { id: string; role: string; content: string; timestamp: string | null }
type Session = {
  id: string; source: 'codex' | 'claude'; title: string; project: string; cwd: string | null;
  startedAt: string | null; updatedAt: string | null; messageCount: number; preview: string; messages?: Message[]
}

const sourceMeta = {
  codex: { label: 'Codex', icon: Command, color: 'orange' },
  claude: { label: 'Claude Code', icon: Sparkles, color: 'violet' },
} as const

function formatDate(value: string | null) {
  if (!value) return '未知时间'
  const date = new Date(value)
  const now = new Date()
  const diff = now.getTime() - date.getTime()
  if (diff < 86_400_000 && date.getDate() === now.getDate()) return date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  if (diff < 7 * 86_400_000) return `${Math.max(1, Math.floor(diff / 86_400_000))} 天前`
  return date.toLocaleDateString('zh-CN', { month: 'short', day: 'numeric' })
}

function App() {
  const [source, setSource] = useState<Source>('all')
  const [query, setQuery] = useState('')
  const [debouncedQuery, setDebouncedQuery] = useState('')
  const [sessions, setSessions] = useState<Session[]>([])
  const [selected, setSelected] = useState<Session | null>(null)
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [sidebarOpen, setSidebarOpen] = useState(true)
  const [refreshKey, setRefreshKey] = useState(0)
  const [counts, setCounts] = useState({ all: 0, codex: 0, claude: 0 })
  const [loadingMore, setLoadingMore] = useState(false)
  const searchInput = useRef<HTMLInputElement>(null)

  useEffect(() => { const timer = setTimeout(() => setDebouncedQuery(query), 220); return () => clearTimeout(timer) }, [query])
  useEffect(() => {
    const onShortcut = (event: KeyboardEvent) => { if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); searchInput.current?.focus() } }
    window.addEventListener('keydown', onShortcut)
    return () => window.removeEventListener('keydown', onShortcut)
  }, [])
  useEffect(() => {
    let cancelled = false
    setLoading(true); setError('')
    fetch(`/api/sessions?q=${encodeURIComponent(debouncedQuery)}&source=${source}&limit=100`)
      .then((response) => { if (!response.ok) throw new Error('无法连接后端'); return response.json() })
      .then((data) => { if (!cancelled) { setSessions(data.items); setTotal(data.total); setCounts(data.counts || { all: data.total, codex: 0, claude: 0 }) } })
      .catch(() => { if (!cancelled) setError('暂时无法连接本地服务，请先启动后端') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [debouncedQuery, source, refreshKey])

  async function loadMore() {
    if (loadingMore || sessions.length >= total) return
    setLoadingMore(true)
    try {
      const response = await fetch(`/api/sessions?q=${encodeURIComponent(debouncedQuery)}&source=${source}&limit=100&offset=${sessions.length}`)
      if (!response.ok) throw new Error('load failed')
      const data = await response.json()
      setSessions((current) => [...current, ...data.items])
    } finally { setLoadingMore(false) }
  }
  async function openSession(item: Session) {
    const response = await fetch(`/api/sessions/${item.id}`)
    if (response.ok) setSelected(await response.json())
  }

  return <div className="app-shell">
    <header className="topbar">
      <div className="brand"><div className="brand-mark"><Inbox size={17} strokeWidth={2.5} /></div><span>Session Manager</span><span className="local-pill">LOCAL</span></div>
      <div className="topbar-actions"><span className="shortcut-hint"><Command size={13} /> K</span><button className="icon-button" title="刷新" onClick={() => setRefreshKey((value) => value + 1)}><RefreshCw size={16} /></button><button className="icon-button mobile-toggle" onClick={() => setSidebarOpen((value) => !value)}><PanelLeft size={17} /></button></div>
    </header>
    <div className="layout">
      <aside className={`sidebar ${sidebarOpen ? '' : 'collapsed'}`}>
        <div className="sidebar-section"><div className="section-label">会话来源</div>
          <NavItem active={source === 'all'} icon={<Archive size={16} />} label="全部会话" count={counts.all} onClick={() => setSource('all')} />
          <NavItem active={source === 'codex'} icon={<Command size={16} />} label="Codex" count={counts.codex} tone="orange" onClick={() => setSource('codex')} />
          <NavItem active={source === 'claude'} icon={<Sparkles size={16} />} label="Claude Code" count={counts.claude} tone="violet" onClick={() => setSource('claude')} />
        </div>
        <div className="sidebar-footer"><div className="storage-dot" /><div><strong>本地模式</strong><span>数据只来自本机</span></div></div>
      </aside>
      <main className="main-content">
        <div className="content-head"><div><p className="eyebrow">WORKSPACE / SESSIONS</p><h1>会话</h1><p className="subheading">浏览并检索你的编程对话记录</p></div><button className="filter-button"><Clock3 size={15} /> 最近更新 <ChevronDown size={14} /></button></div>
        <div className="search-wrap"><Search size={18} /><input ref={searchInput} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索会话标题、项目或内容…" autoFocus /><span className="search-shortcut">⌘ K</span>{query && <button className="clear-search" onClick={() => setQuery('')}><X size={15} /></button>}</div>
        <div className="list-meta"><span>{loading ? '正在读取…' : `${total} 个会话`}</span>{debouncedQuery && <span className="query-label">匹配 “{debouncedQuery}”</span>}</div>
        {error ? <EmptyState icon={<Terminal size={25} />} title="服务未连接" detail={error} /> : loading ? <div className="loading-state"><LoaderCircle className="spin" size={23} /><span>正在读取本地会话…</span></div> : sessions.length === 0 ? <EmptyState icon={<MessageSquare size={25} />} title={query ? '没有找到匹配会话' : '还没有会话记录'} detail={query ? '尝试换一个关键词' : '启动 Codex 或 Claude Code 后，会话会自动出现在这里'} /> : <div className="session-list">{sessions.map((item) => <SessionCard key={item.id} item={item} onClick={() => openSession(item)} />)}{sessions.length < total && <button className="load-more" onClick={loadMore} disabled={loadingMore}>{loadingMore ? <LoaderCircle className="spin" size={15} /> : null}{loadingMore ? '正在加载…' : `加载更多（还有 ${total - sessions.length} 个）`}</button>}</div>}
      </main>
    </div>
    {selected && <DetailPanel session={selected} onClose={() => setSelected(null)} />}
  </div>
}

function NavItem({ active, icon, label, count, tone, onClick }: { active: boolean; icon: React.ReactNode; label: string; count: number; tone?: string; onClick: () => void }) {
  return <button className={`nav-item ${active ? 'active' : ''}`} onClick={onClick}><span className={`nav-icon ${tone || ''}`}>{icon}</span><span>{label}</span><small>{count}</small></button>
}
function SessionCard({ item, onClick }: { item: Session; onClick: () => void }) {
  const meta = sourceMeta[item.source]; const Icon = meta.icon
  return <button className="session-card" onClick={onClick}><div className="card-top"><div className={`source-badge ${meta.color}`}><Icon size={13} />{meta.label}</div><time>{formatDate(item.updatedAt)}</time></div><h2>{item.title}</h2><div className="card-meta"><span><Folder size={13} /> {item.project || '本地项目'}</span><span><MessageSquare size={13} /> {item.messageCount}</span></div>{item.preview && <p>{item.preview}</p>}</button>
}
function EmptyState({ icon, title, detail }: { icon: React.ReactNode; title: string; detail: string }) { return <div className="empty-state"><div className="empty-icon">{icon}</div><h2>{title}</h2><p>{detail}</p></div> }
function DetailPanel({ session, onClose }: { session: Session; onClose: () => void }) {
  const meta = sourceMeta[session.source]; const Icon = meta.icon
  return <div className="detail-overlay" onClick={onClose}><section className="detail-panel" onClick={(event) => event.stopPropagation()}><div className="detail-header"><button className="back-button" onClick={onClose}><ArrowLeft size={17} /> 返回会话列表</button><button className="icon-button" onClick={onClose}><X size={17} /></button></div><div className="detail-title"><div className={`source-badge ${meta.color}`}><Icon size={14} />{meta.label}</div><h1>{session.title}</h1><div className="detail-meta"><span><Folder size={14} /> {session.cwd || session.project}</span><span><Clock3 size={14} /> {formatDate(session.updatedAt)} 更新</span></div></div><div className="messages">{(session.messages || []).map((message) => <div className={`message ${message.role}`} key={message.id}><div className="message-avatar">{message.role === 'user' ? <User size={14} /> : <Bot size={14} />}</div><div className="message-body"><div className="message-label">{message.role === 'user' ? '你' : message.role === 'system' ? '系统' : meta.label}<time>{formatDate(message.timestamp)}</time></div><div className="message-content">{message.content}</div></div></div>)}</div></section></div>
}

export default App
