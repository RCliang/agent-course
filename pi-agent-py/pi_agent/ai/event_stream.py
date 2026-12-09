"""异步事件流。对照源: pi/packages/ai/src/utils/event-stream.ts

TS 版用双栈 FIFO + waiter 队列手工实现背压；Python 直接用 asyncio.Queue，
语义一致：push 投递事件，完成事件触发 result()，end() 关闭迭代。
"""

from __future__ import annotations

import asyncio
import time
from typing import AsyncIterator, Callable, Generic, TypeVar

from .types import AssistantMessage, AssistantMessageEvent

T = TypeVar("T")
R = TypeVar("R")

_SENTINEL = object()


def now_ms() -> int:
	return int(time.time() * 1000)


class EventStream(Generic[T, R]):
	def __init__(self, is_complete: Callable[[T], bool], extract_result: Callable[[T], R]):
		self._queue: asyncio.Queue = asyncio.Queue()
		self._done = False
		self._is_complete = is_complete
		self._extract_result = extract_result
		self._final: asyncio.Future[R] = asyncio.get_running_loop().create_future()

	@property
	def done(self) -> bool:
		return self._done

	def push(self, event: T) -> None:
		if self._done:
			return
		if self._is_complete(event):
			self._done = True
			if not self._final.done():
				self._final.set_result(self._extract_result(event))
		self._queue.put_nowait(event)
		if self._done:
			self._queue.put_nowait(_SENTINEL)

	def end(self, result: R | None = None) -> None:
		if self._done:
			return
		self._done = True
		if result is not None and not self._final.done():
			self._final.set_result(result)
		self._queue.put_nowait(_SENTINEL)

	def __aiter__(self) -> AsyncIterator[T]:
		return self

	async def __anext__(self) -> T:
		item = await self._queue.get()
		if item is _SENTINEL:
			raise StopAsyncIteration
		return item

	def result(self) -> asyncio.Future[R]:
		return self._final


class AssistantMessageEventStream(EventStream[AssistantMessageEvent, AssistantMessage]):
	"""一次 assistant 响应的事件流，并给最终消息计时（durationMs）。"""

	def __init__(self):
		super().__init__(
			lambda e: e.type in ("done", "error"),
			lambda e: e.message if e.type == "done" else e.error,
		)
		self._started_at = now_ms()
		self._started_at_monotonic = time.perf_counter()

	def push(self, event: AssistantMessageEvent) -> None:
		if event.type == "done":
			self._time(event.message)
		elif event.type == "error":
			self._time(event.error)
		super().push(event)

	def end(self, result: AssistantMessage | None = None) -> None:
		if result is not None:
			self._time(result)
		super().end(result)

	def _time(self, message: AssistantMessage | None) -> None:
		if message is None or self.done or message.durationMs is not None or message.timestamp < self._started_at:
			return
		message.durationMs = max(0, round((time.perf_counter() - self._started_at_monotonic) * 1000))