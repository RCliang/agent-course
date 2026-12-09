"""Transcript 回放辅助。对照源: pi/packages/ai/src/utils/transcript.ts + utils/text.ts

核心思想：system prompt 和工具声明不是请求参数，而是 transcript 里的 system 消息序列；
按顺序回放所有 system 消息即可得到"当前" prompt 与工具集。
省略: resolveTranscriptTools / hasToolRedefinitions 等传输层专用辅助（core loop 用不到）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Sequence

from .types import (
	Context,
	Message,
	SystemMessage,
	TextContent,
	Tool,
	ToolReference,
	TranscriptContext,
)


def content_text(content: str | Sequence[Any], separator: str = "\n") -> str:
	if isinstance(content, str):
		return content
	return separator.join(block.text for block in content if block.type == "text")


def get_system_message_text(message: SystemMessage) -> str:
	parts = [content_text(message.content)]
	for text in (message.sections or {}).values():
		if text is not None:
			parts.append(text)
	return "\n\n".join(part for part in parts if part)


def create_initial_system_message(system_prompt: str | None, tools: list[Tool] | None) -> SystemMessage | None:
	has_prompt = bool(system_prompt)
	has_tools = bool(tools)
	if not has_prompt and not has_tools:
		return None
	return SystemMessage(
		content=system_prompt or "",
		toolsAdded=list(tools) if has_tools else None,
		timestamp=0,
	)


def normalize_context(context: Context) -> TranscriptContext:
	initial = create_initial_system_message(context.systemPrompt, context.tools)
	messages = [initial, *context.messages] if initial else list(context.messages)
	return TranscriptContext(messages=messages)


def _is_system(message: Any) -> bool:
	return getattr(message, "role", None) == "system"


def get_initial_system_message(messages: Sequence[Any]) -> SystemMessage | None:
	first = messages[0] if messages else None
	return first if first is not None and _is_system(first) else None


def get_current_tools(messages: Sequence[Any]) -> list[Tool]:
	tools: dict[str, Tool] = {}
	for message in messages:
		if not _is_system(message):
			continue
		for ref in message.toolsRemoved or []:
			tools.pop(ref.name, None)
		for tool in message.toolsAdded or []:
			tools[tool.name] = tool
	return list(tools.values())


def get_current_system_message(messages: Sequence[Any]) -> SystemMessage | None:
	content: list[str] = []
	sections: dict[str, str] = {}
	timestamp: int | None = None
	for message in messages:
		if not _is_system(message):
			continue
		if timestamp is None:
			timestamp = message.timestamp
		text = content_text(message.content)
		if text:
			content.append(text)
		for name, value in (message.sections or {}).items():
			if value is None:
				sections.pop(name, None)
			else:
				sections[name] = value
	tools = get_current_tools(messages)
	if timestamp is None and not tools:
		return None
	return SystemMessage(
		content="\n\n".join(content),
		sections=dict(sections) if sections else None,
		toolsAdded=tools if tools else None,
		timestamp=timestamp if timestamp is not None else 0,
	)


def get_current_system_prompt(messages: Sequence[Any]) -> str:
	message = get_current_system_message(messages)
	return get_system_message_text(message) if message else ""


def collapse_system_messages(context: TranscriptContext) -> TranscriptContext:
	"""给不支持对话中途 system 消息的 API（如 OpenAI completions）重建 transcript。"""
	head = get_current_system_message(context.messages)
	rest = [m for m in context.messages if not _is_system(m)]
	return TranscriptContext(messages=[head, *rest] if head else rest)


def to_tool_declaration(tool: Tool) -> Tool:
	"""剥离可执行字段，只留模型可见的声明。JSON 往返对应 TS 的 JSON.parse(JSON.stringify(...))。"""
	return Tool(
		name=tool.name,
		description=tool.description,
		parameters=json.loads(json.dumps(tool.parameters)),
		constrainedSampling=tool.constrainedSampling,
	)


def declarations_equal(left: Tool, right: Tool) -> bool:
	# TS 依赖 JSON.stringify 的键序一致；Python 用 sort_keys 达到同样的规范化比较。
	return json.dumps(_declaration_dict(left), sort_keys=True) == json.dumps(_declaration_dict(right), sort_keys=True)


def _declaration_dict(tool: Tool) -> dict:
	decl = to_tool_declaration(tool)
	result = {"name": decl.name, "description": decl.description, "parameters": decl.parameters}
	if decl.constrainedSampling is not None:
		result["constrainedSampling"] = decl.constrainedSampling
	return result


@dataclass
class ToolStateChanges:
	toolsAdded: list[Tool]
	toolsRemoved: list[ToolReference]


def get_tool_state_changes(previous: Sequence[Tool], current: Sequence[Tool]) -> ToolStateChanges:
	"""比较两个完整工具状态。定义变化 = 先移除再新增。"""
	previous_tools = {tool.name: tool for tool in previous}
	current_tools = {tool.name: tool for tool in current}
	added = [
		to_tool_declaration(tool)
		for tool in current
		if tool.name not in previous_tools or not declarations_equal(previous_tools[tool.name], tool)
	]
	removed = [
		ToolReference(name=tool.name)
		for tool in previous
		if tool.name not in current_tools or not declarations_equal(tool, current_tools[tool.name])
	]
	return ToolStateChanges(toolsAdded=added, toolsRemoved=removed)