"""Stream bounded tool activity without exposing source, queries or provider internals."""
import asyncio
import json
import logging

import anyio
from fastapi import HTTPException
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool


def encode_event(name, data):
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=True)}\n\n"


class InvestigationStream(StreamingResponse):
    def __init__(self, run):
        self.run_investigation = run
        super().__init__(self.events(), media_type='text/event-stream', headers={
            'Cache-Control': 'no-store, no-transform',
            'X-Accel-Buffering': 'no',
            'Vary': 'Accept',
        })

    async def events(self):
        while True:
            try:
                name, data = await asyncio.wait_for(self.queue.get(), timeout=10)
            except TimeoutError:
                yield ': keep-alive\n\n'
                continue
            yield encode_event(name, data)
            if name in ('result', 'error'):
                return

    async def __call__(self, scope, receive, send):
        self.queue = asyncio.Queue()
        loop = asyncio.get_running_loop()

        def emit(name, data):
            loop.call_soon_threadsafe(self.queue.put_nowait, (name, data))

        def work():
            emit('started', {})
            try:
                report = self.run_investigation(emit)
                emit('result', report.model_dump(mode='json'))
            except HTTPException as exc:
                emit('error', {'status': exc.status_code, 'detail': exc.detail})
            except Exception as exc:
                logging.getLogger(__name__).error('Investigation stream failed: %s', type(exc).__name__)
                emit('error', {'status': 500, 'detail': 'Investigation failed; refresh history before retrying.'})

        # Run the existing synchronous agent in a worker thread. The task group
        # waits for that bounded job even if the client disconnects, preserving
        # the public concurrency guard and the existing saved-report semantics.
        async with anyio.create_task_group() as group:
            group.start_soon(run_in_threadpool, work)
            await super().__call__(scope, receive, send)
