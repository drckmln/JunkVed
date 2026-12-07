import asyncio
import threading


class EventBus:
    def __init__(self):
        self._queues = set()
        self._loop = None
        self._lock = threading.Lock()

    def bind_loop(self, loop):
        with self._lock:
            self._loop = loop

    async def subscribe(self):
        queue = asyncio.Queue()
        with self._lock:
            self._queues.add(queue)
        return queue

    def unsubscribe(self, queue):
        with self._lock:
            self._queues.discard(queue)

    def publish(self, payload):
        with self._lock:
            loop = self._loop
            queues = list(self._queues)
        if loop is None or loop.is_closed():
            return
        for queue in queues:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
            except RuntimeError:
                pass


bus = EventBus()
