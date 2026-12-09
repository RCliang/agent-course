"""pi-ai 类型层的最小移植。

对照源: pi/packages/ai/src/types.ts
只保留 agent core 用到的类型；字段名保持 camelCase 与 TS 源码一一对应，方便对照学习。
省略: 各厂商专属 options、compat、image/classifier、deferred 等。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Union

JsonValue = Any
JsonObject = dict[str, Any]

StopReason = Literal["pending", "stop", "length", "toolUse", "error", "aborted", "deferred"]
ThinkingLevel = Literal["off", "minimal", "low", "medium", "high", "xhigh", "max"]
Api = str
ProviderId = str


# --- 内容块 (types.ts: TextContent / ThinkingContent / ImageContent / ToolCall) ---


@dataclass
class TextContent:
	text: str
	type: Literal["text"] = "text"
	textSignature: str | None = None


@dataclass
class ThinkingContent:
	thinking: str
	type: Literal["thinking"] = "thinking"
	thinkingSignature: str | None = None
	redacted: bool | None = None


@dataclass
class ImageContent:
	data: str  # base64
	mimeType: str
	type: Literal["image"] = "image"


@dataclass
class ToolCall:
	id: str
	name: str
	arguments: JsonObject
	type: Literal["toolCall"] = "toolCall"
	thoughtSignature: str | None = None
	namespace: str | None = None
	argumentsError: str | None = None


# --- Usage (types.ts: Usage) ---


def zero_cost() -> dict[str, float]:
	return {"input": 0.0, "output": 0.0, "cacheRead": 0.0, "cacheWrite": 0.0, "total": 0.0}


@dataclass
class Usage:
	input: int = 0
	output: int = 0
	cacheRead: int = 0
	cacheWrite: int = 0
	totalTokens: int = 0
	reasoning: int | None = None
	cost: dict[str, float] = field(default_factory=zero_cost)


# --- 工具声明 (types.ts: Tool / ToolReference) ---


@dataclass
class Tool:
	name: str
	description: str
	parameters: JsonObject  # JSON Schema
	constrainedSampling: Any = None


@dataclass
class ToolReference:
	name: str


# --- 消息 (types.ts: SystemMessage / UserMessage / AssistantMessage / ToolResultMessage) ---


@dataclass
class SystemMessage:
	content: str | list[TextContent]
	timestamp: int  # Unix ms
	role: Literal["system"] = "system"
	sections: dict[str, str | None] | None = None
	toolsAdded: list[Tool] | None = None
	toolsRemoved: list[ToolReference] | None = None


@dataclass
class UserMessage:
	content: str | list[TextContent | ImageContent]
	timestamp: int
	role: Literal["user"] = "user"


@dataclass
class AssistantMessage:
	content: list[TextContent | ThinkingContent | ToolCall]
	api: Api
	provider: ProviderId
	model: str
	usage: Usage
	stopReason: StopReason
	timestamp: int
	role: Literal["assistant"] = "assistant"
	responseModel: str | None = None
	responseId: str | None = None
	thinkingLevel: str | None = None
	errorMessage: str | None = None
	rawStopReason: str | None = None
	endTurn: bool | None = None
	durationMs: int | None = None


@dataclass
class ToolResultMessage:
	toolCallId: str
	toolName: str
	content: list[TextContent | ImageContent]
	isError: bool
	timestamp: int
	role: Literal["toolResult"] = "toolResult"
	details: JsonValue = None
	usage: Usage | None = None
	durationMs: int | None = None


Message = Union[SystemMessage, UserMessage, AssistantMessage, ToolResultMessage]

# AgentMessage = Message | 自定义消息。自定义消息只需带 .role 属性（duck typing），
# 由 convertToLlm 负责转换或过滤。对应 TS 的 declaration merging 扩展点。
AgentMessage = Any


# --- 模型 (types.ts: Model，最小化) ---


@dataclass
class Model:
	id: str
	name: str
	api: Api
	provider: ProviderId
	baseUrl: str = ""
	reasoning: bool = False
	contextWindow: int = 0
	maxTokens: int = 0
	input: list[str] = field(default_factory=lambda: ["text"])


# --- 请求上下文 (types.ts: Context / TranscriptContext) ---


@dataclass
class Context:
	messages: list[Message]
	systemPrompt: str | None = None
	tools: list[Tool] | None = None


@dataclass
class TranscriptContext:
	"""规范化后的请求上下文：prompt 与工具声明都在 system 消息里。只由 normalizeContext 产生。"""

	messages: list[Message]


# --- 流式事件协议 (types.ts: AssistantMessageEvent) ---
# TS 是可辨识联合；Python 用单个带 type 标签的 dataclass 表达，可选字段按事件类型取用。

AssistantMessageEventType = Literal[
	"start",
	"text_start",
	"text_delta",
	"text_end",
	"thinking_start",
	"thinking_delta",
	"thinking_end",
	"toolcall_start",
	"toolcall_delta",
	"toolcall_end",
	"done",
	"error",
]


@dataclass
class AssistantMessageEvent:
	type: AssistantMessageEventType
	partial: AssistantMessage | None = None
	contentIndex: int | None = None
	delta: str | None = None
	content: str | None = None
	toolCall: ToolCall | None = None
	reason: StopReason | None = None
	message: AssistantMessage | None = None
	error: AssistantMessage | None = None


# --- 流选项 (types.ts: SimpleStreamOptions，最小化) ---


@dataclass
class SimpleStreamOptions:
	apiKey: str | None = None
	signal: Any = None  # AbortSignal
	temperature: float | None = None
	maxTokens: int | None = None
	reasoning: ThinkingLevel | None = None
	sessionId: str | None = None
	toolChoice: Literal["auto", "none"] | None = None