import { useEffect, useRef, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Archive, ArrowLeft, Bot, CalendarDays, Clock3, Command, Folder, Inbox, LoaderCircle, MessageSquare, PanelLeft, RefreshCw, Search, Sparkles, Terminal, User, X } from 'lucide-react'

type Source = 'all' | 'codex' | 'claude'
type Sort = 'updated_desc' | 'updated_asc' | 'created_desc' | 'created_asc'
type Message = { id: string; role: string; content: string; timestamp: string | null }
type Session = {
  id: string; source: 'codex' | 'claude'; title: string; project: string; cwd: string | null;
  startedAt: string | null; updatedAt: string | null; messageCount: number;
  promptPreview: string; responsePreview: string; preview: string; messages?: Message[]
}
const sourceMeta = {
  codex: { label: 'Codex', icon: Command, color: 'orange' },
  claude: { label: 'Claude Code', icon: Sparkles, color: 'violet' },
} as const
const sortOptions: { value: Sort; label: string }[] = [
  { value: 'updated_desc', label: '最近更新' }, { value: 'updated_asc', label: '最早更新' },
  { value: 'created_desc', label: '最近创建' }, { value: 'created_asc', label: '最早创建' },
]
function formatDate(value: string | null, detailed = false) {
  if (!value) return '未知时间'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '未知时间'
  return date.toLocaleString('zh-CN', detailed
    ? { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }
    : { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}
function dayBoundary(value: string, end = false) {
  if (!value) return ''
  const date = new Date(`${value}T${end ? '23:59:59.999' : '00:00:00'}`)
  return date.toISOString()
}
function paramsFor(filters: { q: string; source: Source; project: string; from: string; to: string; sort: Sort }, offset = 0) {
  const params = new URLSearchParams({ q: filters.q, source: filters.source, project: filters.project, sort: filters.sort, limit: '50', offset: String(offset) })
  if (filters.from) params.set('from', dayBoundary(filters.from))
  if (filters.to) params.set('to', dayBoundary(filters.to, true))
  return params
}

function App() {
  const [source, setSource] = useState<Source>('all')
  const [query, setQuery] = useState('')
  const [search, setSearch] = useState('')
  const [project, setProject] = useState('')
  const [projectSearch, setProjectSearch] = useState('')
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [sort, setSort] = useState<Sort>('updated_desc')
  const [sessions, setSessions] = useState<Session[]>([])
  const [selected, setSelected] = useState<Session | null>(null)
  const [total, setTotal] = useState(0)
  const [counts, setCounts] = useState({ all: 0, codex: 0, claude: 0 })
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')
  const [backupLoading, setBackupLoading] = useState(false)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const searchInput = useRef<HTMLInputElement>(null)
  const filters = { q: search, source, project: projectSearch, from, to, sort }
  const hasFilters = Boolean(query || project || from || to || source !== 'all')

  useEffect(() => { const timer = setTimeout(() => setSearch(query.trim()), 250); return () => clearTimeout(timer) }, [query])
  useEffect(() => { const timer = setTimeout(() => setProjectSearch(project.trim()), 250); return () => clearTimeout(timer) }, [project])
  useEffect(() => {
    const shortcut = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') { event.preventDefault(); searchInput.current?.focus() }
      if (event.key === 'Escape') setSelected(null)
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [])
  useEffect(() => {
    const controller = new AbortController()
    setLoading(true); setError('')
    fetch(`/api/sessions?${paramsFor(filters)}`, { signal: controller.signal })
      .then((response) => { if (!response.ok) throw new Error('无法连接后端'); return response.json() })
      .then((data) => { setSessions(data.items); setTotal(data.total); setCounts(data.counts) })
      .catch((cause) => { if (cause.name !== 'AbortError') setError('暂时无法连接本地服务，请先启动后端') })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [search, source, projectSearch, from, to, sort, refreshKey])
  async function loadMore() {
    if (loadingMore || sessions.length >= total) return
    setLoadingMore(true)
    try {
      const response = await fetch(`/api/sessions?${paramsFor(filters, sessions.length)}`)
      if (!response.ok) throw new Error('加载失败')
      const data = await response.json()
      setSessions((current) => [...current, ...data.items])
    } catch { setError('加载更多会话失败，请重试') }
    finally { setLoadingMore(false) }
  }
  async function openSession(item: Session) {
    try {
      const response = await fetch(`/api/sessions/${item.id}`)
      if (!response.ok) throw new Error('会话不存在')
      setSelected(await response.json())
    } catch { setError('读取会话详情失败，请重试') }
  }
  function resetFilters() { setQuery(''); setProject(''); setFrom(''); setTo(''); setSource('all') }
  function downloadBackup() {
    if (backupLoading) return
    const params = new URLSearchParams({ q: filters.q, source: filters.source, project: filters.project })
    if (filters.from) params.set('from', dayBoundary(filters.from))
    if (filters.to) params.set('to', dayBoundary(filters.to, true))
    const anchor = document.createElement('a')
    anchor.href = `/api/backup?${params.toString()}`
    anchor.download = ''
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    setBackupLoading(true)
    window.setTimeout(() => setBackupLoading(false), 1200)
  }

  return <div className="app-shell">
    <header className="topbar">
      <div className="brand"><img className="brand-mark" src="/icon.svg" alt="" width="28" height="28" /><span>Session Manager</span><span className="local-pill">LOCAL</span></div>
      <div className="topbar-actions"><span className="shortcut-hint"><Command size={13} /> K</span><button className="backup-button" title={hasFilters ? '备份当前筛选结果' : '备份全部会话'} onClick={downloadBackup} disabled={backupLoading}><Archive size={15} /> <span>{backupLoading ? '准备中…' : hasFilters ? '备份筛选' : '备份全部'}</span></button><button className="icon-button" title="刷新" onClick={() => setRefreshKey((value) => value + 1)}><RefreshCw size={16} /></button><button className="icon-button mobile-toggle" title="切换侧栏" onClick={() => setSidebarOpen((value) => !value)}><PanelLeft size={17} /></button></div>
    </header>
    <div className="layout">
      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`}>
        <div className="sidebar-section"><div className="section-label">会话来源</div>
          <NavItem active={source === 'all'} icon={<Inbox size={16} />} label="全部会话" count={counts.all} onClick={() => { setSource('all'); setSidebarOpen(false) }} />
          <NavItem active={source === 'codex'} icon={<Command size={16} />} label="Codex" count={counts.codex} tone="orange" onClick={() => { setSource('codex'); setSidebarOpen(false) }} />
          <NavItem active={source === 'claude'} icon={<Sparkles size={16} />} label="Claude Code" count={counts.claude} tone="violet" onClick={() => { setSource('claude'); setSidebarOpen(false) }} />
        </div>
        <div className="sidebar-footer"><div className="storage-dot" /><div><strong>本地模式</strong><span>数据只来自本机</span></div></div>
      </aside>
      <main className="main-content">
        <div className="content-head"><div><p className="eyebrow">WORKSPACE / SESSIONS</p><h1>会话</h1><p className="subheading">在 Codex 和 Claude Code 记录中快速找到重要对话</p></div></div>
        <div className="search-wrap"><Search size={18} /><input ref={searchInput} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索标题、提问或完整对话…" /><span className="search-shortcut">⌘ K</span>{query && <button className="clear-search" title="清除搜索" onClick={() => setQuery('')}><X size={15} /></button>}</div>
        <div className="filter-row">
          <label className="project-filter"><Folder size={15} /><input value={project} onChange={(event) => setProject(event.target.value)} placeholder="筛选项目或路径" /></label>
          <label className="date-filter"><CalendarDays size={15} /><span>从</span><input type="date" value={from} max={to || undefined} onChange={(event) => setFrom(event.target.value)} aria-label="起始日期" /></label>
          <label className="date-filter"><span>至</span><input type="date" value={to} min={from || undefined} onChange={(event) => setTo(event.target.value)} aria-label="结束日期" /></label>
          <label className="sort-filter"><Clock3 size={15} /><select value={sort} onChange={(event) => setSort(event.target.value as Sort)} aria-label="排序方式">{sortOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
          {hasFilters && <button className="reset-filters" onClick={resetFilters}>清除筛选</button>}
        </div>
        <div className="list-meta"><span>{loading ? '正在读取…' : `${total} 个会话`}</span>{search && <span className="query-label">匹配 “{search}”</span>}</div>
        {error ? <EmptyState icon={<Terminal size={25} />} title="读取失败" detail={error} /> : loading ? <div className="loading-state"><LoaderCircle className="spin" size={23} /><span>正在读取本地会话…</span></div> : sessions.length === 0 ? <EmptyState icon={<MessageSquare size={25} />} title="没有找到会话" detail={hasFilters ? '尝试调整关键词或筛选条件' : '启动 Codex 或 Claude Code 后，会话会自动出现在这里'} /> : <div className="session-list">{sessions.map((item) => <SessionCard key={item.id} item={item} onClick={() => openSession(item)} />)}{sessions.length < total && <button className="load-more" onClick={loadMore} disabled={loadingMore}>{loadingMore && <LoaderCircle className="spin" size={15} />}{loadingMore ? '正在加载…' : `加载更多（还有 ${total - sessions.length} 个）`}</button>}</div>}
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
  return <button className="session-card" onClick={onClick}>
    <div className="card-top"><div className={`source-badge ${meta.color}`}><Icon size={13} />{meta.label}</div><time>{formatDate(item.updatedAt)}</time></div>
    <h2>{item.title}</h2>
    <div className="card-meta"><span><Folder size={13} /> {item.project || '本地项目'}</span><span><MessageSquare size={13} /> {item.messageCount} 条消息</span></div>
    <div className="card-excerpts"><div><strong>最近提问</strong><p>{item.promptPreview || '暂无用户消息'}</p></div><div><strong>助手回复</strong><p>{item.responsePreview || '暂无助手回复'}</p></div></div>
  </button>
}
function EmptyState({ icon, title, detail }: { icon: React.ReactNode; title: string; detail: string }) { return <div className="empty-state"><div className="empty-icon">{icon}</div><h2>{title}</h2><p>{detail}</p></div> }
function DetailPanel({ session, onClose }: { session: Session; onClose: () => void }) {
  const meta = sourceMeta[session.source]; const Icon = meta.icon
  const messages = (session.messages || []).filter((message) => !message.content.trimStart().startsWith('<environment_context>'))
  return <div className="detail-overlay" onClick={onClose}><section className="detail-panel" onClick={(event) => event.stopPropagation()}>
    <div className="detail-header"><button className="back-button" onClick={onClose}><ArrowLeft size={17} /> 返回列表</button><span>{messages.length} 条消息</span><button className="icon-button" title="关闭" onClick={onClose}><X size={17} /></button></div>
    <div className="detail-title"><div className={`source-badge ${meta.color}`}><Icon size={14} />{meta.label}</div><h1>{session.title}</h1><div className="detail-meta"><span><Folder size={14} /> {session.cwd || session.project}</span><span><Clock3 size={14} /> 更新于 {formatDate(session.updatedAt, true)}</span></div></div>
    <div className="conversation-head"><span>对话记录</span><small>按时间顺序</small></div>
    <div className="messages">{messages.map((message, index) => <div className={`message ${message.role}`} key={message.id}><div className="timeline-column"><div className="message-avatar">{message.role === 'user' ? <User size={15} /> : <Bot size={15} />}</div>{index < messages.length - 1 && <div className="timeline-line" />}</div><div className="message-body"><div className="message-label"><strong>{message.role === 'user' ? '你的输入' : message.role === 'system' ? '系统' : meta.label}</strong><time>{formatDate(message.timestamp)}</time></div><div className="message-content markdown-body"><ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown></div></div></div>)}</div>
  </section></div>
}
export default App
