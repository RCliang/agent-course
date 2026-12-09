"""OpenAI Chat Completions 兼容 provider。对照源: pi/packages/ai/src/api/openai-completions.ts

这是"复用 Python SDK"策略的落点：pi-ai 用 2 万行实现多厂商统一流式抽象，
这里只写一个薄适配器，把官方 openai SDK 的流式输出翻译成 pi 的 AssistantMessageEvent 协议。
覆盖 zai/zai-coding-cn (GLM)、deepseek、moonshot 等一切 OpenAI 兼容端点。

协议要点（与 TS 版一致）:
- start 先于一切增量；done/error 终结流
- partial 是共享的"当前响应"对象，随 delta 原地生长
- 失败不抛异常，编码为 error 事件 + stopReason error/aborted 的最终消息
差异: reasoning 级别到厂商参数的映射未实现；中断按 chunk 粒度检查 signal。
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
from openai import AsyncOpenAI

from ..event_stream import AssistantMessageEventStream, now_ms
from ..transcript import collapse_system_messages, get_current_tools, get_system_message_text
from ..types import (
	AssistantMessage,
	AssistantMessageEvent,
	ImageContent,
	Model,
	SimpleStreamOptions,
	TextContent,
	ThinkingContent,
	ToolCall,
	TranscriptContext,
	Usage,
)


def stream_openai_completions(
	model: Model, context: TranscriptContext, options: SimpleStreamOptions | None = None
) -> AssistantMessageEventStream:
	stream = AssistantMessageEventStream()
	asyncio.get_running_loop().create_task(_run(model, context, options or SimpleStreamOptions(), stream))
	return stream


def _to_openai_messages(context: TranscriptContext) -> tuple[str | None, list[dict]]:
	collapsed = collapse_system_messages(context)
	system_prompt: str | None = None
	messages: list[dict] = []
	for message in collapsed.messages:
		if message.role == "system":
			system_prompt = get_system_message_text(message)
		elif message.role == "user":
			messages.append({"role": "user", "content": _user_content(message.content)})
		elif message.role == "assistant":
			text = "\n".join(block.text for block in message.content if block.type == "text")
			tool_calls = [
				{
					"id": block.id,
					"type": "function",
					"function": {"name": block.name, "arguments": json.dumps(block.arguments, ensure_ascii=False)},
				}
				for block in message.content
				if block.type == "toolCall"
			]
			entry: dict[str, Any] = {"role": "assistant", "content": text or None}
			if tool_calls:
				entry["tool_calls"] = tool_calls
			messages.append(entry)
		elif message.role == "toolResult":
			text = "\n".join(block.text for block in message.content if block.type == "text")
			messages.append({"role": "tool", "tool_call_id": message.toolCallId, "content": text})
	return system_prompt, messages


def _user_content(content: str | list) -> str | list[dict]:
	if isinstance(content, str):
		return content
	parts: list[dict] = []
	for block in content:
		if block.type == "text":
			parts.append({"type": "text", "text": block.text})
		elif block.type == "image":
			parts.append({"type": "image_url", "image_url": {"url": f"data:{block.mimeType};base64,{block.data}"}})
	return parts


_FINISH_REASON_MAP = {"stop": "stop", "length": "length", "tool_calls": "toolUse"}


async def _run(
	model: Model, context: TranscriptContext, options: SimpleStreamOptions, stream: AssistantMessageEventStream
) -> None:
	partial = AssistantMessage(
		content=[],
		api=model.api,
		provider=model.provider,
		model=model.id,
		usage=Usage(),
		stopReason="pending",
		timestamp=now_ms(),
	)
	started = False
	text_index: int | None = None
	thinking_index: int | None = None
	tool_args_raw: dict[int, str] = {}
	tool_block_index: dict[int, int] = {}
	finish_reason: str | None = None

	def emit(event: AssistantMessageEvent) -> None:
		stream.push(event)

	def close_text() -> None:
		nonlocal text_index
		if text_index is not None:
			emit(AssistantMessageEvent(type="text_end", contentIndex=text_index, content=partial.content[text_index].text, partial=partial))
			text_index = None

	def close_thinking() -> None:
		nonlocal thinking_index
		if thinking_index is not None:
			emit(AssistantMessageEvent(type="thinking_end", contentIndex=thinking_index, content=partial.content[thinking_index].thinking, partial=partial))
			thinking_index = None

	try:
		if options.signal is not None and options.signal.aborted:
			raise asyncio.CancelledError()
		system_prompt, messages = _to_openai_messages(context)
		if system_prompt:
			messages.insert(0, {"role": "system", "content": system_prompt})
		tools = get_current_tools(context.messages)
		request: dict[str, Any] = {
			"model": model.id,
			"messages": messages,
			"stream": True,
			"stream_options": {"include_usage": True},
		}
		if tools:
			request["tools"] = [
				{"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
				for t in tools
			]
		if options.maxTokens is not None:
			request["max_tokens"] = options.maxTokens
		if options.temperature is not None:
			request["temperature"] = options.temperature

		# trust_env=False: 避免 httpx 把 NO_PROXY 误当代理、或继承系统代理导致请求失败。
		# 需要代理时通过 http_client 显式注入。
		client = AsyncOpenAI(
			base_url=model.baseUrl or None,
			api_key=options.apiKey or "missing-key",
			http_client=httpx.AsyncClient(trust_env=False),
		)
		try:
			response = await client.chat.completions.create(**request)
			async for chunk in response:
				if options.signal is not None and options.signal.aborted:
					raise asyncio.CancelledError()
				if getattr(chunk, "id", None):
					partial.responseId = chunk.id
				if getattr(chunk, "model", None):
					partial.responseModel = chunk.model
				if getattr(chunk, "usage", None):
					_fill_usage(partial.usage, chunk.usage)
				if not chunk.choices:
					continue
				choice = chunk.choices[0]
				delta = choice.delta
				if not started:
					started = True
					emit(AssistantMessageEvent(type="start", partial=partial))

				reasoning_delta = getattr(delta, "reasoning_content", None)
				if reasoning_delta:
					close_text()
					if thinking_index is None:
						thinking_index = len(partial.content)
						partial.content.append(ThinkingContent(thinking=""))
						emit(AssistantMessageEvent(type="thinking_start", contentIndex=thinking_index, partial=partial))
					partial.content[thinking_index].thinking += reasoning_delta
					emit(AssistantMessageEvent(type="thinking_delta", contentIndex=thinking_index, delta=reasoning_delta, partial=partial))

				if delta.content:
					close_thinking()
					if text_index is None:
						text_index = len(partial.content)
						partial.content.append(TextContent(text=""))
						emit(AssistantMessageEvent(type="text_start", contentIndex=text_index, partial=partial))
					partial.content[text_index].text += delta.content
					emit(AssistantMessageEvent(type="text_delta", contentIndex=text_index, delta=delta.content, partial=partial))

				for tc in delta.tool_calls or []:
					close_text()
					close_thinking()
					if tc.index not in tool_block_index:
						block_index = len(partial.content)
						tool_block_index[tc.index] = block_index
						tool_args_raw[tc.index] = ""
						partial.content.append(ToolCall(id=tc.id or "", name=(tc.function.name if tc.function else "") or "", arguments={}))
						emit(AssistantMessageEvent(type="toolcall_start", contentIndex=block_index, partial=partial))
					block = partial.content[tool_block_index[tc.index]]
					if tc.id:
						block.id = tc.id
					if tc.function and tc.function.name:
						block.name = tc.function.name
					if tc.function and tc.function.arguments:
						tool_args_raw[tc.index] += tc.function.arguments
						emit(AssistantMessageEvent(type="toolcall_delta", contentIndex=tool_block_index[tc.index], delta=tc.function.arguments, partial=partial))

				if choice.finish_reason:
					finish_reason = choice.finish_reason
		finally:
			await client.close()

		close_text()
		close_thinking()
		for index, block_index in tool_block_index.items():
			block = partial.content[block_index]
			raw = tool_args_raw[index]
			try:
				parsed = json.loads(raw) if raw else {}
				if not isinstance(parsed, dict):
					raise ValueError("arguments is not a JSON object")
				block.arguments = parsed
			except (ValueError, TypeError) as exc:
				block.arguments = {}
				block.argumentsError = f"Could not parse tool arguments as a JSON object: {exc}. Raw text: {raw}"
			emit(AssistantMessageEvent(type="toolcall_end", contentIndex=block_index, toolCall=block, partial=partial))

		partial.stopReason = _FINISH_REASON_MAP.get(finish_reason or "stop", "stop")
		emit(AssistantMessageEvent(type="done", reason=partial.stopReason, message=partial))
	except asyncio.CancelledError:
		partial.stopReason = "aborted"
		partial.errorMessage = "Operation aborted"
		emit(AssistantMessageEvent(type="error", reason="aborted", error=partial))
	except Exception as exc:
		partial.stopReason = "error"
		partial.errorMessage = str(exc)
		emit(AssistantMessageEvent(type="error", reason="error", error=partial))


def _fill_usage(usage: Usage, raw: Any) -> None:
	usage.input = getattr(raw, "prompt_tokens", 0) or 0
	usage.output = getattr(raw, "completion_tokens", 0) or 0
	usage.totalTokens = getattr(raw, "total_tokens", 0) or 0
	prompt_details = getattr(raw, "prompt_tokens_details", None)
	if prompt_details is not None:
		usage.cacheRead = getattr(prompt_details, "cached_tokens", 0) or 0
	completion_details = getattr(raw, "completion_tokens_details", None)
	if completion_details is not None:
		reasoning = getattr(completion_details, "reasoning_tokens", None)
		if reasoning is not None:
			usage.reasoning = reasoning