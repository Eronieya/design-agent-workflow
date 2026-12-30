import os
import re
import subprocess
from pathlib import Path

from . import config

_env_cache: dict | None = None


def reset_env_cache() -> None:
    global _env_cache
    _env_cache = None


def git_env() -> dict:
    global _env_cache
    if _env_cache is None:
        env = os.environ.copy()
        # qoder CLI 1.2.x 见到该标记会按已移除的旧 SDK worker 会话启动并直接报 sdk_worker_removed
        env.pop("QODER_AGENT_SDK_ENTRYPOINT", None)
        env["GIT_TERMINAL_PROMPT"] = "0"
        if config.SSH_KEY_PASSPHRASE:
            helper = config.DATA_DIR / "ssh-askpass.sh"
            try:
                config.DATA_DIR.mkdir(parents=True, exist_ok=True)
                escaped = config.SSH_KEY_PASSPHRASE.replace("'", "'\\''")
                helper.write_text(f"#!/bin/sh\nprintf '%s\\n' '{escaped}'\n")
                helper.chmod(0o700)
                env["SSH_ASKPASS"] = str(helper)
                env["SSH_ASKPASS_REQUIRE"] = "force"
                env.setdefault("DISPLAY", ":0")
            except OSError:
                pass
        _env_cache = env
    return _env_cache


def _git(args: list[str], cwd: Path | None = None) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=git_env())
    if p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {(p.stderr or p.stdout).strip()}")
    return p.stdout.strip()


def _ref_exists(repo: Path, ref: str) -> bool:
    return subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", ref],
        capture_output=True,
        env=git_env(),
    ).returncode == 0


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", name) or "x"


def _repo_name(url: str) -> str:
    return _safe_name(url.rstrip("/").split("/")[-1].removesuffix(".git"))


def _find_worktree(repo: Path, branch: str) -> str | None:
    path = None
    for line in _git(["worktree", "list", "--porcelain"], cwd=repo).splitlines():
        if line.startswith("worktree "):
            path = line[len("worktree "):]
        elif line == f"branch refs/heads/{branch}":
            return path
    return None


def _is_local_repo(path: Path) -> bool:
    return (path / ".git").exists() or ((path / "HEAD").is_file() and (path / "objects").is_dir())


def ensure_worktree(repo_url: str, branch: str, base_branch: str = "") -> tuple[str, str]:
    base_name = base_branch or config.BASE_BRANCH
    local = Path(repo_url).expanduser()
    if local.exists() and _is_local_repo(local):
        repo = local.resolve()
    else:
        config.REPOS_DIR.mkdir(parents=True, exist_ok=True)
        repo = config.REPOS_DIR / _repo_name(repo_url)
        if repo.exists():
            try:
                _git(["fetch", "--all", "--prune"], cwd=repo)
            except RuntimeError:
                pass
        else:
            _git(["clone", repo_url, str(repo)])
    if config.USE_WORKTREE:
        return _add_worktree(repo, branch, base_name)
    return _ensure_direct(repo, branch, base_name)


def _ensure_direct(repo: Path, branch: str, base_name: str) -> tuple[str, str]:
    if _ref_exists(repo, f"refs/heads/{branch}"):
        origin = "existing local branch"
    elif _ref_exists(repo, f"refs/remotes/origin/{branch}"):
        _git(["branch", branch, f"origin/{branch}"], cwd=repo)
        origin = "existing remote branch"
    else:
        _fetch_base(repo, base_name)
        base = f"refs/remotes/origin/{base_name}"
        if not _ref_exists(repo, base):
            raise RuntimeError(f"origin/{base_name} not found")
        _git(["branch", branch, base], cwd=repo)
        origin = f"new branch from {base_name}"
    cur = _git(["branch", "--show-current"], cwd=repo)
    if cur != branch:
        _git(["checkout", branch], cwd=repo)
    return str(repo), f"direct repo · {origin}"


def _fetch_base(repo: Path, base_name: str) -> None:
    try:
        _git(["fetch", "origin", base_name], cwd=repo)
    except RuntimeError:
        if not _ref_exists(repo, f"refs/remotes/origin/{base_name}"):
            raise


def _add_worktree(repo: Path, branch: str, base_name: str) -> tuple[str, str]:
    existing = _find_worktree(repo, branch)
    if existing and Path(existing).exists():
        return existing, "reused worktree"

    path = config.WORKTREES_DIR / _safe_name(branch.rstrip("/").split("/")[-1])
    if path.exists():
        path = config.WORKTREES_DIR / _safe_name(branch)
    path.parent.mkdir(parents=True, exist_ok=True)

    if _ref_exists(repo, f"refs/heads/{branch}"):
        _git(["worktree", "add", str(path), branch], cwd=repo)
        return str(path), "existing local branch"
    if _ref_exists(repo, f"refs/remotes/origin/{branch}"):
        _git(["worktree", "add", "-b", branch, str(path), f"origin/{branch}"], cwd=repo)
        return str(path), "existing remote branch"

    _fetch_base(repo, base_name)
    base = f"refs/remotes/origin/{base_name}"
    if not _ref_exists(repo, base):
        raise RuntimeError(f"origin/{base_name} not found")
    _git(["worktree", "add", "-b", branch, str(path), base], cwd=repo)
    return str(path), f"new branch from {base_name}"
