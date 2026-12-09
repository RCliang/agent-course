"""AbortSignal 的 asyncio 模拟。TS 的 AbortSignal/AbortController 是平台 API；
Python 没有对应物，这里用 asyncio.Event 实现 core loop 需要的最小表面。
"""

from __future__ import annotations

import asyncio


class AbortSignal:
	def __init__(self):
		self._event = asyncio.Event()

	@property
	def aborted(self) -> bool:
		return self._event.is_set()

	def abort(self) -> None:
		self._event.set()

	async def wait(self) -> None:
		await self._event.wait()