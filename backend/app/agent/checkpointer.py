"""Stores paused conversations in PostgreSQL, so an approval can wait hours or a restart."""
import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any

from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.config import get_settings


class ThreadedPostgresSaver(PostgresSaver):
    """The sync saver, run in threads so the async graph can use it.

    LangGraph's own async saver uses async psycopg, which fails on the event loop Windows
    uses by default.
    """

    async def aget_tuple(self, config: Any) -> Any:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config: Any, **kwargs: Any) -> AsyncIterator[Any]:
        for item in await asyncio.to_thread(lambda: list(self.list(config, **kwargs))):
            yield item

    async def aput(self, *args: Any) -> Any:
        return await asyncio.to_thread(self.put, *args)

    async def aput_writes(self, *args: Any) -> None:
        await asyncio.to_thread(self.put_writes, *args)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)

    async def aget_delta_channel_history(self, **kwargs: Any) -> Any:
        return await asyncio.to_thread(lambda: self.get_delta_channel_history(**kwargs))


@contextmanager
def open_checkpointer() -> Iterator[ThreadedPostgresSaver]:
    """Open once when the app starts. Creates its own tables on first use."""
    url = get_settings().database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    options = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
    # Checked before use, because a database that went to sleep has closed its connections
    check = ConnectionPool.check_connection
    with ConnectionPool(url, min_size=1, max_size=5, kwargs=options, check=check) as pool:
        saver = ThreadedPostgresSaver(pool)
        saver.setup()
        yield saver
