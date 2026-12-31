import asyncio
import json
import os
import shutil
import socket
import threading
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import agent, config
from .db import db, now
from .hub import hub
from .prompts import render_task_prompt
from .worktrees import ensure_worktree, git_env, reset_env_cache

router = APIRouter(prefix="/api")
START_TIME = time.time()


def _require_admin(request: Request) -> None:
    host = (request.headers.get("host") or "").split(":")[0].strip("[]")
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise HTTPException(403, "admin page is localhost only")


class TaskIn(BaseModel):
    component: str
    branch: str
    repo_url: str = ""
    base_branch: str = ""
    figma_link: str = ""
    layers_name: str = ""


class MessageIn(BaseModel):
    content: str
    attachments: list[str] = []


def _client(request: Request) -> str:
    return (request.headers.get("x-client-id") or request.query_params.get("client_id") or "").strip()


def _check_capacity(task: dict) -> None:
    busy = agent.worktree_busy(task["worktree"], exclude_task=task["id"])
    if busy:
        raise HTTPException(409, "该 worktree 正在运行其他任务，请稍后再试")
    if len(agent.runs) >= config.MAX_CONCURRENT_RUNS:
        raise HTTPException(
            409, f"当前已有 {len(agent.runs)} 个任务运行中（上限 {config.MAX_CONCURRENT_RUNS}），请稍后再试"
        )


def _task_row(task_id: str, cid: str | None = None) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            raise HTTPException(404, "task not found")
        row = dict(row)
        if cid is not None:
            if row["client_id"] == "":
                if cid:
                    conn.execute("UPDATE tasks SET client_id=? WHERE id=?", (cid, task_id))
                    row["client_id"] = cid
            elif row["client_id"] != cid:
                raise HTTPException(404, "task not found")
    return row


def _task_payload(task_id: str) -> dict:
    task = _task_row(task_id)
    with db() as conn:
        msgs = [dict(r) for r in conn.execute(
            "SELECT id, role, content, stage, created_at FROM messages WHERE task_id=? AND hidden=0 ORDER BY id", (task_id,)
        )]
    return {"task": task, "messages": msgs}


@router.get("/health")
async def health():
    lan_ip = ""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        lan_ip = s.getsockname()[0]
        s.close()
    except OSError:
        pass
    return {"ok": True, "lan_ip": lan_ip}


@router.get("/branches")
async def list_branches():
    branches: list[str] = []
    repo = Path(config.DEFAULT_REPO).expanduser() if config.DEFAULT_REPO else None
    if repo and repo.exists():

        def _list() -> list[str]:
            try:
                subprocess.run(
                    ["git", "-C", str(repo), "fetch", "origin", "--prune", "--quiet"],
                    capture_output=True,
                    text=True,
                    env=git_env(),
                    timeout=15,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
            out = subprocess.run(
                ["git", "-C", str(repo), "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin"],
                capture_output=True,
                text=True,
                env=git_env(),
            ).stdout
            return sorted(
                {b.strip().removeprefix("origin/") for b in out.splitlines() if b.strip().startswith("origin/")}
                - {"HEAD"}
            )

        try:
            branches = await asyncio.to_thread(_list)
        except OSError:
            pass
    if config.BASE_BRANCH not in branches:
        branches.insert(0, config.BASE_BRANCH)
    return {"default": config.BASE_BRANCH, "branches": branches}


_MODELS_CACHE = {"at": 0.0, "models": []}


def _qoder_models() -> list[str]:
    if time.time() - _MODELS_CACHE["at"] < 60:
        return _MODELS_CACHE["models"]
    models: list[str] = []
    try:
        p = subprocess.run(
            [_resolve_qoder() or config.QODER_BIN, "--list-models"],
            capture_output=True,
            text=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            env=git_env(),
        )
        models = [l.strip() for l in p.stdout.splitlines()[1:] if l.strip()]
    except (OSError, subprocess.TimeoutExpired):
        pass
    _MODELS_CACHE.update(at=time.time(), models=models)
    return models


_LOGIN_STATE = {"at": 0.0, "ok": None, "running": False}


def _probe_login_once() -> bool:
    ok = False
    try:
        probe = subprocess.run(
            [_resolve_qoder() or config.QODER_BIN, "-p", "reply ok", "--output-format", "json", "--max-turns", "1"],
            capture_output=True,
            text=True,
            timeout=90,
            stdin=subprocess.DEVNULL,
            env=git_env(),
        )
        ok = probe.returncode == 0 and "Not logged in" not in (probe.stderr or "")
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    _LOGIN_STATE.update(at=time.time(), ok=ok, running=False)
    return ok


def _login_status(force: bool = False):
    if force:
        _LOGIN_STATE.update(at=0.0, ok=None)
    if _LOGIN_STATE["ok"] is not None and time.time() - _LOGIN_STATE["at"] < 300:
        return _LOGIN_STATE["ok"]
    if not _LOGIN_STATE["running"]:
        _LOGIN_STATE["running"] = True
        threading.Thread(target=_probe_login_once, daemon=True).start()
    return None


def _repo_ok(repo: str) -> bool:
    p = Path(repo).expanduser()
    if not p.is_dir():
        return False
    r = subprocess.run(
        ["git", "-C", str(p), "rev-parse", "--is-inside-work-tree"], capture_output=True, text=True, env=git_env()
    )
    return r.returncode == 0


def _resolve_qoder() -> str:
    explicit = Path(config.QODER_BIN).expanduser()
    if os.path.sep in config.QODER_BIN and explicit.exists():
        return str(explicit)
    found = shutil.which(config.QODER_BIN)
    if found:
        return found
    for cand in (
        Path.home() / ".qoder/entry/qoder",
        Path.home() / ".local/bin/qoder",
        Path.home() / ".local/bin/qodercli",
        Path("/opt/homebrew/bin/qoder"),
    ):
        if cand.exists():
            return str(cand)
    return ""


def _qoder_installed() -> bool:
    return bool(_resolve_qoder())


@router.get("/setup/status")
async def setup_status():
    repo = config.DEFAULT_REPO
    ok = bool(repo) and _repo_ok(repo)
    cfg_exists = (config.DATA_DIR / "config.json").exists()
    return {
        "configured": bool(cfg_exists and ok),
        "config_exists": cfg_exists,
        "default_repo": repo,
        "repo_ok": ok,
        "use_worktree": config.USE_WORKTREE,
        "worktrees_dir": str(config.WORKTREES_DIR),
        "base_branch": config.BASE_BRANCH,
        "qoder_model": config.QODER_MODEL,
        "qoder_bin": config.QODER_BIN,
        "qoder_installed": _qoder_installed(),
        "ssh_passphrase_set": bool(config.SSH_KEY_PASSPHRASE),
        "library_package": config.LIBRARY_PACKAGE,
        "icons_package": config.ICONS_PACKAGE,
        "docs_port": config.DOCS_PORT,
    }


@router.get("/setup/check")
async def setup_check(force: bool = False):
    installed = _qoder_installed()
    logged = _login_status(force) if installed else False
    models = await asyncio.to_thread(_qoder_models) if installed else []
    return {
        "installed": installed,
        "logged_in": logged,
        "models": models,
        "ego_installed": bool(shutil.which("ego-browser")),
    }


@router.get("/setup/branches")
async def setup_branches(repo: str = ""):
    target = str(Path(repo).expanduser()) if repo else str(Path(config.DEFAULT_REPO).expanduser())
    if not target or target == "." or not _repo_ok(target):
        raise HTTPException(400, "路径不存在或不是 git 仓库")

    def _list():
        try:
            subprocess.run(
                ["git", "-C", target, "fetch", "origin", "--prune", "--quiet"],
                capture_output=True,
                text=True,
                env=git_env(),
                timeout=15,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        out = subprocess.run(
            ["git", "-C", target, "for-each-ref", "--format=%(refname:short)", "refs/remotes/origin"],
            capture_output=True,
            text=True,
            env=git_env(),
        ).stdout
        return sorted(
            {b.strip().removeprefix("origin/") for b in out.splitlines() if b.strip().startswith("origin/")} - {"HEAD"}
        )

    branches = await asyncio.to_thread(_list)
    default = config.BASE_BRANCH
    if default not in branches:
        branches.insert(0, default)
    return {"default": default, "branches": branches}


class SetupIn(BaseModel):
    default_repo: str
    use_worktree: bool = True
    worktrees_dir: str = ""
    base_branch: str = "feature/ui"
    qoder_model: str = ""
    ssh_passphrase: str = ""
    library_package: str = ""
    icons_package: str = ""
    docs_port: int = 0


@router.post("/setup")
async def setup_save(body: SetupIn):
    repo = str(Path(body.default_repo).expanduser())
    if not _repo_ok(repo):
        raise HTTPException(400, "路径不存在或不是 git 仓库")
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    cfg_path = config.DATA_DIR / "config.json"
    cfg: dict = {}
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cfg = {}
    wt_dir = body.worktrees_dir.strip() or str(Path(repo).parent / "design-worktrees")
    cfg.update(
        {
            "default_repo": repo,
            "use_worktree": bool(body.use_worktree),
            "worktrees_dir": wt_dir if body.use_worktree else cfg.get("worktrees_dir", wt_dir),
            "base_branch": body.base_branch.strip() or "feature/ui",
            "qoder_model": body.qoder_model.strip(),
        }
    )
    if body.library_package.strip():
        cfg["library_package"] = body.library_package.strip()
    if body.icons_package.strip():
        cfg["icons_package"] = body.icons_package.strip()
    if body.docs_port:
        cfg["docs_port"] = int(body.docs_port)
    resolved = _resolve_qoder()
    if resolved:
        cfg["qoder_bin"] = resolved
    cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if body.ssh_passphrase:
        pp = config.DATA_DIR / "ssh_passphrase"
        pp.write_text(body.ssh_passphrase.strip() + "\n", encoding="utf-8")
        pp.chmod(0o600)
    config.reload()
    reset_env_cache()
    return {"ok": True}


@router.get("/admin/overview")
async def admin_overview(request: Request):
    _require_admin(request)
    with db() as conn:
        tasks = [dict(r) for r in conn.execute(
            """SELECT id, component, branch, worktree, branch_origin, status, session_id, client_id,
                      created_at, run_started_at, run_finished_at, pipeline, stage, stage_retries FROM tasks"""
        )]
        ev_rows = conn.execute("SELECT task_id, COUNT(*) c, MAX(created_at) last FROM events GROUP BY task_id").fetchall()
        msg_rows = conn.execute("SELECT task_id, MAX(created_at) last FROM messages GROUP BY task_id").fetchall()
        stage_rows = conn.execute(
            "SELECT task_id, stage, attempt, status, started_at, finished_at FROM task_stages ORDER BY id"
        ).fetchall()
        run_rows = conn.execute(
            "SELECT task_id, run_no, MIN(created_at) s, MAX(created_at) e FROM events GROUP BY task_id, run_no"
        ).fetchall()
    ev_map = {r["task_id"]: (r["c"], r["last"]) for r in ev_rows}
    msg_map = {r["task_id"]: r["last"] for r in msg_rows}
    stage_map: dict[str, list[dict]] = {}
    for r in stage_rows:
        stage_map.setdefault(r["task_id"], []).append(dict(r))
    run_map: dict[str, list[tuple]] = {}
    for r in run_rows:
        run_map.setdefault(r["task_id"], []).append((r["run_no"], r["s"], r["e"]))

    def _parse(iso):
        try:
            return datetime.fromisoformat(iso) if iso else None
        except (ValueError, TypeError):
            return None

    def _stage_durs(rows: list[dict], active: bool) -> list[dict]:
        nowdt = datetime.now(timezone.utc)
        out = []
        for r in rows:
            a = _parse(r["started_at"])
            if not a:
                continue
            b = nowdt if (active and r["status"] == "running") else (_parse(r["finished_at"]) or a)
            out.append({
                "stage": r["stage"],
                "attempt": r["attempt"],
                "status": r["status"],
                "duration_sec": max(0.0, (b - a).total_seconds()),
            })
        return out

    def _dur(t: dict, run, stage_durs: list[dict], run_segs: list[tuple]) -> float | None:
        if stage_durs:
            return sum(s["duration_sec"] for s in stage_durs)
        nowdt = datetime.now(timezone.utc)
        if run_segs:
            active_no = getattr(run, "run_no", None) if run is not None else None
            segs = []
            seen_active = False
            for run_no, s_iso, e_iso in run_segs:
                a, b = _parse(s_iso), _parse(e_iso)
                if not a or not b:
                    continue
                if active_no is not None and run_no == active_no:
                    b = max(b, nowdt)
                    seen_active = True
                segs.append(max(0.0, (b - a).total_seconds()))
            if run is not None and not seen_active:
                a = _parse(run.started_at)
                if a:
                    segs.append(max(0.0, (nowdt - a).total_seconds()))
            if segs:
                return sum(segs)
        try:
            if not t.get("run_started_at"):
                return None
            a = datetime.fromisoformat(t["run_started_at"])
            if run:
                b = nowdt
            elif t.get("run_finished_at"):
                b = datetime.fromisoformat(t["run_finished_at"])
            else:
                return None
            return max(0.0, (b - a).total_seconds())
        except (ValueError, TypeError):
            return None

    out = []
    for t in tasks:
        run = agent.runs.get(t["id"])
        ec, elast = ev_map.get(t["id"], (0, None))
        sdurs = _stage_durs(stage_map.get(t["id"], []), run is not None)
        rsegs = run_map.get(t["id"], [])
        out.append({
            "id": t["id"],
            "component": t["component"],
            "branch": t["branch"],
            "worktree": t["worktree"],
            "branch_origin": t["branch_origin"],
            "status": t["status"],
            "session": (t["session_id"] or "")[:8],
            "client": (t["client_id"] or "")[:8],
            "created_at": t["created_at"],
            "duration_sec": _dur(t, run, sdurs, rsegs),
            "stages": sdurs,
            "event_count": ec,
            "last_event_at": elast,
            "last_message_at": msg_map.get(t["id"]),
            "pipeline": bool(t["pipeline"]),
            "stage": t["stage"],
            "stage_retries": t["stage_retries"],
            "watchers": len(hub.subs.get(t["id"], ())),
            "run": {
                "pid": run.proc.pid if run and run.proc else None,
                "started_at": run.started_at,
                "stopping": run.stopping,
            } if run else None,
        })
    out.sort(key=lambda x: x["created_at"], reverse=True)
    out.sort(key=lambda x: x["run"] is None)
    return {
        "now": now(),
        "pid": os.getpid(),
        "uptime_sec": int(time.time() - START_TIME),
        "running": len(agent.runs),
        "clients": len({t["client_id"] for t in tasks if t["client_id"]}),
        "watchers": sum(len(s) for s in hub.subs.values()),
        "tasks": out,
    }


@router.post("/admin/tasks/{task_id}/stop")
async def admin_stop_task(task_id: str, request: Request):
    _require_admin(request)
    with db() as conn:
        row = conn.execute("SELECT id FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        raise HTTPException(404, "task not found")
    if not agent.stop_run(task_id):
        raise HTTPException(404, "no running process")
    return {"ok": True}


@router.get("/tasks")
async def list_tasks(request: Request):
    cid = _client(request)
    if not cid:
        return {"tasks": []}
    with db() as conn:
        conn.execute("UPDATE tasks SET client_id=? WHERE client_id=''", (cid,))
        tasks = [dict(r) for r in conn.execute(
            "SELECT * FROM tasks WHERE client_id=? ORDER BY created_at DESC", (cid,)
        )]
    return {"tasks": tasks}


@router.post("/tasks")
async def create_task(body: TaskIn, request: Request):
    cid = _client(request)
    if not cid:
        raise HTTPException(400, "missing client id")
    component, branch = body.component.strip(), body.branch.strip()
    repo_url = body.repo_url.strip() or config.DEFAULT_REPO
    if not (component and branch):
        raise HTTPException(400, "component, branch are required")
    if not repo_url:
        raise HTTPException(400, "repo_url is empty and config.DEFAULT_REPO is not set")
    with db() as conn:
        row = conn.execute(
            "SELECT id FROM tasks WHERE repo_url=? AND branch=? AND component=? AND client_id=?",
            (repo_url, branch, component, cid),
        ).fetchone()
    if row:
        return _task_payload(row["id"])
    try:
        worktree, origin = await asyncio.to_thread(
            ensure_worktree, repo_url, branch, body.base_branch.strip()
        )
    except Exception as e:
        raise HTTPException(400, str(e))
    figma, layers = body.figma_link.strip(), body.layers_name.strip()
    pipeline = 1 if (figma and layers) else 0
    if pipeline:
        busy = agent.worktree_busy(worktree)
        if busy:
            raise HTTPException(409, "该 worktree 正在运行其他任务，请稍后再试")
        if len(agent.runs) >= config.MAX_CONCURRENT_RUNS:
            raise HTTPException(
                409, f"当前已有 {len(agent.runs)} 个任务运行中（上限 {config.MAX_CONCURRENT_RUNS}），请稍后再试"
            )
    task_id = uuid.uuid4().hex[:12]
    stage = "implement" if pipeline else ""
    with db() as conn:
        conn.execute(
            """INSERT INTO tasks (id, component, repo_url, branch, worktree, branch_origin,
               figma_link, layers_name, client_id, pipeline, stage, status, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (task_id, component, repo_url, branch, worktree, origin, figma, layers, cid, pipeline, stage, "idle", now()),
        )
    if pipeline:
        prompt = render_task_prompt(component, figma, layers)
        with db() as conn:
            conn.execute(
                "INSERT INTO messages (task_id, role, content, hidden, created_at) VALUES (?,?,?,?,?)",
                (task_id, "user", prompt, 1, now()),
            )
        agent.start_run(_task_row(task_id), prompt, [], stage="implement")
    return _task_payload(task_id)


@router.get("/tasks/{task_id}")
async def get_task(task_id: str, request: Request):
    _task_row(task_id, _client(request))
    return _task_payload(task_id)


@router.post("/tasks/{task_id}/messages")
async def send_message(task_id: str, body: MessageIn, request: Request):
    content = body.content.strip()
    if not content:
        raise HTTPException(400, "empty content")
    task = _task_row(task_id, _client(request))
    if agent.is_running(task_id):
        raise HTTPException(409, "task is already running")
    _check_capacity(task)
    for att in body.attachments:
        p = Path(att).resolve()
        if not p.is_file() or config.UPLOADS_DIR.resolve() not in p.parents:
            raise HTTPException(400, f"invalid attachment: {att}")
    with db() as conn:
        conn.execute(
            "INSERT INTO messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
            (task_id, "user", content, now()),
        )
    agent.reset_auto_continue(task_id)
    stage = ""
    if task.get("pipeline"):
        stage = "implement"
        with db() as conn:
            conn.execute("UPDATE tasks SET stage='implement', stage_retries=0 WHERE id=?", (task_id,))
    agent.start_run(task, content, body.attachments, stage=stage)
    return {"ok": True}


@router.post("/tasks/{task_id}/attachments")
async def upload_attachment(task_id: str, request: Request, file: UploadFile = File(...)):
    _task_row(task_id, _client(request))
    folder = config.UPLOADS_DIR / task_id
    folder.mkdir(parents=True, exist_ok=True)
    name = Path(file.filename or "file").name
    dest = folder / f"{uuid.uuid4().hex[:8]}_{name}"
    dest.write_bytes(await file.read())
    return {"name": name, "path": str(dest)}


@router.post("/tasks/{task_id}/stop")
async def stop_task(task_id: str, request: Request):
    _task_row(task_id, _client(request))
    if not agent.stop_run(task_id):
        raise HTTPException(404, "no running process")
    return {"ok": True}


def _event_stream(
    task_id: str, request: Request, replay: bool = True, limit: int | None = 400, run_no: int | None = None
) -> StreamingResponse:
    q = hub.subscribe(task_id)

    async def gen():
        try:
            last_eid = 0
            rows = []
            if replay:
                where = "task_id=?"
                args: list = [task_id]
                if run_no is not None:
                    where += " AND run_no=?"
                    args.append(run_no)
                with db() as conn:
                    if limit:
                        rows = conn.execute(
                            f"""SELECT id, event FROM (
                                   SELECT id, event FROM events WHERE {where} ORDER BY id DESC LIMIT ?
                               ) ORDER BY id""",
                            (*args, limit),
                        ).fetchall()
                    else:
                        rows = conn.execute(
                            f"SELECT id, event FROM events WHERE {where} ORDER BY id", tuple(args)
                        ).fetchall()
            yield f"data: {json.dumps({'type': 'hello', 'task_id': task_id})}\n\n"
            for r in rows:
                ev = json.loads(r["event"])
                ev["eid"] = r["id"]
                last_eid = r["id"]
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                eid = ev.get("eid")
                if eid is not None and eid <= last_eid:
                    continue
                if eid is not None:
                    last_eid = eid
                yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
        finally:
            hub.unsubscribe(task_id, q)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/tasks/{task_id}/events/history")
async def task_events_history(task_id: str, request: Request):
    _task_row(task_id, _client(request))
    with db() as conn:
        r = conn.execute("SELECT MAX(run_no) FROM events WHERE task_id=?", (task_id,)).fetchone()
        run_no = r[0] if r else None
        rows = []
        if run_no is not None:
            rows = conn.execute(
                "SELECT id, event FROM events WHERE task_id=? AND run_no=? ORDER BY id", (task_id, run_no)
            ).fetchall()
    events = []
    for row in rows:
        ev = json.loads(row["event"])
        ev["eid"] = row["id"]
        events.append(ev)
    return {"run_no": run_no, "events": events}


@router.get("/tasks/{task_id}/events")
async def task_events(task_id: str, request: Request):
    task = _task_row(task_id, _client(request))
    run = agent.runs.get(task_id)
    replay = task["status"] == "running" and run is not None
    return _event_stream(task_id, request, replay=replay, limit=400, run_no=run.run_no if run else None)


@router.get("/admin/tasks/{task_id}/events")
async def admin_task_events(task_id: str, request: Request):
    _require_admin(request)
    with db() as conn:
        row = conn.execute("SELECT id FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        raise HTTPException(404, "task not found")
    return _event_stream(task_id, request, limit=None)
