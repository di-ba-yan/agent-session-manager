# Session Manager

本次实现与后续维护约定请先阅读：[实现总结与维护参考](docs/implementation-notes.md)。

用于本地查看和检索多个 Agent 会话的轻量工具。数据直接读取本机的会话文件，不需要登录或数据库。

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
- Pi Agent：`~/.pi/agent/sessions/**/*.jsonl` 或 `~/.pi/sessions/**/*.jsonl`
- OpenCode：`~/.local/share/opencode/storage/`
- DeepSeek Harness：`~/.dsh` 下的 `session*.jsonl` / `session*.jsonl.zstd` 会话目录

可以用 `CODEX_HOME`、`CLAUDE_HOME`、`PI_HOME`、`OPENCODE_HOME` 和 `DEEPSEEK_HARNESS_HOME` 环境变量覆盖目录。后端 API 位于 `http://127.0.0.1:8055`。

`GET /api/providers` 返回当前启用的 Agent 列表；来源筛选使用返回的 `id`，新增适配器后前端会自动展示。

## 给 AI agent 的安装启动提示词

将下面的提示词发给能访问本机终端的 AI agent：

```text
请在这台机器上安装、配置并启动 Session Manager，完成后给我可访问的地址和验证结果。

项目仓库：https://gitea.lhqs.ink/project-list/session-manager.git
如果当前目录已经是该项目，直接使用现有目录；否则将仓库克隆到当前目录下的 session-manager。不要覆盖已有文件或改动。

1. 阅读项目 README.md 和 Makefile，检查 make、Node.js、pnpm、uv，以及 Python 3.11+ 是否可用；缺少依赖时按当前系统的常规方式安装。
2. 在项目根目录运行 make install。默认读取已安装 Agent 的本机会话；如果我提供了其他目录，通过 CODEX_HOME、CLAUDE_HOME、PI_HOME、OPENCODE_HOME、DEEPSEEK_HARNESS_HOME 环境变量配置，不要移动或修改原始会话文件。
3. 运行 make dev 并保持服务运行。前端使用 5055 端口，后端使用 8055 端口；如果端口被其他程序占用，先说明冲突，不要关闭无关进程。
4. 验证 http://127.0.0.1:8055/api/health 和 http://localhost:5055 可以访问。最后报告项目目录、启动方式、访问地址，以及任何未完成的步骤或错误。
```

## 后端结构

后端按职责拆分为独立模块：

- `app/config.py`：本地数据目录配置
- `app/models.py`：会话和消息数据模型
- `app/parser.py`：统一 JSONL / OpenCode 会话解析
- `app/adapters.py`：各 Agent 的发现、解析和原始文件适配器
- `app/store.py`：文件扫描、缓存、筛选和排序
- `app/api.py`：FastAPI 路由和响应转换
- `app/main.py`：uvicorn 应用入口

## 检索能力

页面支持组合使用以下条件：

- 关键词：搜索标题、用户提问、助手回复和完整消息内容
- 来源：全部以及已启用的 Agent
- 项目或路径：匹配项目名和工作目录
- 日期范围：按最后更新时间筛选起止日期
- 排序：按创建时间或更新时间正序/倒序

列表会展示最近一次用户提问和助手回复，点击会话可按时间线查看完整消息；Markdown、代码块、列表和表格会在详情中保留可读排版。

详情页支持复制完整会话、复制单条消息或代码块，并可将当前会话导出为 Markdown 或 JSON。顶部的备份功能仍用于下载原始 JSONL 文件归档。

## 备份

点击顶部的“备份全部”可下载包含各 Agent 原始会话文件和 `manifest.json` 清单的 ZIP 压缩包。使用搜索、来源、项目或日期筛选后，按钮会按当前筛选结果备份。

页面会先创建异步备份任务并显示扫描、归档进度，完成后自动下载。脚本仍可直接调用 `GET /api/backup`，参数与 `/api/sessions` 的 `q`、`source`、`project`、`from`、`to` 相同。
