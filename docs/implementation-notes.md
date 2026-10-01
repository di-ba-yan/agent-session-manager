# Session Manager 实现总结

> 记录日期：2026-09-30
> 
> 用途：为后续功能调整、UI 迭代和问题排查提供统一上下文。

## 1. 项目目标

Session Manager 是一个个人本地使用的多 Agent 会话查看工具，重点是：

- 不需要认证
- 不依赖远程服务
- 直接读取本机会话文件
- 快速搜索、筛选和阅读历史对话
- 代码保持简单，方便后续维护

当前技术栈：

- 前端：Vite、React、TypeScript、Tailwind CSS、pnpm
- 后端：uv、Python、FastAPI
- 数据源：本地 JSONL / JSON 会话文件
- PostgreSQL：当前未启用，因为本地文件已经是现有会话的事实来源

## 2. 当前功能

### 会话发现

后端默认扫描：

- Codex：`~/.codex/sessions/**/*.jsonl`
- Claude Code：`~/.claude/projects/**/*.jsonl`
- Pi Agent：`~/.pi/agent/sessions/**/*.jsonl` 或 `~/.pi/sessions/**/*.jsonl`
- OpenCode：`~/.local/share/opencode/storage/`
- DeepSeek Harness：`~/.dsh` 下的 `session*.jsonl` / `session*.jsonl.zstd` 会话目录

可以通过环境变量覆盖：

```bash
CODEX_HOME=/path/to/codex
CLAUDE_HOME=/path/to/claude
PI_HOME=/path/to/pi
OPENCODE_HOME=/path/to/opencode
DEEPSEEK_HARNESS_HOME=/path/to/dsh
```

扫描结果使用文件修改时间和文件大小做缓存指纹。文件没有变化时，不会重复解析整个 JSONL 文件。

### 搜索与筛选

列表接口支持组合使用以下条件：

- `q`：搜索标题、项目、工作目录、用户提问、助手回复和完整消息内容
- `source`：`all` 或 `/api/providers` 返回的 Agent ID
- `project`：匹配项目名称和工作目录
- `from` / `to`：按会话最后更新时间筛选日期范围
- `sort`：`updated_desc`、`updated_asc`、`created_desc`、`created_asc`
- `limit` / `offset`：分页

接口示例：

```text
GET /api/sessions?q=parser&source=codex&project=session-manager&from=2026-09-01&to=2026-09-30&sort=updated_desc
```

侧边栏的来源数量会按照当前搜索、项目和日期条件重新统计。

### 列表内容

每张会话卡片展示：

- 来源：已启用的 Agent
- 最近更新时间
- 最近一次用户提问作为标题
- 项目名称
- 消息数量
- 最近一次用户提问摘要
- 最近一次助手回复摘要

`<environment_context>` 不作为标题或用户核心问题展示，避免环境信息污染列表。

### 详情阅读

点击会话后打开详情抽屉，包含：

- 来源、会话标题、工作目录、更新时间
- 消息总数
- 按时间顺序排列的对话时间线
- 用户、助手、系统角色区分
- Markdown、代码块、列表、表格和引用的基础排版
- 点击遮罩、返回按钮或 `Esc` 关闭详情
- 复制完整会话为 Markdown
- 导出当前会话为 Markdown 或 JSON
- 复制单条消息和代码块

复制完整会话与导出会保持详情页当前可见内容，不包含隐藏的环境上下文。各 Agent 的原始会话文件应使用顶部备份下载。

## 3. 后端模块结构

后端不再把所有逻辑放在一个文件中，当前职责如下：

```text
backend/app/
├── main.py       # uvicorn 入口，只导出 app
├── api.py        # FastAPI 应用、路由、响应转换
├── config.py     # 各 Agent 根目录配置
├── models.py     # Message、Session、Source 数据模型
├── parser.py     # JSONL / JSON 读取和统一会话解析
├── adapters.py   # Codex、Claude、Pi、OpenCode、DeepSeek Harness 适配器
├── backup.py     # 原始 JSONL 归档、清单和流式下载
├── store.py      # 文件扫描、缓存、筛选、排序、计数
└── utils.py      # 时间、文本摘要、排序辅助函数
```

后续后端改动建议：

- 新增会话格式时，新增或修改 `adapters.py` 中的适配器；解析细节集中在 `parser.py`
- 新增筛选、排序、分页逻辑时，修改 `store.py`
- 新增或调整 HTTP 参数时，修改 `api.py`
- 备份格式和归档写入逻辑集中在 `backup.py`，不要在路由中拼接 ZIP 内容
- 不要把解析规则、文件扫描和路由逻辑重新放回 `main.py`
- `Session` 对外字段使用当前 camelCase 命名，前端依赖这些字段名称

## 4. 前端布局约定

当前页面采用本地工作台风格：

- 顶部栏：品牌、刷新、快捷键提示
- 左侧栏：来源筛选和数量统计
- 主区域：搜索、组合筛选、会话列表
- 详情：右侧宽面板，用于完整对话阅读

为减少大屏两侧空白，当前布局已经调整为：

- 主布局不再限制在 `1440px`
- 侧栏宽度约 `208px`
- 主内容区使用剩余宽度
- 桌面端会话列表使用自适应双列
- 详情面板宽度为 `min(1080px, 82vw)`
- 移动端恢复单列和全屏详情

后续 UI 调整建议：

- 继续保持信息密度优先，避免无意义的大块留白
- 新增筛选条件时优先放入 `.filter-row`
- 列表卡片优先展示用户问题和助手摘要，不要只展示文件名
- 详情页优先保证长文本、代码和路径的可读性
- 修改桌面布局后，必须同时检查 `700px` 以下移动端断点

## 5. 启动与构建

安装依赖：

```bash
make install
```

同时启动前后端：

```bash
make dev
```

单独启动：

```bash
make frontend
make backend
```

构建前端：

```bash
make build
```

访问地址：

- 前端：`http://localhost:5173`
- 后端：`http://127.0.0.1:8000`

## 6. 已完成的验证

当前修改已验证：

- `pnpm build` 构建通过
- `python3 -m compileall -q backend/app` 通过
- `GET /api/health` 正常
- `GET /api/sessions` 正常
- Codex 和 Claude Code JSONL 解析正常
- 来源筛选、项目筛选、日期筛选和排序正常
- 分页和来源计数一致
- 本机真实数据可正常读取

## 7. 会话备份

顶部的“备份全部”会下载一个 `session-manager-backup-*.zip` 文件。存在搜索、来源、项目或日期筛选时，按钮会变为“备份筛选”，只归档当前筛选命中的会话。

压缩包包含：

- `codex/` 和 `claude/` 下的原始 JSONL 文件，内容不经过重新序列化
- `manifest.json`，记录格式版本、生成时间、来源、相对路径、文件大小、修改时间和会话数量

前端使用异步备份接口：先 `POST /api/backups` 创建任务，再轮询 `GET /api/backups/{id}` 获取扫描和归档进度，任务就绪后从 `/api/backups/{id}/download` 下载。参数与会话列表的 `q`、`source`、`project`、`from`、`to` 一致。归档先写入临时文件，再以流式响应下载；发送完成后临时文件自动删除。原有 `GET /api/backup` 仍保留，供脚本直接调用。

## 8. 后续可考虑的方向

这些内容目前没有实现，后续如果需要应优先评估数据量和复杂度：

- 按消息角色筛选
- 按会话是否包含代码、工具调用或错误筛选
- 更快的持久化全文索引
- 会话收藏、标签和隐藏
- 大型会话的虚拟滚动
- 解析器的独立 fixture 测试

如果本地会话量明显增长，优先优化 `store.py` 的索引方式和前端详情页渲染，再考虑引入 PostgreSQL。当前 JSONL 文件应继续作为原始数据来源。
