import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", ROOT / "data")).expanduser()
REPOS_DIR = DATA_DIR / "repos"
UPLOADS_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "design-agent.db"
SKILLS_DIR = ROOT / "skills"

_CFG: dict = {}


def _load_cfg() -> dict:
    try:
        return json.loads((DATA_DIR / "config.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _get(cfg_key: str, env_key: str, default, cast=str):
    if env_key in os.environ:
        return cast(os.environ[env_key])
    val = _CFG.get(cfg_key)
    if val not in (None, ""):
        return cast(val)
    return default


def _as_bool(v):
    return v if isinstance(v, bool) else str(v).strip().lower() not in ("0", "false", "no", "off", "")


def _ssh_passphrase() -> str:
    if "SSH_KEY_PASSPHRASE" in os.environ:
        return os.environ["SSH_KEY_PASSPHRASE"]
    if _CFG.get("ssh_passphrase"):
        return str(_CFG["ssh_passphrase"])
    try:
        return (DATA_DIR / "ssh_passphrase").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def reload() -> None:
    global _CFG
    global DEFAULT_REPO, WORKTREES_DIR, USE_WORKTREE, QODER_BIN, QODER_MODEL, PERMISSION_MODE
    global MAX_TURNS, AUTO_CONTINUE_MAX, MAX_CONCURRENT_RUNS, STAGE_MAX_RETRIES, BASE_BRANCH, LIBRARY_PACKAGE, ICONS_PACKAGE, DOCS_PORT
    global SSH_KEY_PASSPHRASE, QODER_APPEND_SYSTEM_PROMPT

    _CFG = _load_cfg()
    DEFAULT_REPO = _get("default_repo", "DEFAULT_REPO", "")
    WORKTREES_DIR = Path(_get("worktrees_dir", "WORKTREES_DIR", str(ROOT / "design-worktrees"))).expanduser()
    USE_WORKTREE = _get("use_worktree", "USE_WORKTREE", True, _as_bool)
    QODER_BIN = _get("qoder_bin", "QODER_BIN", "qoder")
    QODER_MODEL = _get("qoder_model", "QODER_MODEL", "")
    PERMISSION_MODE = _get("permission_mode", "QODER_PERMISSION_MODE", "bypass_permissions")
    MAX_TURNS = _get("max_turns", "QODER_MAX_TURNS", 300, int)
    AUTO_CONTINUE_MAX = _get("auto_continue_max", "AUTO_CONTINUE_MAX", 2, int)
    MAX_CONCURRENT_RUNS = _get("max_concurrent_runs", "MAX_CONCURRENT_RUNS", 2, int)
    STAGE_MAX_RETRIES = _get("stage_max_retries", "STAGE_MAX_RETRIES", 2, int)
    BASE_BRANCH = _get("base_branch", "BASE_BRANCH", "feature/ui")
    LIBRARY_PACKAGE = _get("library_package", "LIBRARY_PACKAGE", "@your-org/design")
    ICONS_PACKAGE = _get("icons_package", "ICONS_PACKAGE", "@your-org/web-icons")
    DOCS_PORT = _get("docs_port", "DOCS_PORT", 16006, int)
    SSH_KEY_PASSPHRASE = _ssh_passphrase()
    QODER_APPEND_SYSTEM_PROMPT = os.environ.get(
        "QODER_APPEND_SYSTEM_PROMPT",
        "默认启用并加载两个项目内置技能（开工前先 Read 全文，全程遵循其规则）："
        f"{SKILLS_DIR / 'caveman' / 'SKILL.md'}（caveman，full）与 "
        f"{SKILLS_DIR / 'ponytail' / 'SKILL.md'}（ponytail，full）。",
    )


reload()
