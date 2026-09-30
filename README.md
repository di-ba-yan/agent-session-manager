# Session Manager

本次实现与后续维护约定请先阅读：[实现总结与维护参考](docs/implementation-notes.md)。

用于本地查看和检索 Codex 与 Claude Code 会话的轻量工具。数据直接读取本机的 JSONL 会话文件，不需要登录或数据库。

## 启动

推荐使用 Makefile：

```bash
make install
make dev
```

也可以直接使用 pnpm：

```bash
pnpm install
pnpm --dir frontend install
pnpm dev
```

常用命令：

```bash
make frontend  # 仅启动前端
make backend   # 仅启动后端
make build     # 构建前端
```

打开 <http://localhost:5055>。

后端默认读取：

- Codex：`~/.codex/sessions/**/*.jsonl`
- Claude Code：`~/.claude/projects/**/*.jsonl`

可以用 `CODEX_HOME` 和 `CLAUDE_HOME` 环境变量覆盖目录。后端 API 位于 `http://127.0.0.1:8055`。

## 后端结构

后端按职责拆分为独立模块：

- `app/config.py`：本地数据目录配置
- `app/models.py`：会话和消息数据模型
- `app/parser.py`：Codex / Claude Code JSONL 解析
- `app/store.py`：文件扫描、缓存、筛选和排序
- `app/api.py`：FastAPI 路由和响应转换
- `app/main.py`：uvicorn 应用入口

## 检索能力

页面支持组合使用以下条件：

- 关键词：搜索标题、用户提问、助手回复和完整消息内容
- 来源：全部、Codex、Claude Code
- 项目或路径：匹配项目名和工作目录
- 日期范围：按最后更新时间筛选起止日期
- 排序：按创建时间或更新时间正序/倒序

列表会展示最近一次用户提问和助手回复，点击会话可按时间线查看完整消息；Markdown、代码块、列表和表格会在详情中保留可读排版。

详情页支持复制完整会话、复制单条消息或代码块，并可将当前会话导出为 Markdown 或 JSON。顶部的备份功能仍用于下载原始 JSONL 文件归档。

## 备份

点击顶部的“备份全部”可下载包含原始 JSONL 会话文件和 `manifest.json` 清单的 ZIP 压缩包。使用搜索、来源、项目或日期筛选后，按钮会按当前筛选结果备份。

页面会先创建异步备份任务并显示扫描、归档进度，完成后自动下载。脚本仍可直接调用 `GET /api/backup`，参数与 `/api/sessions` 的 `q`、`source`、`project`、`from`、`to` 相同。
