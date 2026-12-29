import asyncio


class Hub:
    def __init__(self) -> None:
        self.subs: dict[str, set[asyncio.Queue]] = {}

    def subscribe(self, task_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.subs.setdefault(task_id, set()).add(q)
        return q

    def unsubscribe(self, task_id: str, q: asyncio.Queue) -> None:
        s = self.subs.get(task_id)
        if s is not None:
            s.discard(q)
            if not s:
                self.subs.pop(task_id, None)

    def publish(self, task_id: str, event: dict) -> None:
        for q in list(self.subs.get(task_id, ())):
            q.put_nowait(event)


hub = Hub()
