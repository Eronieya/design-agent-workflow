import asyncio
import json
import os
import socket
import subprocess
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import agent
from .config import BASE_BRANCH, DEFAULT_REPO, UPLOADS_DIR
from .db import db, now
from .hub import hub
from .prompts import render_task_prompt
from .worktrees import ensure_worktree, git_env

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
            "SELECT id, role, content, created_at FROM messages WHERE task_id=? AND hidden=0 ORDER BY id", (task_id,)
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
    repo = Path(DEFAULT_REPO).expanduser() if DEFAULT_REPO else None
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
    if BASE_BRANCH not in branches:
        branches.insert(0, BASE_BRANCH)
    return {"default": BASE_BRANCH, "branches": branches}


@router.get("/admin/overview")
async def admin_overview(request: Request):
    _require_admin(request)
    with db() as conn:
        tasks = [dict(r) for r in conn.execute(
            """SELECT id, component, branch, worktree, branch_origin, status, session_id, client_id,
                      created_at, run_started_at, run_finished_at FROM tasks"""
        )]
        ev_rows = conn.execute("SELECT task_id, COUNT(*) c, MAX(created_at) last FROM events GROUP BY task_id").fetchall()
        msg_rows = conn.execute("SELECT task_id, MAX(created_at) last FROM messages GROUP BY task_id").fetchall()
    ev_map = {r["task_id"]: (r["c"], r["last"]) for r in ev_rows}
    msg_map = {r["task_id"]: r["last"] for r in msg_rows}
    now_iso = now()

    def _dur(t: dict, run) -> float | None:
        try:
            if not t.get("run_started_at"):
                return None
            a = datetime.fromisoformat(t["run_started_at"])
            b = datetime.now(timezone.utc) if run else datetime.fromisoformat(t["run_finished_at"])
            return max(0.0, (b - a).total_seconds())
        except (ValueError, TypeError):
            return None

    out = []
    for t in tasks:
        run = agent.runs.get(t["id"])
        ec, elast = ev_map.get(t["id"], (0, None))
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
            "duration_sec": _dur(t, run),
            "event_count": ec,
            "last_event_at": elast,
            "last_message_at": msg_map.get(t["id"]),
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
    repo_url = body.repo_url.strip() or DEFAULT_REPO
    if not (component and branch):
        raise HTTPException(400, "component, branch are required")
    if not repo_url:
        raise HTTPException(400, "repo_url is empty and DEFAULT_REPO is not set")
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
    task_id = uuid.uuid4().hex[:12]
    with db() as conn:
        conn.execute(
            """INSERT INTO tasks (id, component, repo_url, branch, worktree, branch_origin,
               figma_link, layers_name, client_id, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (task_id, component, repo_url, branch, worktree, origin, figma, layers, cid, "idle", now()),
        )
    if figma and layers:
        prompt = render_task_prompt(component, figma, layers)
        with db() as conn:
            conn.execute(
                "INSERT INTO messages (task_id, role, content, hidden, created_at) VALUES (?,?,?,?,?)",
                (task_id, "user", prompt, 1, now()),
            )
        agent.start_run(_task_row(task_id), prompt, [])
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
    for att in body.attachments:
        p = Path(att).resolve()
        if not p.is_file() or UPLOADS_DIR.resolve() not in p.parents:
            raise HTTPException(400, f"invalid attachment: {att}")
    with db() as conn:
        conn.execute(
            "INSERT INTO messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
            (task_id, "user", content, now()),
        )
    agent.reset_auto_continue(task_id)
    agent.start_run(task, content, body.attachments)
    return {"ok": True}


@router.post("/tasks/{task_id}/attachments")
async def upload_attachment(task_id: str, request: Request, file: UploadFile = File(...)):
    _task_row(task_id, _client(request))
    folder = UPLOADS_DIR / task_id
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
