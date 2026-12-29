#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$HOME/.qoder/entry:$PATH"

info() { printf "\n==> %s\n" "$1"; }
ok() { printf "  [OK] %s\n" "$1"; }
warn() { printf "  [!] %s\n" "$1"; }
yesno() {
  local prompt=$1 def=${2:-y} ans
  read -r -p "$prompt [${def}]: " ans || true
  ans=${ans:-$def}
  [[ "$ans" =~ ^[Yy] ]]
}

mkdir -p data
CFG_FILE="data/config.json"
cfg_get() {
  [ -f "$CFG_FILE" ] || return 0
  python3 -c "import json;print(json.load(open('$CFG_FILE')).get('$1',''))" 2>/dev/null || true
}

info "设计组件 Agent 工作流 · 初始化引导"

# ---------- 1. 基础依赖 ----------
for bin in python3 node npm git; do
  command -v "$bin" >/dev/null 2>&1 || { echo "缺少依赖: $bin，请先安装"; exit 1; }
done
ok "python $(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
NODE_MAJOR=$(node -p "process.versions.node.split('.')[0]")
if [ "$NODE_MAJOR" -lt 20 ]; then
  warn "Node 版本偏低（$(node -v)），建议 24.x（组件库要求 nvm use 24.19.0）"
else
  ok "node $(node -v)"
fi
if [ -d "$HOME/.nvm" ]; then
  ok "nvm 已安装（组件库门禁会用到 nvm use 24.19.0）"
else
  warn "未发现 nvm（~/.nvm）：组件库门禁要求 nvm use 24.19.0，建议安装 nvm 并装 Node 24.19.0"
fi
if command -v pnpm >/dev/null 2>&1; then
  ok "pnpm $(pnpm -v)"
else
  warn "未检测到 pnpm（组件库构建/门禁需要）"
  if yesno "现在用 npm 全局安装 pnpm?" y; then
    npm install -g pnpm && ok "pnpm 已安装"
  fi
fi
if command -v ego-browser >/dev/null 2>&1; then
  ok "ego-browser 已安装（ego lite）"
else
  warn "未检测到 ego-browser / ego lite —— 组件验收（浏览器截图比对）必需环境"
  echo "      安装：在 Qoder 安装 ego-browser 技能后执行 sh ~/.agents/skills/ego-browser/scripts/install.sh"
  echo "      然后完成 ego lite 应用首次引导（onboarding），确认 ego-browser 在 PATH"
  EGO_SCRIPT="$HOME/.agents/skills/ego-browser/scripts/install.sh"
  if [ -f "$EGO_SCRIPT" ] && yesno "现在运行 ego lite 安装脚本?" y; then
    sh "$EGO_SCRIPT" || true
  fi
fi

# ---------- 2. git 身份与 SSH key ----------
if git config --global user.name >/dev/null 2>&1 && git config --global user.email >/dev/null 2>&1; then
  ok "git 身份: $(git config --global user.name) <$(git config --global user.email)>"
else
  warn "未配置 git user.name / user.email"
  read -r -p "git user.name: " GNAME
  read -r -p "git user.email: " GEMAIL
  [ -n "$GNAME" ] && git config --global user.name "$GNAME"
  [ -n "$GEMAIL" ] && git config --global user.email "$GEMAIL"
  ok "git 身份已配置"
fi
if ls "$HOME"/.ssh/id_* >/dev/null 2>&1; then
  ok "发现 SSH 私钥: $(ls "$HOME"/.ssh/id_* | grep -v '\.pub$' | tr '\n' ' ')"
else
  warn "~/.ssh 下没有私钥；访问组件库 git 仓库前请先生成（ssh-keygen -t ed25519）并登记到 GitLab"
fi

# ---------- 3. qoder CLI ----------
QODER_PATH="$(command -v qoder || true)"
if [ -z "$QODER_PATH" ]; then
  warn "未检测到 qoder CLI"
  if yesno "现在安装 qoder CLI（curl -fsSL https://qoder.com/install | bash）?" y; then
    curl -fsSL https://qoder.com/install | bash
    export PATH="$HOME/.local/bin:$HOME/.qoder/entry:$PATH"
    hash -r 2>/dev/null || true
    QODER_PATH="$(command -v qoder || true)"
  fi
fi
if [ -z "$QODER_PATH" ]; then
  echo "请安装 qoder CLI（curl -fsSL https://qoder.com/install | bash）后重跑 setup.sh"
  exit 1
fi
ok "qoder: $QODER_PATH ($("$QODER_PATH" --version 2>/dev/null | head -1))"

probe_login() {
  "$QODER_PATH" -p "reply ok" --output-format json --max-turns 1 </dev/null 2>&1 | head -c 400 || true
}
if probe_login | grep -q "Not logged in"; then
  warn "qoder CLI 未登录"
  if yesno "现在执行 qoder login（浏览器完成授权）?" y; then
    "$QODER_PATH" login || true
  fi
  if probe_login | grep -q "Not logged in"; then
    warn "仍未登录：稍后手动执行 qoder login"
  else
    ok "qoder 已登录"
  fi
else
  ok "qoder 已登录"
fi

MODELS="$("$QODER_PATH" --list-models </dev/null 2>/dev/null | tail -n +2 || true)"
DEF_MODEL="$(cfg_get qoder_model)"
DEF_MODEL=${DEF_MODEL:-Kimi-K3.2-Flash}
if [ -n "$MODELS" ] && ! echo "$MODELS" | grep -qx "$DEF_MODEL"; then
  warn "默认模型 $DEF_MODEL 不在列表，改用列表第一个"
  DEF_MODEL="$(echo "$MODELS" | head -1)"
fi
read -r -p "qoder 模型 [默认: $DEF_MODEL]: " MODEL
MODEL=${MODEL:-$DEF_MODEL}
if [ -n "$MODELS" ] && ! echo "$MODELS" | grep -qx "$MODEL"; then
  warn "$MODEL 不在 qoder --list-models 列表，仍将写入配置"
fi

# ---------- 4. 组件库位置 ----------
DEF_REPO="$(cfg_get default_repo)"
DEF_REPO=${DEF_REPO:-$HOME/projects/design}
while true; do
  read -r -p "组件库本地仓库路径 [默认: $DEF_REPO]: " REPO
  REPO=${REPO:-$DEF_REPO}
  REPO="${REPO/#\~/$HOME}"
  if [[ "$REPO" =~ ^(git@|https?://) ]]; then
    TARGET="$(dirname "$DEF_REPO")/$(basename "$REPO" .git)"
    if yesno "输入的是 git 地址，克隆到 $TARGET ?" y; then
      git clone "$REPO" "$TARGET" && REPO="$TARGET"
    fi
  fi
  if [ -d "$REPO" ] && git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    ok "组件库仓库: $REPO"
    break
  fi
  warn "路径不存在或不是 git 仓库: $REPO（可重输，或输入 git 地址自动克隆）"
done

# ---------- 5. worktree ----------
DEF_WT="$(cfg_get worktrees_dir)"
DEF_WT=${DEF_WT:-"$(dirname "$REPO")/design-worktrees"}
USE_WT=true
if yesno "是否为每个任务创建独立 git worktree?（推荐；选 n 则直接在仓库里切换分支）" y; then
  read -r -p "worktree 目录 [默认: $DEF_WT]: " WT_DIR
  WT_DIR=${WT_DIR:-$DEF_WT}
  WT_DIR="${WT_DIR/#\~/$HOME}"
  USE_WT=true
else
  USE_WT=false
  WT_DIR=""
  warn "不使用 worktree：任务会直接在主仓库 checkout 分支，注意未提交改动"
fi

# ---------- 6. 其它配置 ----------
DEF_BASE="$(cfg_get base_branch)"
DEF_BASE=${DEF_BASE:-feature/ui}
BR_RAW="$(git -C "$REPO" for-each-ref --format='%(refname:short)' refs/remotes/origin 2>/dev/null | sed 's|^origin/||' | grep -vE '^(HEAD)?$' | sort || true)"
CANDS=("$DEF_BASE")
if printf '%s\n' "$BR_RAW" | grep -qx 'feature/ui' && [ "$DEF_BASE" != "feature/ui" ]; then
  CANDS+=("feature/ui")
fi
while IFS= read -r b; do
  [ -n "$b" ] || continue
  skip=false
  for c in "${CANDS[@]}"; do
    [ "$c" = "$b" ] && { skip=true; break; }
  done
  [ "$skip" = true ] && continue
  CANDS+=("$b")
done <<< "$BR_RAW"

info "可选基线分支（来源 origin 远端分支）"
MAX_SHOW=20
SHOWN=()
idx=1
for b in "${CANDS[@]}"; do
  [ "$idx" -gt "$MAX_SHOW" ] && { echo "   ... 其余分支可手动输入"; break; }
  printf "   %2d) %s\n" "$idx" "$b"
  SHOWN+=("$b")
  idx=$((idx + 1))
done
read -r -p "选择编号或直接输入分支名 [默认 1=$DEF_BASE]: " SEL
if [ -z "$SEL" ]; then
  BASE="${SHOWN[0]}"
elif [[ "$SEL" =~ ^[0-9]+$ ]] && [ "$SEL" -ge 1 ] && [ "$SEL" -le "${#SHOWN[@]}" ]; then
  BASE="${SHOWN[$((SEL - 1))]}"
else
  BASE="$SEL"
  if ! printf '%s\n' "$BR_RAW" | grep -qx "$BASE"; then
    warn "origin 远端未找到分支 $BASE，将按原样写入配置"
  fi
fi
ok "基线分支: $BASE"

DEF_PKG="$(cfg_get library_package)"
DEF_PKG=${DEF_PKG:-@your-org/design}
read -r -p "组件库包名（写入任务 prompt）[默认: $DEF_PKG]: " LIB_PKG
LIB_PKG=${LIB_PKG:-$DEF_PKG}

DEF_ICONS="$(cfg_get icons_package)"
DEF_ICONS=${DEF_ICONS:-@your-org/web-icons}
read -r -p "组件库图标包名（写入任务 prompt）[默认: $DEF_ICONS]: " ICONS_PKG
ICONS_PKG=${ICONS_PKG:-$DEF_ICONS}

DEF_DOCS_PORT="$(cfg_get docs_port)"
DEF_DOCS_PORT=${DEF_DOCS_PORT:-16006}
read -r -p "组件库文档站端口（写入任务 prompt 验收地址）[默认: $DEF_DOCS_PORT]: " DOCS_PORT
DOCS_PORT=${DOCS_PORT:-$DEF_DOCS_PORT}

read -r -s -p "Git SSH 私钥口令（无则直接回车，已有则回车保留）: " PASS
echo

# ---------- 7. 安装依赖 ----------
info "安装后端依赖 (pip)"
pip3 install --break-system-packages -q -r backend/requirements.txt
info "安装前端依赖 (npm)"
(cd frontend && npm install --silent)

# ---------- 8. 写配置 ----------
python3 - "$REPO" "$WT_DIR" "$USE_WT" "$BASE" "$MODEL" "$PASS" "$LIB_PKG" "$ICONS_PKG" "$DOCS_PORT" <<'PY'
import json, pathlib, sys

repo, wt, use_wt, base, model, pw, lib_pkg, icons_pkg, docs_port = sys.argv[1:10]
cfg_path = pathlib.Path("data/config.json")
cfg = {}
if cfg_path.exists():
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        cfg = {}
cfg.update(
    {
        "default_repo": repo,
        "use_worktree": use_wt == "true",
        "base_branch": base,
        "qoder_model": model,
        "library_package": lib_pkg,
        "icons_package": icons_pkg,
        "docs_port": int(docs_port),
    }
)
if wt:
    cfg["worktrees_dir"] = wt
cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
if pw:
    p = pathlib.Path("data/ssh_passphrase")
    p.write_text(pw + "\n")
    p.chmod(0o600)
PY
ok "已写入 data/config.json（gitignore，不进仓库）"
[ -n "$PASS" ] && ok "已写入 data/ssh_passphrase（600 权限，gitignore）"

info "后端配置自检"
(cd backend && python3 - <<'PY'
from app import config

print("  repo:", config.DEFAULT_REPO)
print("  use_worktree:", config.USE_WORKTREE, "| worktrees_dir:", config.WORKTREES_DIR)
print("  base_branch:", config.BASE_BRANCH, "| model:", config.QODER_MODEL, "| qoder:", config.QODER_BIN)
print("  library_package:", config.LIBRARY_PACKAGE, "| icons_package:", config.ICONS_PACKAGE, "| docs_port:", config.DOCS_PORT)
print("  ssh_passphrase set:", bool(config.SSH_KEY_PASSPHRASE))
PY
)

cat <<'EOF'

初始化完成。启动：

  # 后端
  cd backend && python3 -m uvicorn main:app --host 0.0.0.0 --port 8000 --timeout-graceful-shutdown 3

  # 前端（另开终端）
  cd frontend && npm run dev

本机访问 http://localhost:5173 ；给其他人用 http://<本机IP>:5173 ；本机管理页 http://localhost:5173/admin
EOF
