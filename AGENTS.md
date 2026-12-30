# AGENTS.md

本项目是「设计组件 Agent 工作流」：FastAPI 后端 + React 前端 + qoder CLI（headless stream-json）驱动 `@seakoi/design` 组件开发。任何 AI Agent 在本仓库工作前，先按下面流程判断是否首次使用并引导初始化。

## 首次使用检测（每次会话先做）

```bash
cat data/config.json 2>/dev/null || echo "NO_CONFIG"
```

- `data/config.json` 存在且 `default_repo` 是有效 git 仓库 → 已初始化，直接进入「启动」或用户当前任务
- 否则视为首次使用：**按下面清单逐项检测，缺什么就引导用户配置（能代配的直接代配，需要用户决定的询问）**，不要直接开跑业务任务

### 初始化清单（逐项告诉用户结果）

| # | 项 | 检测/处理 |
| --- | --- | --- |
| 1 | python3 / node / npm / git | `command -v`；node 低于 20 提示升级（组件库门禁需 nvm 24.19.0，检查 `~/.nvm`）|
| 2 | pnpm | 缺失时问用户是否 `npm install -g pnpm` |
| 3 | ego-browser（ego lite）| **必需**（组件验收浏览器截图比对）；缺失则引导安装：Qoder 装 ego-browser 技能后 `sh ~/.agents/skills/ego-browser/scripts/install.sh`，完成应用 onboarding，确认 `ego-browser` 在 PATH |
| 4 | git 身份 | `git config --global user.name/email` 未配则询问后写入 |
| 5 | SSH 私钥 | `ls ~/.ssh/id_*`；缺私钥提示 `ssh-keygen -t ed25519` 并登记 GitLab；有口令则要口令（写 `data/ssh_passphrase`，600 权限）|
| 6 | qoder CLI | `command -v qoder`（或 `~/.qoder/entry/qoder`、`~/.local/bin/qoder`）；没有则问是否执行 `curl -fsSL https://qoder.com/install \| bash`；用 `qoder -p "reply ok" --output-format json --max-turns 1 </dev/null` 探测登录，未登录引导 `qoder login`；`qoder --list-models` 选模型（默认 `Kimi-K3.2-Flash`）|
| 7 | 组件库路径 | 问本地 clone 路径（默认 `~/Desktop/Project/design`）；校验 `git -C <path> rev-parse --is-inside-work-tree`；给 git 地址则 clone |
| 8 | worktree | 问是否每个任务独立 worktree（推荐）；启用选目录（默认仓库同级 `design-worktrees`）；不启用则 `use_worktree: false` 直接在主仓库切分支 |
| 9 | 基线分支 | 从 `git -C <repo> for-each-ref refs/remotes/origin` 列编号让用户选（默认 `feature/ui`）|
| 10 | 组件库参数 | 组件库包名（`library_package`）、图标包名（`icons_package`）、文档站端口（`docs_port`）|
| 11 | 写配置 | 写 `data/config.json`（已在 .gitignore）+ 需要时 `data/ssh_passphrase`；再跑一次后端配置自检（见下）|

初始化也可以通过两种方式完成（任选，等价）：

- 终端：`./setup.sh`（交互式引导，自动装依赖并写配置）
- 页面：起后端/前端后打开页面，会自动进入「首次使用 · 初始化配置」向导（`POST /api/setup` 保存并热加载）

配置写完后自检：

```bash
cd backend && python3 -c "from app import config; print(config.DEFAULT_REPO, config.USE_WORKTREE, config.BASE_BRANCH, config.QODER_MODEL, bool(config.SSH_KEY_PASSPHRASE))"
```

## 启动

```bash
# 后端（终端 1）
cd backend && python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3
# 前端（终端 2）
cd frontend && npm run dev
```

- 本机 http://localhost:5173 ；给其他人/其他电脑用 **http://<本机IP>:5173**（不要给 localhost）
- 管理页 http://localhost:5173/admin（仅 Host 为 localhost/127.0.0.1 可访问）
- 停端口用 `lsof -ti tcp:8000 -sTCP:LISTEN`（不加 `-sTCP:LISTEN` 会匹配到 Vite 的 ESTABLISHED 连接，误杀其他进程）

## 关键约定（改代码前必读）

- 配置统一走 `backend/app/config.py`：优先级 环境变量 > `data/config.json` > 默认值；模块内用 `config.X` 引用（支持 `config.reload()` 热加载），不要 `from .config import X` 绑死值
- `data/`、`design-worktrees/`、`node_modules/`、`dist/` 均 gitignore；密钥/口令只放 `data/` 下
- qoder 调用：`qoder -p --output-format stream-json --permission-mode bypass_permissions --max-turns 300 --model <m> --append-system-prompt <内置技能>`，已有 session 用 `--resume`；`session_id` 收到即落库
- 新分支基线默认 `feature/ui`：建分支前先 `git fetch origin <base>`；worktree 路径 `<WORKTREES_DIR>/<分支最后一段>`（重名退回完整分支名）；已存在分支/worktree 复用
- SSH 口令经 `SSH_ASKPASS` 注入 git 及 qoder 子进程（`GIT_TERMINAL_PROMPT=0`）
- 事件流全部落库（`events` 表带 `run_no`、`ts`）；客户端 SSE 只回放自己当前 run 最近 400 条，admin SSE 回放全部历史
- 任务/聊天按浏览器 `client_id`（localStorage UUID，请求头 `X-Client-Id`，SSE 用 `?client_id=`）隔离；admin 接口按 Host=localhost 限制
- 最终答复带 `STATUS: COMPLETE` / `STATUS: NEEDS_WORK`；`NEEDS_WORK` 时后端自动续跑（`AUTO_CONTINUE_MAX` 默认 2）
- 阶段流水线（tasks.pipeline=1，仅新建填了 Figma+图层的任务）：实现（原 session）→ 验收（独立 session、`backend/prompts/verify-stage.md` 只读、git status 校验）→ 验收失败回炉实现（`stage_max_retries` 默认 2）；阶段记录 `task_stages`，`tasks.stage` = implement/verify/done/failed；手动消息重置回实现
- 并发：同 worktree 互斥 + `MAX_CONCURRENT_RUNS` 默认 2，超限 409
- 内置 prompt 模板在 `backend/prompts/component-authoring.md`（变量 componentName/figmaLink/layersName + packageName/iconsPackage/docsPort 来自配置）；项目技能在 `skills/caveman`、`skills/ponytail`
- Agent 操作范围：只改本仓库与组件库 worktree 相关，不操作用户本机其它目录/配置/进程
- 不自动 git commit / push，除非用户明确要求

## 目录速查

```
backend/app/config.py      配置（env > data/config.json > 默认，reload 热加载）
backend/app/worktrees.py   分支/worktree 策略 + SSH askpass
backend/app/agent.py       qoder 子进程、stream-json 解析、事件落库、自动续跑
backend/app/routes.py      /api 路由（任务/消息/事件/历史/setup/admin）
backend/prompts/           内置任务 prompt
frontend/src/              App、SetupWizard、ChatLog、LogPanel、Composer、Admin...
setup.sh                   新机器终端初始化脚本
```
