"""默认 StreamFn 注册表。对照源: pi/packages/agent/src/stream-fn.ts"""

from __future__ import annotations

from .types import StreamFn

_default_stream_fn: StreamFn | None = None


def set_default_stream_fn(stream_fn: StreamFn | None) -> None:
	global _default_stream_fn
	_default_stream_fn = stream_fn


def get_default_stream_fn() -> StreamFn:
	if _default_stream_fn is None:
		raise RuntimeError("No default stream function configured. Pass streamFn explicitly or call set_default_stream_fn().")
	return _default_stream_fn