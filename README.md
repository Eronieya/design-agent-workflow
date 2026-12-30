# 设计组件 Agent 工作流

给设计稿（Figma 链接 + 图层名）和组件名，自动在配置的组件库仓库里完成组件开发、文档/Demo/测试/验收，并支持多人（多客户端）同时使用。

- 后端：FastAPI + SQLite + qoder CLI（headless `stream-json`）
- 前端：React + Vite（ChatGPT 风格中文界面，Markdown 渲染、对话/日志双 tab、执行过程折叠、答复卡片）
- 每个任务一个 git worktree，分支不存在时自动从远端 `feature/ui` 创建

## 环境要求

- macOS，Python 3.10+（实测 3.14）、Node 24 + npm、git、pnpm（组件库仓库需要）
- [qoder CLI](https://docs.qoder.com/cli/overview) 并已登录（`qoder login`）
- 可访问组件库 git 仓库（SSH key，如私钥有口令需在初始化时填写）
- ego lite（`ego-browser`，组件验收截图比对必需）：在 Qoder 安装 ego-browser 技能后执行 `sh ~/.agents/skills/ego-browser/scripts/install.sh`，完成应用首次引导

## 首次初始化（新机器）

```bash
# 1. 克隆本项目
git clone git@github.com:Eronieya/design-agent-workflow.git
cd design-agent-workflow

# 2. 安装并登录 qoder CLI（已装可跳过）
curl -fsSL https://qoder.com/install | bash
qoder login

# 3. 运行初始化脚本：装依赖并交互式写入本机配置
chmod +x setup.sh
./setup.sh
```

`setup.sh` 是交互式引导，会逐项检查并帮你配好：

1. 基础依赖：python3 / node（低于 20 会提示）/ npm / git；缺 pnpm 时询问是否 `npm install -g pnpm`；ego-browser（ego lite）缺失会标记为必需并给出安装命令/询问安装
2. git 身份（未配 user.name/email 时引导配置）与 `~/.ssh` 私钥检查
3. qoder CLI：未安装时询问是否执行官方安装脚本；未登录时探测并引导 `qoder login`；`qoder --list-models` 校验模型选择
4. 组件库位置：循环校验路径是否为 git 仓库，输入 git 地址可自动 clone
5. worktree：询问是否启用独立 worktree；启用则配置目录，不启用则任务直接在主仓库切分支（`use_worktree: false`）
6. 基线分支（默认 `feature/ui`）、SSH 私钥口令（写 `data/ssh_passphrase`，600 权限）
7. 安装前后端依赖，写 `data/config.json`（gitignore），并做一次后端配置自检

免脚本方式：不跑 `setup.sh` 直接启动也可以——页面首次打开会检测未初始化，进入「首次使用 · 初始化配置」向导（检测 qoder 安装/登录、校验仓库路径并加载远端分支、选基线分支/模型、worktree 开关、可选 SSH 口令/包名），保存写入 `data/config.json` 并热加载生效，无需重启。

## 启动

```bash
# 后端（终端 1）
cd backend && python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3

# 前端（终端 2）
cd frontend && npm run dev
```

- 本机：http://localhost:5173
- 同局域网其他电脑：http://<本机IP>:5173（不要给 localhost）
- 本机管理页：http://localhost:5173/admin（仅 localhost 可访问）

## 使用

1. 左侧「新建组件」：填组件名、分支名，以及 Figma 链接 + 图层名称（两者都填会按内置 prompt 自动开跑；不填则只建任务，再手动发消息）
2. 任务页
   - 「对话」tab：初始化条件卡片 / 用户消息 / 每次答复独立卡片（带状态徽章：已完成 / 未完成·待继续 / 出错 / 已中断 / 已回复）/ 最后一次答复前的「执行过程」折叠块（最近一次 run 的全部事件）
   - 「日志」tab：等宽字体实时日志（时间 + 标签 + 内容），进行中 SSE 实时追加
   - 输入框：Enter 发送、Shift+Enter 换行、附件上传；运行中显示「停止」
   - 向上翻记录时不会被新输出打断，右下「回到底部」恢复跟随
3. 侧栏「测试连接」：显示后端延迟、本机与局域网访问地址
4. 管理页 `/admin`：所有客户端任务的状态/耗时/事件数/在线页面数/qoder 进程 PID/最近事件时间，可点行看该任务全部历史日志（按「第 N 次运行 · 会话」分段），可强停运行中任务

### 隔离与权限

- 聊天记录按浏览器隔离：每浏览器 localStorage 生成 `client_id`，请求带 `X-Client-Id`；看不到也操作不了别人的任务（404）
- `/api/admin/*` 仅接受 Host 为 localhost/127.0.0.1 的请求；Vite 代理保留原始 Host
- 任务页只回放自己当前 run 最近 400 条事件

## 分支与 worktree 规则

- 新分支：先 `git fetch origin feature/ui`，再基于 `origin/feature/ui` 创建（不回退 main）
- worktree 路径：`<WORKTREES_DIR>/<分支名最后一段>`（如 `feature/zjw-menu` → `design-worktrees/zjw-menu`）；已存在的分支/worktree 直接复用
- 用本地仓库路径时直接在该仓库上建 worktree，不额外 clone
- git fetch 等 SSH 操作通过 `SSH_ASKPASS` 自动填口令（`GIT_TERMINAL_PROMPT=0`），同样注入 qoder 子进程，agent 里跑 `verify:all` 也能 fetch

## Agent 运行机制

- 调用：`qoder -p --output-format stream-json --permission-mode bypass_permissions --max-turns 300 ...`，cwd 为 worktree；带上 `--model`、`--append-system-prompt`（加载项目内置 `skills/caveman`、`skills/ponytail`）；已有 session 自动 `--resume`
- 内置 prompt 模板：`backend/prompts/component-authoring.md`（变量 `{componentName}` `{figmaLink}` `{layersName}` `{packageName}` `{iconsPackage}` `{docsPort}`），边界限定只操作组件库仓库
- 会话：`session_id` 收到即落库，重启后可续跑
- 事件：流式事件落库（保留全部历史 run，带 `run_no` 与时间戳）；`stop` 杀进程组（SIGTERM，5s 后 SIGKILL）；后端退出时终止所有子进程
- 自动续跑：最终答复结尾带 `STATUS: NEEDS_WORK` 时自动续跑（同 session，最多 `AUTO_CONTINUE_MAX` 次）；`STATUS: COMPLETE` 为完成标记
- 权限模式默认 `bypass_permissions`（全自动开发+提交需要，仅可信环境使用）
- 阶段流水线（仅新建时填了 Figma 链接 + 图层的任务自动启用）：`实现 → 验收`
  - 实现阶段：内置 component-authoring prompt + 任务原 session；`STATUS: COMPLETE`（或无标记）→ 进入验收；`NEEDS_WORK` → 自动续跑实现（最多 `AUTO_CONTINUE_MAX` 次）
  - 验收阶段：**独立新 session**，`backend/prompts/verify-stage.md` 只读验收（跑门禁 + ego lite 截图比对），阶段结束后后端校验 `git status` 无改动，违规判失败
  - 验收 `COMPLETE` → 任务完成；`NEEDS_WORK` 或缺标记 → 自动回炉实现阶段（附验收报告）再重验，最多 `STAGE_MAX_RETRIES` 次，超限任务标 `error`
  - 阶段记录在 `task_stages` 表（stage/attempt/status/run_no/session_id/起止/报告摘要），任务页显示阶段徽章，对话答复卡片标注「实现 · 第 N 次答复 / 验收 · 第 N 次答复」，日志按阶段分隔
  - 流水线中手动发消息 = 追加输入，重置回实现阶段（跑完再自动验收）
- 并发控制：同一 worktree/分支同时只允许一个 run（否则 409）；全局并发上限 `MAX_CONCURRENT_RUNS` 默认 2（超限 409）

## 配置

优先级：环境变量 > `data/config.json` > 默认值。

| config.json 键 | 环境变量 | 默认 | 说明 |
| --- | --- | --- | --- |
| `default_repo` | `DEFAULT_REPO` | 空 | 新建任务不传仓库时使用的本地仓库路径 |
| `worktrees_dir` | `WORKTREES_DIR` | `<项目>/design-worktrees` | worktree 根目录 |
| `use_worktree` | `USE_WORKTREE` | `true` | `false` 时直接在主仓库切分支，不建 worktree |
| `base_branch` | `BASE_BRANCH` | `feature/ui` | 新分支的远端基线 |
| `library_package` | `LIBRARY_PACKAGE` | `@your-org/design` | 组件库包名（渲染进任务 prompt） |
| `icons_package` | `ICONS_PACKAGE` | `@your-org/web-icons` | 图标包名（渲染进任务 prompt） |
| `docs_port` | `DOCS_PORT` | `16006` | 组件库文档站端口（渲染进任务 prompt 验收地址） |
| `qoder_bin` | `QODER_BIN` | `qoder` | qoder CLI 路径 |
| `qoder_model` | `QODER_MODEL` | 空（CLI 默认） | 模型名，如 `Kimi-K3.2-Flash` |
| `permission_mode` | `QODER_PERMISSION_MODE` | `bypass_permissions` | 权限模式 |
| `max_turns` | `QODER_MAX_TURNS` | `300` | 单次运行最大轮数（按 tool_use 轮计） |
| `auto_continue_max` | `AUTO_CONTINUE_MAX` | `2` | `NEEDS_WORK` 自动续跑最多次数 |
| `max_concurrent_runs` | `MAX_CONCURRENT_RUNS` | `2` | 全局同时运行上限，超限 409 |
| `stage_max_retries` | `STAGE_MAX_RETRIES` | `2` | 验收失败回炉实现的最多次数 |
| `ssh_passphrase`（或 `data/ssh_passphrase` 文件） | `SSH_KEY_PASSPHRASE` | 空 | git SSH 私钥口令 |
| — | `QODER_APPEND_SYSTEM_PROMPT` | 内置技能说明 | 追加 system prompt（默认加载项目内 caveman/ponytail） |

## 目录结构

```
backend/
  main.py                 入口（lifespan 关闭时清理子进程）
  prompts/component-authoring.md  任务内置 prompt 模板
  app/
    config.py             配置（env > data/config.json > 默认）
    db.py                 SQLite（tasks / messages / events，自动迁移）
    worktrees.py          git 分支/worktree 策略 + SSH askpass
    hub.py                SSE 订阅广播
    agent.py              qoder 子进程、stream-json 解析、事件持久化、自动续跑
    routes.py             /api 路由（任务/消息/附件/事件/历史/健康/admin）
    prompts.py            prompt 模板渲染
frontend/
  src/
    App.jsx               主页面（SSE、状态、tab）
    labels.js             状态/来源中文映射
    api.js                fetch 封装 + client_id
    components/           NewTaskForm / ChatLog / Composer / EventItem / LogPanel / Markdown / ConnectionTest / Admin
skills/
  caveman/  ponytail/     项目内置技能（qoder 启动时注入）
setup.sh                  新机器初始化脚本
design-worktrees/         运行时生成（gitignore）
data/                     运行时数据：DB、config.json、ssh_passphrase（gitignore）
```

## 常见问题

- 其他电脑打不开：确认在同一网段、无 AP 隔离；后端与 Vite 都已监听 `0.0.0.0`；用 IP 而非 localhost；非安全上下文没有 `crypto.randomUUID`（代码已降级）
- 重启后端任务变空闲：进程被杀，重新发一条消息即可用原 session `--resume` 续跑（别让 qoder 孤儿进程残留，后端 shutdown 会清理）
- 杀端口用 `lsof -ti tcp:8000 -sTCP:LISTEN`（不要不带 `-sTCP:LISTEN`，会匹配到 Vite 到后端的 ESTABLISHED 连接）
- `pnpm verify:all` 卡 `git fetch`：检查 `data/ssh_passphrase` 与 `qoder login`
