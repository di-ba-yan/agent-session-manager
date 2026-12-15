import { isValidElement, useCallback, useEffect, useMemo, useRef, useState, type HTMLAttributes, type MouseEvent, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { Archive, ArrowLeft, Bot, CalendarDays, Check, ChevronDown, ChevronUp, Clock3, Code, Command, Copy, Download, Eye, FileJson, Folder, Inbox, LayoutGrid, List, LoaderCircle, MessageSquare, PanelLeft, RefreshCw, Search, Sparkles, Star, Terminal, User, X } from 'lucide-react'
import { copyText, consumeLegacyStarredIds, downloadSession, loadSidebarWidth, loadViewMode, saveSidebarWidth, saveViewMode, sessionToJson, sessionToMarkdown, tokenizeQuery, visibleMessages, type ProjectSummary, type Session } from './session-utils'

type Source = 'all' | string
type Sort = 'updated_desc' | 'updated_asc' | 'created_desc' | 'created_asc' | 'relevance'
type ViewMode = 'card' | 'compact'
type DatePreset = 'all' | 'today' | '7d' | '30d' | 'custom'
type BackupJob = { id: string; phase: 'queued' | 'packing' | 'ready' | 'error'; completed: number; total: number; completedBytes?: number; totalBytes?: number; currentFile?: string; error?: string; downloadUrl?: string }
type Provider = { id: string; name: string; color?: string; enabled?: boolean }
const sourceMeta: Record<string, { label: string; icon: typeof Command; color: string }> = {
  codex: { label: 'Codex', icon: Command, color: 'orange' },
  claude: { label: 'Claude Code', icon: Sparkles, color: 'violet' },
  pi: { label: 'Pi Agent', icon: Bot, color: 'teal' },
  opencode: { label: 'OpenCode', icon: Terminal, color: 'blue' },
  'deepseek-harness': { label: 'DeepSeek Harness', icon: Sparkles, color: 'cyan' },
  'antigravity-cli': { label: 'Antigravity CLI', icon: Terminal, color: 'emerald' },
}
function providerMeta(provider: Provider | string): { label: string; icon: typeof Command; color: string } {
  const id = typeof provider === 'string' ? provider : provider.id
  const fallback = typeof provider === 'string' ? provider : provider.name
  return sourceMeta[id] || { label: fallback, icon: Bot, color: typeof provider === 'string' ? 'slate' : (provider.color || 'slate') }
}
const sortOptions: { value: Sort; label: string }[] = [
  { value: 'updated_desc', label: '最近更新' },
  { value: 'relevance', label: '相关度优先' },
  { value: 'updated_asc', label: '最早更新' },
  { value: 'created_desc', label: '最近创建' },
  { value: 'created_asc', label: '最早创建' },
]
function formatDate(value: string | null, detailed = false) {
  if (!value) return '未知时间'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '未知时间'
  if (detailed) {
    return date.toLocaleString('zh-CN', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  }
  const now = new Date()
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime()
  const targetDayStart = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime()
  const diffDays = Math.round((todayStart - targetDayStart) / 86_400_000)
  const timePart = date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
  if (diffDays === 0) return `今天 ${timePart}`
  if (diffDays === 1) return `昨天 ${timePart}`
  if (date.getFullYear() === now.getFullYear()) {
    return date.toLocaleString('zh-CN', { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  }
  return date.toLocaleString('zh-CN', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}
function localDateInputValue(offsetDays = 0): string {
  const date = new Date()
  date.setDate(date.getDate() + offsetDays)
  const y = date.getFullYear()
  const m = String(date.getMonth() + 1).padStart(2, '0')
  const d = String(date.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}
function escapeRegex(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
function HighlightText({ text, tokens }: { text: string; tokens: string[] }) {
  if (!text || tokens.length === 0) return <>{text}</>
  const pattern = new RegExp(`(${tokens.map(escapeRegex).join('|')})`, 'gi')
  const parts = text.split(pattern)
  return <>{parts.map((part, idx) => idx % 2 === 1 ? <mark key={idx} className="hl">{part}</mark> : part)}</>
}
function highlightNode(node: ReactNode, tokens: string[]): ReactNode {
  if (tokens.length === 0 || node === null || node === undefined || typeof node === 'boolean') return node
  if (typeof node === 'string') return <HighlightText text={node} tokens={tokens} />
  if (typeof node === 'number') return <HighlightText text={String(node)} tokens={tokens} />
  if (Array.isArray(node)) return node.map((child, idx) => <span key={idx}>{highlightNode(child, tokens)}</span>)
  if (isValidElement<{ children?: ReactNode }>(node) && node.type !== 'pre' && node.type !== 'code') {
    if (node.props.children === undefined) return node
    return { ...node, props: { ...node.props, children: highlightNode(node.props.children, tokens) } }
  }
  return node
}
function dayBoundary(value: string, end = false) {
  if (!value) return ''
  const date = new Date(`${value}T${end ? '23:59:59.999' : '00:00:00'}`)
  return date.toISOString()
}
function paramsFor(filters: { q: string; source: Source; project: string; from: string; to: string; sort: Sort; starred: boolean }, offset = 0) {
  const params = new URLSearchParams({ q: filters.q, source: filters.source, project: filters.project, sort: filters.sort, limit: '50', offset: String(offset) })
  if (filters.starred) params.set('starred', 'true')
  if (filters.from) params.set('from', dayBoundary(filters.from))
  if (filters.to) params.set('to', dayBoundary(filters.to, true))
  return params
}
function formatBytes(value: number) {
  if (!value) return '0 B'
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} KB`
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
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
  const [datePreset, setDatePreset] = useState<DatePreset>('all')
  const [sessions, setSessions] = useState<Session[]>([])
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [starredCount, setStarredCount] = useState(0)
  const [starredOnly, setStarredOnly] = useState(false)
  const [viewMode, setViewMode] = useState<ViewMode>(() => loadViewMode())
  const [selected, setSelected] = useState<Session | null>(null)
  const [total, setTotal] = useState(0)
  const [counts, setCounts] = useState<Record<string, number>>({ all: 0 })
  const [providers, setProviders] = useState<Provider[]>([
    { id: 'codex', name: 'Codex', color: 'orange' },
    { id: 'claude', name: 'Claude Code', color: 'violet' },
  ])
  const [loading, setLoading] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [error, setError] = useState('')
  const [backupJob, setBackupJob] = useState<BackupJob | null>(null)
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [sidebarWidth, setSidebarWidth] = useState<number>(() => loadSidebarWidth(224))
  const [resizingSidebar, setResizingSidebar] = useState(false)
  const [refreshKey, setRefreshKey] = useState(0)
  const searchInput = useRef<HTMLInputElement>(null)
  const filters = { q: search, source, project: projectSearch, from, to, sort, starred: starredOnly }
  const hasFilters = Boolean(query || project || from || to || source !== 'all' || starredOnly)
  const searchTokens = useMemo(() => tokenizeQuery(search), [search])

  useEffect(() => {
    const legacyIds = consumeLegacyStarredIds()
    if (legacyIds.length === 0) return
    fetch('/api/starred/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids: legacyIds }),
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && typeof data.starredCount === 'number') setStarredCount(data.starredCount)
        setRefreshKey((value) => value + 1)
      })
      .catch(() => undefined)
  }, [])

  useEffect(() => { const timer = setTimeout(() => setSearch(query.trim()), 250); return () => clearTimeout(timer) }, [query])
  useEffect(() => { const timer = setTimeout(() => setProjectSearch(project.trim()), 250); return () => clearTimeout(timer) }, [project])
  useEffect(() => {
    fetch('/api/providers').then((response) => response.ok ? response.json() : []).then((data: Provider[]) => {
      if (Array.isArray(data) && data.length) setProviders(data.filter((item) => item.enabled !== false))
    }).catch(() => undefined)
  }, [refreshKey])
  useEffect(() => {
    if (!backupJob?.id) return
    let active = true
    let timer: number | undefined
    const poll = async () => {
      try {
        const response = await fetch(`/api/backups/${backupJob.id}`)
        if (!response.ok) throw new Error('无法读取备份状态')
        const next = await response.json() as BackupJob
        if (!active) return
        setBackupJob({ ...next, id: next.id || backupJob.id })
        if (next.phase === 'ready' && next.downloadUrl) {
          const anchor = document.createElement('a')
          anchor.href = next.downloadUrl
          anchor.download = ''
          document.body.appendChild(anchor)
          anchor.click()
          anchor.remove()
          window.setTimeout(() => { if (active) setBackupJob(null) }, 1800)
        } else if (next.phase !== 'error') {
          timer = window.setTimeout(poll, 600)
        }
      } catch (cause) {
        if (active) setBackupJob({ ...backupJob, phase: 'error', error: cause instanceof Error ? cause.message : '备份状态读取失败' })
      }
    }
    poll()
    return () => { active = false; if (timer) window.clearTimeout(timer) }
  }, [backupJob?.id])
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
      .then((data) => {
        setSessions(data.items)
        setTotal(data.total)
        setCounts(data.counts)
        if (typeof data.starredCount === 'number') setStarredCount(data.starredCount)
        if (Array.isArray(data.projects)) setProjects(data.projects)
      })
      .catch((cause) => { if (cause.name !== 'AbortError') setError('暂时无法连接本地服务，请先启动后端') })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [search, source, projectSearch, from, to, sort, starredOnly, refreshKey])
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
  function resetFilters() {
    setQuery(''); setProject(''); setFrom(''); setTo(''); setDatePreset('all'); setSource('all'); setStarredOnly(false)
  }
  function applyDatePreset(preset: Exclude<DatePreset, 'custom'>) {
    setDatePreset(preset)
    if (preset === 'all') { setFrom(''); setTo(''); return }
    const today = localDateInputValue(0)
    setTo(today)
    if (preset === 'today') setFrom(today)
    else if (preset === '7d') setFrom(localDateInputValue(-6))
    else setFrom(localDateInputValue(-29))
  }
  async function toggleStar(id: string) {
    const current = sessions.find((item) => item.id === id)?.starred ?? (selected?.id === id ? Boolean(selected.starred) : false)
    const nextStarred = !current
    setSessions((prev) => {
      if (starredOnly && !nextStarred) return prev.filter((item) => item.id !== id)
      return prev.map((item) => (item.id === id ? { ...item, starred: nextStarred } : item))
    })
    if (starredOnly && !nextStarred) setTotal((t) => Math.max(0, t - 1))
    setSelected((prev) => (prev && prev.id === id ? { ...prev, starred: nextStarred } : prev))
    setStarredCount((c) => Math.max(0, c + (nextStarred ? 1 : -1)))
    try {
      const response = await fetch(`/api/sessions/${id}/star`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ starred: nextStarred }),
      })
      if (!response.ok) throw new Error('收藏状态更新失败')
      const data = await response.json() as { starred: boolean; starredCount?: number }
      if (typeof data.starredCount === 'number') setStarredCount(data.starredCount)
    } catch {
      setRefreshKey((value) => value + 1)
    }
  }
  function changeViewMode(mode: ViewMode) {
    setViewMode(mode)
    saveViewMode(mode)
  }
  function toggleProjectFilter(name: string) {
    setProject((current) => (current.trim() === name ? '' : name))
  }
  function startSidebarResize(event: MouseEvent) {
    event.preventDefault()
    const startX = event.clientX
    const startWidth = sidebarWidth
    let latestWidth = startWidth
    setResizingSidebar(true)
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    const onMove = (moveEvent: globalThis.MouseEvent) => {
      latestWidth = Math.min(380, Math.max(180, startWidth + (moveEvent.clientX - startX)))
      setSidebarWidth(latestWidth)
    }
    const onUp = () => {
      setResizingSidebar(false)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      saveSidebarWidth(latestWidth)
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
  }
  async function downloadBackup() {
    if (backupJob && ['queued', 'packing', 'ready'].includes(backupJob.phase)) return
    const params = new URLSearchParams({ q: filters.q, source: filters.source, project: filters.project })
    if (filters.from) params.set('from', dayBoundary(filters.from))
    if (filters.to) params.set('to', dayBoundary(filters.to, true))
    setBackupJob({ id: '', phase: 'queued', completed: 0, total: 0, completedBytes: 0, totalBytes: 0 })
    try {
      const response = await fetch(`/api/backups?${params.toString()}`, { method: 'POST' })
      if (!response.ok) throw new Error('无法创建备份任务')
      const data = await response.json() as { id: string }
      setBackupJob({ id: data.id, phase: 'queued', completed: 0, total: 0, completedBytes: 0, totalBytes: 0 })
    } catch (cause) {
      setBackupJob({ id: '', phase: 'error', completed: 0, total: 0, error: cause instanceof Error ? cause.message : '备份失败' })
    }
  }

  const backupActive = backupJob?.phase === 'queued' || backupJob?.phase === 'packing' || backupJob?.phase === 'ready'
  const backupProgress = backupJob?.totalBytes ? `${formatBytes(backupJob.completedBytes || 0)}/${formatBytes(backupJob.totalBytes)}` : backupJob?.total ? `${backupJob.completed}/${backupJob.total}` : ''
  const backupLabel = backupJob?.phase === 'error' ? '备份失败' : backupJob?.phase === 'queued' ? '准备中…' : backupJob?.phase === 'packing' ? (backupProgress ? `归档 ${backupProgress}` : '扫描会话…') : backupJob?.phase === 'ready' ? '下载中…' : hasFilters ? '备份筛选' : '备份全部'
  const backupTitle = backupJob?.phase === 'packing' && backupJob.currentFile ? `正在归档 ${backupJob.currentFile}` : backupJob?.phase === 'error' ? backupJob.error : hasFilters ? '备份当前筛选结果' : '备份全部会话'

  return <div className="app-shell">
    <div className="layout">
      <aside className={`sidebar ${sidebarOpen ? 'open' : ''}`} style={{ width: `${sidebarWidth}px` }}>
        <div className="sidebar-top">
          <div className="brand sidebar-brand"><img className="brand-mark" src="/icon.svg" alt="" width="24" height="24" /><span>Session Manager</span></div>
          <div className="sidebar-sections">
            <div className="sidebar-section"><div className="section-label">会话来源</div>
              <NavItem active={source === 'all' && !starredOnly} icon={<Inbox size={16} />} label="全部会话" count={counts.all || 0} onClick={() => { setSource('all'); setStarredOnly(false); setSidebarOpen(false) }} />
              <NavItem active={starredOnly} icon={<Star size={16} />} label="已收藏" count={starredCount} tone="amber" onClick={() => { setStarredOnly((v) => !v); setSidebarOpen(false) }} />
              {providers.map((provider) => { const meta = providerMeta(provider); const Icon = meta.icon; return <NavItem key={provider.id} active={source === provider.id && !starredOnly} icon={<Icon size={16} />} label={meta.label} count={counts[provider.id] || 0} tone={meta.color} onClick={() => { setSource(provider.id); setStarredOnly(false); setSidebarOpen(false) }} /> })}
            </div>
            {projects.length > 0 && <div className="sidebar-section"><div className="section-label">常用项目</div>
              {projects.slice(0, 8).map((proj) => <NavItem key={proj.name} active={project.trim() === proj.name} icon={<Folder size={15} />} label={proj.name} count={proj.count} onClick={() => { toggleProjectFilter(proj.name); setSidebarOpen(false) }} />)}
            </div>}
          </div>
        </div>
        <div className="sidebar-footer"><div className="storage-dot" /><div><strong>本地模式</strong><span>数据只来自本机</span></div></div>
        <div className={`sidebar-resizer ${resizingSidebar ? 'is-active' : ''}`} title="拖动调整侧栏宽度" onMouseDown={startSidebarResize} />
      </aside>
      <main className="main-content">
        <div className="content-head">
          <div className="content-head-title">
            <button className="icon-button mobile-toggle" title="切换侧栏" onClick={() => setSidebarOpen((value) => !value)}><PanelLeft size={17} /></button>
            <h1>会话</h1>
            <p className="subheading">跨工具快速检索本地 AI 编码对话记录</p>
          </div>
          <div className="topbar-actions">
            <button className={`backup-button ${backupActive ? 'is-busy' : ''} ${backupJob?.phase === 'error' ? 'is-error' : ''}`} title={backupTitle} onClick={downloadBackup} disabled={backupActive}><Archive size={15} className={backupActive ? 'spin' : ''} /> <span>{backupLabel}</span></button>
            <button className="icon-button" title="刷新" onClick={() => setRefreshKey((value) => value + 1)}><RefreshCw size={16} /></button>
          </div>
        </div>
        <div className="search-wrap"><Search size={18} /><input ref={searchInput} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索标题、项目、提问或对话内容（支持空格分词）…" />{query ? <button className="clear-search" title="清除搜索" onClick={() => setQuery('')}><X size={15} /></button> : <button type="button" className="search-shortcut" title="快捷键 ⌘K" onClick={() => searchInput.current?.focus()}>⌘ K</button>}</div>
        <div className="filter-row">
          <label className="project-filter"><Folder size={15} /><input list="project-suggestions" value={project} onChange={(event) => setProject(event.target.value)} placeholder="筛选项目或路径" />{project && <button type="button" className="clear-inline" title="清除项目筛选" onClick={() => setProject('')}><X size={13} /></button>}</label>
          <datalist id="project-suggestions">{projects.map((proj) => <option key={proj.name} value={proj.name} />)}</datalist>
          <div className="date-presets" role="group" aria-label="快捷时间筛选">
            {([['all', '全部'], ['today', '今天'], ['7d', '近7天'], ['30d', '近30天']] as const).map(([key, label]) => (
              <button key={key} type="button" className={`preset-pill ${datePreset === key ? 'active' : ''}`} onClick={() => applyDatePreset(key)}>{label}</button>
            ))}
          </div>
          <label className="date-filter"><CalendarDays size={15} /><span>从</span><input type="date" value={from} max={to || undefined} onChange={(event) => { setFrom(event.target.value); setDatePreset('custom') }} aria-label="起始日期" /></label>
          <label className="date-filter"><span>至</span><input type="date" value={to} min={from || undefined} onChange={(event) => { setTo(event.target.value); setDatePreset('custom') }} aria-label="结束日期" /></label>
          <label className="sort-filter"><Clock3 size={15} /><select value={sort} onChange={(event) => setSort(event.target.value as Sort)} aria-label="排序方式">{sortOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>
          {hasFilters && <button className="reset-filters" onClick={resetFilters}>清除筛选</button>}
        </div>
        <div className="list-meta">
          <div className="list-meta-left"><span>{loading ? '正在读取…' : starredOnly ? `${total} 个已收藏会话` : `${total} 个会话`}</span>{search && <span className="query-label">匹配 “{search}”</span>}</div>
          <div className="view-toggle" role="group" aria-label="视图切换">
            <button type="button" className={viewMode === 'card' ? 'active' : ''} title="卡片视图" onClick={() => changeViewMode('card')}><LayoutGrid size={14} /></button>
            <button type="button" className={viewMode === 'compact' ? 'active' : ''} title="紧凑列表视图" onClick={() => changeViewMode('compact')}><List size={14} /></button>
          </div>
        </div>
        {error ? <EmptyState icon={<Terminal size={25} />} title="读取失败" detail={error} /> : loading ? <div className="loading-state"><LoaderCircle className="spin" size={23} /><span>正在读取本地会话…</span></div> : sessions.length === 0 ? <EmptyState icon={<MessageSquare size={25} />} title={starredOnly ? '暂无已收藏会话' : '没有找到会话'} detail={starredOnly ? '点击任意会话卡片右上角的星标即可收藏' : hasFilters ? '尝试调整关键词或筛选条件' : '启动任意已配置的 Agent 后，会话会自动出现在这里'} /> : <div className={`session-list ${viewMode === 'compact' ? 'is-compact' : ''}`}>{sessions.map((item) => <SessionCard key={item.id} item={item} viewMode={viewMode} showSourceBadge={source === 'all'} tokens={searchTokens} starred={Boolean(item.starred)} activeProject={project.trim()} onToggleStar={() => toggleStar(item.id)} onSelectProject={toggleProjectFilter} onClick={() => openSession(item)} />)}{sessions.length < total && <button className="load-more" onClick={loadMore} disabled={loadingMore}>{loadingMore && <LoaderCircle className="spin" size={15} />}{loadingMore ? '正在加载…' : `加载更多（还有 ${total - sessions.length} 个）`}</button>}</div>}
      </main>
    </div>
    {selected && <DetailPanel session={selected} initialQuery={search} starred={Boolean(selected.starred)} onToggleStar={() => toggleStar(selected.id)} onClose={() => setSelected(null)} />}
  </div>
}
function NavItem({ active, icon, label, count, tone, onClick }: { active: boolean; icon: React.ReactNode; label: string; count: number; tone?: string; onClick: () => void }) {
  return <button className={`nav-item ${active ? 'active' : ''}`} onClick={onClick} title={label}><span className={`nav-icon ${tone || ''}`}>{icon}</span><span className="nav-label">{label}</span><small>{count}</small></button>
}
function SessionCard({
  item, viewMode, showSourceBadge, tokens, starred, activeProject, onToggleStar, onSelectProject, onClick,
}: {
  item: Session
  viewMode: ViewMode
  showSourceBadge: boolean
  tokens: string[]
  starred: boolean
  activeProject: string
  onToggleStar: () => void
  onSelectProject: (name: string) => void
  onClick: () => void
}) {
  const meta = providerMeta(item.source); const Icon = meta.icon
  const [copiedPath, setCopiedPath] = useState(false)
  const projectName = item.project || '本地项目'
  const isProjectActive = Boolean(item.project && activeProject === item.project)
  const handleCopyPath = async (event: MouseEvent) => {
    event.stopPropagation()
    if (!item.cwd) return
    if (await copyText(item.cwd)) {
      setCopiedPath(true)
      window.setTimeout(() => setCopiedPath(false), 1400)
    }
  }
  const handleStar = (event: MouseEvent) => {
    event.stopPropagation()
    onToggleStar()
  }
  const handleProject = (event: MouseEvent) => {
    event.stopPropagation()
    if (item.project) onSelectProject(item.project)
  }

  if (viewMode === 'compact') {
    return <div className="session-row" role="button" tabIndex={0} onClick={onClick} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick() } }}>
      <div className="row-main">
        <div className="row-head">
          {showSourceBadge && <span className={`source-badge ${meta.color}`}><Icon size={12} />{meta.label}</span>}
          <h2 className="row-title"><HighlightText text={item.title} tokens={tokens} /></h2>
        </div>
        {item.matchPreview && <p className="row-match"><span className="match-pill">命中 {item.matchCount || 1}</span><span className="row-match-text"><HighlightText text={item.matchPreview} tokens={tokens} /></span></p>}
      </div>
      <div className="row-meta">
        {item.project && <button type="button" className={`project-chip ${isProjectActive ? 'active' : ''}`} title={item.cwd || item.project} onClick={handleProject}><Folder size={12} /> <HighlightText text={projectName} tokens={tokens} /></button>}
        <span className="row-count"><MessageSquare size={12} /> {item.messageCount}</span>
        <time title={formatDate(item.updatedAt, true)}>{formatDate(item.updatedAt)}</time>
        <button type="button" className={`card-icon-btn ${starred ? 'is-starred' : ''}`} title={starred ? '取消收藏' : '收藏会话'} onClick={handleStar}><Star size={14} fill={starred ? 'currentColor' : 'none'} /></button>
      </div>
    </div>
  }

  return <div className={`session-card ${starred ? 'is-starred' : ''}`} role="button" tabIndex={0} onClick={onClick} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick() } }}>
    <div className="card-top">
      <div className="card-top-left">
        {showSourceBadge ? <div className={`source-badge ${meta.color}`}><Icon size={13} />{meta.label}</div>
          : <button type="button" className={`project-chip ${isProjectActive ? 'active' : ''}`} title={item.cwd || projectName} onClick={handleProject}><Folder size={12} /> <HighlightText text={projectName} tokens={tokens} /></button>}
      </div>
      <div className="card-top-right">
        <div className="card-quick-actions">
          {item.cwd && <button type="button" className="card-icon-btn" title={`复制目录：${item.cwd}`} onClick={handleCopyPath}>{copiedPath ? <Check size={13} /> : <Copy size={13} />}</button>}
          <button type="button" className={`card-icon-btn ${starred ? 'is-starred' : ''}`} title={starred ? '取消收藏' : '收藏会话'} onClick={handleStar}><Star size={14} fill={starred ? 'currentColor' : 'none'} /></button>
        </div>
        <time title={formatDate(item.updatedAt, true)}>{formatDate(item.updatedAt)}</time>
      </div>
    </div>
    <h2 className="card-title"><HighlightText text={item.title} tokens={tokens} /></h2>
    <div className="card-meta">
      {showSourceBadge && <button type="button" className={`project-chip ${isProjectActive ? 'active' : ''}`} title={item.cwd || projectName} onClick={handleProject}><Folder size={13} /> <HighlightText text={projectName} tokens={tokens} /></button>}
      <span><MessageSquare size={13} /> {item.messageCount} 条消息</span>
      {item.matchCount ? <span className="match-count-tag">命中 {item.matchCount} 条消息</span> : null}
    </div>
    <div className="card-excerpts">
      {item.matchPreview ? (
        <div className="match-excerpt"><strong>命中片段</strong><p><HighlightText text={item.matchPreview} tokens={tokens} /></p></div>
      ) : (
        <>
          {item.firstPromptPreview && item.firstPromptPreview !== item.promptPreview && (
            <div><strong>首次提问</strong><p><HighlightText text={item.firstPromptPreview} tokens={tokens} /></p></div>
          )}
          <div><strong>{item.firstPromptPreview && item.firstPromptPreview !== item.promptPreview ? '最近提问' : '首次提问'}</strong><p><HighlightText text={item.promptPreview || '暂无用户消息'} tokens={tokens} /></p></div>
        </>
      )}
      <div><strong>助手回复</strong><p><HighlightText text={item.responsePreview || '暂无助手回复'} tokens={tokens} /></p></div>
    </div>
  </div>
}
function EmptyState({ icon, title, detail }: { icon: React.ReactNode; title: string; detail: string }) { return <div className="empty-state"><div className="empty-icon">{icon}</div><h2>{title}</h2><p>{detail}</p></div> }
function DetailPanel({ session, initialQuery = '', starred, onToggleStar, onClose }: { session: Session; initialQuery?: string; starred: boolean; onToggleStar: () => void; onClose: () => void }) {
  const meta = providerMeta(session.source); const Icon = meta.icon
  const messages = useMemo(() => visibleMessages(session), [session])
  const [notice, setNotice] = useState('')
  const [inQuery, setInQuery] = useState(initialQuery)
  const [matchCursor, setMatchCursor] = useState(0)
  const [rawMessageIds, setRawMessageIds] = useState<Set<string>>(() => new Set())
  const messageRefs = useRef<Record<string, HTMLDivElement | null>>({})
  const noticeTimer = useRef<number | undefined>(undefined)
  useEffect(() => () => { if (noticeTimer.current) window.clearTimeout(noticeTimer.current) }, [])
  useEffect(() => { setInQuery(initialQuery); setMatchCursor(0) }, [session.id, initialQuery])
  useEffect(() => { setRawMessageIds(new Set()) }, [session.id])
  const inTokens = useMemo(() => tokenizeQuery(inQuery), [inQuery])
  const matchedIds = useMemo(() => {
    if (inTokens.length === 0) return []
    return messages
      .filter((message) => {
        const lower = message.content.toLowerCase()
        return inTokens.some((token) => lower.includes(token))
      })
      .map((message) => message.id)
  }, [messages, inTokens])
  const activeMatchId = matchedIds.length > 0 ? matchedIds[matchCursor % matchedIds.length] : null
  useEffect(() => {
    if (!activeMatchId) return
    const target = messageRefs.current[activeMatchId]
    target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [activeMatchId, matchCursor])
  const jumpMatch = (delta: number) => {
    if (matchedIds.length === 0) return
    setMatchCursor((current) => (current + delta + matchedIds.length) % matchedIds.length)
  }
  const toggleRawMessage = useCallback((messageId: string) => {
    setRawMessageIds((current) => {
      const next = new Set(current)
      if (next.has(messageId)) next.delete(messageId)
      else next.add(messageId)
      return next
    })
  }, [])
  const showNotice = useCallback((message: string) => {
    setNotice(message)
    if (noticeTimer.current) window.clearTimeout(noticeTimer.current)
    noticeTimer.current = window.setTimeout(() => setNotice(''), 1800)
  }, [])
  const copy = useCallback(async (value: string, message: string) => {
    showNotice(await copyText(value) ? message : '复制失败，请检查浏览器权限')
  }, [showNotice])
  const exportFile = useCallback((format: 'markdown' | 'json', content: string) => {
    downloadSession(session, format, content)
    showNotice(format === 'markdown' ? 'Markdown 已导出' : 'JSON 已导出')
  }, [session, showNotice])
  const markdownComponents = useMemo(() => {
    const wrap = (Tag: 'p' | 'li' | 'blockquote' | 'td' | 'th' | 'h1' | 'h2' | 'h3' | 'h4' | 'strong' | 'em') =>
      ({ children, node: _node, ...props }: HTMLAttributes<HTMLElement> & { node?: unknown }) =>
        <Tag {...props}>{highlightNode(children, inTokens)}</Tag>
    return {
      pre: (props: HTMLAttributes<HTMLPreElement> & { node?: unknown }) => <CodeBlock {...props} onCopy={(value) => copy(value, '代码已复制')} />,
      p: wrap('p'),
      li: wrap('li'),
      blockquote: wrap('blockquote'),
      td: wrap('td'),
      th: wrap('th'),
      h1: wrap('h1'),
      h2: wrap('h2'),
      h3: wrap('h3'),
      h4: wrap('h4'),
      strong: wrap('strong'),
      em: wrap('em'),
    }
  }, [copy, inTokens])
  const messageNodes = useMemo(() => messages.map((message, index) => {
    const isMatched = matchedIds.includes(message.id)
    const isActiveMatch = activeMatchId === message.id
    const isRaw = rawMessageIds.has(message.id)
    return <div
      ref={(el) => { messageRefs.current[message.id] = el }}
      className={`message ${message.role} ${isMatched ? 'is-matched' : ''} ${isActiveMatch ? 'is-active-match' : ''}`}
      key={message.id}
    >
      <div className="timeline-column"><div className="message-avatar">{message.role === 'user' ? <User size={15} /> : <Bot size={15} />}</div>{index < messages.length - 1 && <div className="timeline-line" />}</div>
      <div className="message-body">
        <div className="message-label">
          <strong>{message.role === 'user' ? '你的输入' : message.role === 'system' ? '系统' : message.role === 'tool' ? '工具输出' : meta.label}</strong>
          <time title={formatDate(message.timestamp, true)}>{formatDate(message.timestamp)}</time>
          <div className="message-controls">
            <button
              type="button"
              className={`message-view-toggle ${isRaw ? 'active' : ''}`}
              aria-pressed={isRaw}
              aria-label={isRaw ? '渲染 Markdown' : '查看原文'}
              title={isRaw ? '渲染 Markdown' : '查看原文'}
              onClick={() => toggleRawMessage(message.id)}
            >
              {isRaw ? <Eye size={14} /> : <Code size={14} />}
            </button>
            <button type="button" className="message-action" title="复制这条消息" aria-label="复制这条消息" onClick={() => copy(message.content, '消息已复制')}><Copy size={13} /></button>
          </div>
        </div>
        {isRaw
          ? <pre className="message-content raw-markdown">{message.content}</pre>
          : <div className="message-content markdown-body"><ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>{message.content}</ReactMarkdown></div>}
      </div>
    </div>
  }), [messages, meta, copy, matchedIds, activeMatchId, markdownComponents, rawMessageIds, toggleRawMessage])
  return <div className="detail-overlay" onClick={onClose}><section className="detail-panel" onClick={(event) => event.stopPropagation()}>
    <div className="detail-header"><button className="back-button" onClick={onClose}><ArrowLeft size={17} /> 返回列表</button><div className="detail-actions"><span>{messages.length} 条消息</span><button className={`detail-action ${starred ? 'is-starred' : ''}`} title={starred ? '取消收藏' : '收藏会话'} onClick={onToggleStar}><Star size={14} fill={starred ? 'currentColor' : 'none'} /><span>{starred ? '已收藏' : '收藏'}</span></button><button className="detail-action" title="复制完整会话（Markdown）" onClick={() => copy(sessionToMarkdown(session, messages), '会话已复制')}><Copy size={14} /><span>复制</span></button><button className="detail-action" title="导出 Markdown" onClick={() => exportFile('markdown', sessionToMarkdown(session, messages))}><Download size={14} /><span>MD</span></button><button className="detail-action" title="导出 JSON" onClick={() => exportFile('json', sessionToJson(session, messages))}><FileJson size={14} /><span>JSON</span></button><button className="icon-button" title="关闭" onClick={onClose}><X size={17} /></button></div></div>
    <div className="detail-title"><div className={`source-badge ${meta.color}`}><Icon size={14} />{meta.label}</div><h1>{session.title}</h1><div className="detail-meta">{session.cwd ? <button type="button" className="detail-copy-path" title="点击复制工作目录路径" onClick={() => copy(session.cwd!, '目录路径已复制')}><Folder size={14} /> <span>{session.cwd}</span> <Copy size={12} /></button> : <span><Folder size={14} /> {session.project}</span>}<span><Clock3 size={14} /> 更新于 {formatDate(session.updatedAt, true)}</span></div></div>
    <div className="conversation-head">
      <div className="conversation-title"><span>对话记录</span><small>按时间顺序</small></div>
      <div className="in-session-search">
        <Search size={13} />
        <input value={inQuery} onChange={(e) => { setInQuery(e.target.value); setMatchCursor(0) }} onKeyDown={(e) => { if (e.key === 'Enter') jumpMatch(e.shiftKey ? -1 : 1) }} placeholder="在当前对话中查找…" />
        {inQuery && (
          <>
            <span className="in-search-count">{matchedIds.length > 0 ? `${(matchCursor % matchedIds.length) + 1}/${matchedIds.length}` : '0/0'}</span>
            <button type="button" title="上一处" disabled={matchedIds.length === 0} onClick={() => jumpMatch(-1)}><ChevronUp size={13} /></button>
            <button type="button" title="下一处" disabled={matchedIds.length === 0} onClick={() => jumpMatch(1)}><ChevronDown size={13} /></button>
            <button type="button" title="清除" onClick={() => setInQuery('')}><X size={12} /></button>
          </>
        )}
      </div>
    </div>
    <div className="messages">{messageNodes}</div>
    {notice && <div className="copy-notice" role="status">{notice}</div>}
  </section></div>
}

function textFromNode(value: ReactNode): string {
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  if (Array.isArray(value)) return value.map(textFromNode).join('')
  if (isValidElement(value)) return textFromNode(value.props.children)
  return ''
}

function CodeBlock({ children, onCopy, node: _node, ...props }: Omit<HTMLAttributes<HTMLPreElement>, 'onCopy'> & { onCopy: (value: string) => void; node?: unknown }) {
  return <div className="code-block-wrap"><button className="code-copy" title="复制代码" onClick={() => onCopy(textFromNode(children))}><Copy size={13} /></button><pre {...props}>{children}</pre></div>
}
export default App
