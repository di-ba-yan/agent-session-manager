# Session Manager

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

打开 <http://localhost:5173>。

后端默认读取：

- Codex：`~/.codex/sessions/**/*.jsonl`
- Claude Code：`~/.claude/projects/**/*.jsonl`

可以用 `CODEX_HOME` 和 `CLAUDE_HOME` 环境变量覆盖目录。后端 API 位于 `http://127.0.0.1:8000`。
