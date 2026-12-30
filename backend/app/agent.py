import asyncio
import json
import os
import signal

from . import config
from .db import db, now
from .hub import hub
from .worktrees import git_env


class Run:
    def __init__(self) -> None:
        self.proc: asyncio.subprocess.Process | None = None
        self.stopping = False
        self.started_at = now()
        self.run_no = 1
        self.worktree = ""
        self.session_id: str | None = None
        self.assistant_text = ""
        self.deltas = ""
        self.result_text: str | None = None
        self.is_error = False
        self.stderr_tail: list[str] = []


runs: dict[str, Run] = {}
_auto_continues: dict[str, int] = {}


def reset_auto_continue(task_id: str) -> None:
    _auto_continues.pop(task_id, None)


def is_running(task_id: str) -> bool:
    return task_id in runs


def worktree_busy(worktree: str, exclude_task: str | None = None) -> str | None:
    for tid, run in runs.items():
        if tid != exclude_task and worktree and run.worktree == worktree:
            return tid
    return None


def start_run(task: dict, prompt: str, attachments: list[str]) -> None:
    with db() as conn:
        row = conn.execute(
            "SELECT COALESCE(MAX(run_no),0)+1 FROM events WHERE task_id=?", (task["id"],)
        ).fetchone()
        next_run = row[0] if row and row[0] else 1
    run = Run()
    run.run_no = int(next_run)
    run.worktree = task.get("worktree", "")
    runs[task["id"]] = run
    asyncio.create_task(_run_agent(task, prompt, attachments, run))


def shutdown_all() -> None:
    for run in list(runs.values()):
        run.stopping = True
        proc = run.proc
        if proc and proc.returncode is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass


def _publish(task_id: str, run_no: int, event: dict) -> None:
    event = {"ts": now(), "run_no": run_no, **event}
    if event.get("type") in ("raw", "stderr"):
        try:
            with db() as conn:
                cur = conn.execute(
                    "INSERT INTO events (task_id, run_no, event, created_at) VALUES (?,?,?,?)",
                    (task_id, run_no, json.dumps(event, ensure_ascii=False), now()),
                )
                event = {**event, "eid": cur.lastrowid}
        except Exception:
            pass
    hub.publish(task_id, event)


def stop_run(task_id: str) -> bool:
    run = runs.get(task_id)
    if not run:
        return False
    if run.stopping:
        return True
    run.stopping = True
    proc = run.proc
    if not proc or proc.returncode is not None:
        # subprocess not spawned yet or already exiting; _run_agent/_finalize will see stopping flag
        return True
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except ProcessLookupError:
        pass

    async def force_kill():
        await asyncio.sleep(5)
        if proc.returncode is None:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except ProcessLookupError:
                pass

    asyncio.create_task(force_kill())
    return True


def _find_session_id(obj) -> str | None:
    if isinstance(obj, dict):
        for k in ("session_id", "sessionId"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                return v
        for v in obj.values():
            sid = _find_session_id(v)
            if sid:
                return sid
    elif isinstance(obj, list):
        for v in obj:
            sid = _find_session_id(v)
            if sid:
                return sid
    return None


def _message_text(obj: dict) -> str:
    msg = obj.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, list):
        return "".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _delta_text(obj: dict) -> str:
    ev = obj.get("event") if isinstance(obj.get("event"), dict) else obj
    delta = ev.get("delta") if isinstance(ev, dict) else None
    if isinstance(delta, dict) and delta.get("type") == "text_delta":
        return delta.get("text") or ""
    return ""


def _collect(run: Run, obj: dict) -> None:
    sid = _find_session_id(obj)
    if sid:
        run.session_id = sid
    t = obj.get("type")
    if t == "assistant":
        txt = _message_text(obj)
        if txt:
            run.assistant_text = txt
    elif t == "result":
        if obj.get("is_error"):
            run.is_error = True
        res = obj.get("result")
        if isinstance(res, str):
            run.result_text = res
        elif res is not None:
            run.result_text = json.dumps(res, ensure_ascii=False)
    else:
        d = _delta_text(obj)
        if d:
            run.deltas += d


async def _pump_stderr(task_id: str, run: Run) -> None:
    assert run.proc and run.proc.stderr
    while True:
        line = await run.proc.stderr.readline()
        if not line:
            break
        text = line.decode("utf-8", errors="replace").rstrip()
        if not text:
            continue
        run.stderr_tail = (run.stderr_tail + [text])[-20:]
        _publish(task_id, run.run_no, {"type": "stderr", "text": text})


def _set_status(task_id: str, status: str) -> None:
    with db() as conn:
        conn.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))


def _finalize(task: dict, run: Run, exit_code: int | None, error_override: str | None = None) -> tuple[str, str]:
    task_id = task["id"]
    status, final = "error", ""
    try:
        body = run.result_text or run.assistant_text or run.deltas
        if error_override:
            status, final = "error", error_override
        elif run.stopping:
            status = "stopped"
            final = body or "stopped by user"
        elif run.is_error or exit_code != 0:
            status = "error"
            notes = []
            if exit_code not in (0, None):
                notes.append(f"qoder exited with code {exit_code}")
            if run.is_error:
                notes.append("qoder reported an error")
            tail = "\n".join(run.stderr_tail[-10:])
            if tail:
                notes.append(tail)
            note = "\n".join(notes) or "qoder failed"
            final = f"{note}\n\n{body}" if body else note
        else:
            status, final = "idle", body

        try:
            if final:
                with db() as conn:
                    conn.execute(
                        "INSERT INTO messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
                        (task_id, "assistant", final, now()),
                    )
            session_id = run.session_id or task.get("session_id")
            with db() as conn:
                conn.execute(
                    "UPDATE tasks SET status=?, session_id=?, run_finished_at=? WHERE id=?",
                    (status, session_id, now(), task_id),
                )
        except Exception as e:
            session_id = run.session_id or task.get("session_id")
            hub.publish(task_id, {"type": "stderr", "text": f"finalize db error: {e}"})
        hub.publish(
            task_id,
            {"type": "done", "status": status, "exit_code": exit_code, "session_id": session_id, "text": final or ""},
        )
    finally:
        runs.pop(task_id, None)
    return status, final


async def _run_agent(task: dict, prompt: str, attachments: list[str], run: Run) -> None:
    task_id = task["id"]
    try:
        if run.stopping:
            _finalize(task, run, None)
            return

        _set_status(task_id, "running")
        with db() as conn:
            conn.execute("UPDATE tasks SET run_started_at=?, run_finished_at=NULL WHERE id=?", (run.started_at, task_id))
        hub.publish(task_id, {"type": "status", "status": "running"})

        if not os.path.isdir(task["worktree"]):
            _finalize(task, run, None, f"worktree not found: {task['worktree']}")
            return

        cmd = [
            config.QODER_BIN, "-p",
            "--output-format", "stream-json",
            "--permission-mode", config.PERMISSION_MODE,
            "--max-turns", str(config.MAX_TURNS),
        ]
        if config.QODER_MODEL:
            cmd += ["--model", config.QODER_MODEL]
        if config.QODER_APPEND_SYSTEM_PROMPT:
            cmd += ["--append-system-prompt", config.QODER_APPEND_SYSTEM_PROMPT]
        if task.get("session_id"):
            cmd += ["--resume", task["session_id"]]
        for att in attachments:
            cmd += ["--attachment", att]

        try:
            run.proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=task["worktree"],
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
                env=git_env(),
            )
        except FileNotFoundError:
            _finalize(task, run, None, f"qoder CLI not found: {config.QODER_BIN}. Install Qoder CLI or set config.QODER_BIN.")
            return

        if run.stopping:
            try:
                os.killpg(os.getpgid(run.proc.pid), signal.SIGTERM)
            except ProcessLookupError:
                pass

        assert run.proc.stdin and run.proc.stdout
        try:
            run.proc.stdin.write(prompt.encode())
            await run.proc.stdin.drain()
            run.proc.stdin.close()
        except (BrokenPipeError, ConnectionResetError):
            pass

        stderr_task = asyncio.create_task(_pump_stderr(task_id, run))
        try:
            while True:
                line = await run.proc.stdout.readline()
                if not line:
                    break
                text = line.decode("utf-8", errors="replace").strip()
                if not text:
                    continue
                try:
                    obj = json.loads(text)
                except json.JSONDecodeError:
                    _publish(task_id, run.run_no, {"type": "raw", "line": text})
                    continue
                if isinstance(obj, dict):
                    _collect(run, obj)
                if run.session_id and run.session_id != task.get("session_id"):
                    task["session_id"] = run.session_id
                    with db() as conn:
                        conn.execute("UPDATE tasks SET session_id=? WHERE id=?", (run.session_id, task_id))
                _publish(task_id, run.run_no, {"type": "raw", "line": obj})
            exit_code = await run.proc.wait()
            await stderr_task
        except Exception:
            if run.proc.returncode is None:
                try:
                    os.killpg(os.getpgid(run.proc.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass
            raise
        status, final = _finalize(task, run, exit_code)
        _maybe_auto_continue(task, status, final)
    except Exception as e:
        _finalize(task, run, None, f"agent crashed: {type(e).__name__}: {e}")


def _maybe_auto_continue(task: dict, status: str, final: str) -> None:
    task_id = task["id"]
    if status != "idle" or config.AUTO_CONTINUE_MAX <= 0 or "STATUS: NEEDS_WORK" not in (final or ""):
        return
    count = _auto_continues.get(task_id, 0)
    if count >= config.AUTO_CONTINUE_MAX:
        return
    _auto_continues[task_id] = count + 1
    prompt = (
        "验收报告标记了 STATUS: NEEDS_WORK。请按报告继续修复所有未通过 / 未验证项并复验，"
        "直到全部通过后再输出最终报告，并以 STATUS: COMPLETE 结尾；"
        "环境 / 权限等确实无法解决的阻塞，在正文注明后同样以 STATUS: COMPLETE 结尾。"
    )
    with db() as conn:
        conn.execute(
            "INSERT INTO messages (task_id, role, content, created_at) VALUES (?,?,?,?)",
            (task_id, "user", f"[自动续跑 {count + 1}/{config.AUTO_CONTINUE_MAX}] {prompt}", now()),
        )
    resumed = _task_for_resume(task_id)
    start_run(resumed, prompt, [])


def _task_for_resume(task_id: str) -> dict:
    with db() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return dict(row) if row else {}
