"""agent core 类型。对照源: pi/packages/agent/src/types.ts

约定:
- 钩子（hooks）可以是同步或异步函数，loop 内部统一 await。
- TS 的可选字段用 None 表达；"未提供" 与 "显式 None" 不区分（Python 惯例）。
- AgentTool.execute 签名对齐 TS: (toolCallId, params, signal, onUpdate) -> AgentToolResult。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal, Union

from ..ai.types import (
	AgentMessage,
	AssistantMessage,
	ImageContent,
	Message,
	Model,
	SimpleStreamOptions,
	TextContent,
	ThinkingLevel,
	Tool,
	ToolCall,
	ToolResultMessage,
	TranscriptContext,
	Usage,
)
from ..abort import AbortSignal

ToolExecutionMode = Literal["sequential", "parallel"]
QueueMode = Literal["all", "one-at-a-time"]

MaybeAsync = Union[Any, Awaitable[Any]]


@dataclass
class AgentToolResult:
	"""工具返回的结果。content 给模型看；details/structuredContent 给 UI/程序用。"""

	content: list[TextContent | ImageContent]
	details: Any = None
	structuredContent: Any = None
	usage: Usage | None = None
	isError: bool | None = None
	terminate: bool | None = None


AgentToolUpdateCallback = Callable[[AgentToolResult], None]
AgentToolExecute = Callable[
	[str, Any, Union[AbortSignal, None], Union[AgentToolUpdateCallback, None]],
	Awaitable[AgentToolResult],
]


@dataclass
class AgentTool(Tool):
	"""可执行工具 = 模型可见声明 (Tool) + 执行体。对照 types.ts: AgentTool。"""

	label: str = ""
	execute: AgentToolExecute | None = None
	prepareArguments: Callable[[Any], Any] | None = None
	outputSchema: dict | None = None
	replay: Literal["never", "safe"] | None = None
	executionMode: ToolExecutionMode | None = None


@dataclass
class AgentContext:
	messages: list[AgentMessage]
	tools: list[AgentTool] | None = None


# --- 事件 (types.ts: AgentEvent) ---

AgentEventType = Literal[
	"agent_start",
	"agent_end",
	"turn_start",
	"turn_end",
	"message_start",
	"message_update",
	"message_end",
	"tool_execution_start",
	"tool_execution_update",
	"tool_execution_end",
]


@dataclass
class AgentEvent:
	type: AgentEventType
	message: AgentMessage | None = None
	messages: list[AgentMessage] | None = None
	toolResults: list[ToolResultMessage] | None = None
	assistantMessageEvent: Any = None
	toolCallId: str | None = None
	toolName: str | None = None
	args: Any = None
	partialResult: Any = None
	result: Any = None
	isError: bool | None = None
	durationMs: int | None = None


# --- 钩子上下文与返回值 ---


@dataclass
class BeforeToolCallResult:
	block: bool | None = None
	reason: str | None = None
	terminate: bool | None = None


@dataclass
class AfterToolCallResult:
	content: list[TextContent | ImageContent] | None = None
	details: Any = None
	structuredContent: Any = None
	isError: bool | None = None
	usage: Usage | None = None
	terminate: bool | None = None


@dataclass
class BeforeToolCallContext:
	assistantMessage: AssistantMessage
	toolCall: ToolCall
	args: Any
	context: AgentContext


@dataclass
class AfterToolCallContext:
	assistantMessage: AssistantMessage
	toolCall: ToolCall
	args: Any
	result: AgentToolResult
	isError: bool
	context: AgentContext


@dataclass
class AgentTurnContext:
	message: AssistantMessage
	toolResults: list[ToolResultMessage]
	context: AgentContext
	newMessages: list[AgentMessage]


@dataclass
class AgentTurnDecision:
	action: Literal["continue", "end"]


@dataclass
class AgentLoopTurnUpdate:
	context: AgentContext | None = None
	messages: list[AgentMessage] | None = None
	model: Model | None = None
	thinkingLevel: ThinkingLevel | None = None


@dataclass
class PrepareRequestContext:
	context: AgentContext
	model: Model
	thinkingLevel: ThinkingLevel


@dataclass
class AgentToolCallOutcome:
	toolCall: ToolCall
	result: AgentToolResult
	isError: bool
	durationMs: int | None = None


# --- 钩子类型别名（同步/异步均可）---

ConvertToLlm = Callable[[list[AgentMessage]], MaybeAsync]
TransformContext = Callable[[list[AgentMessage], Union[AbortSignal, None]], Awaitable[list[AgentMessage]]]
GetApiKey = Callable[[str], MaybeAsync]
FinishTurn = Callable[[AgentTurnContext, Union[AbortSignal, None]], MaybeAsync]
PrepareRequest = Callable[[PrepareRequestContext, Union[AbortSignal, None]], MaybeAsync]
PrepareNextTurn = Callable[[AgentTurnContext], MaybeAsync]
GetMessages = Callable[[], Awaitable[list[AgentMessage]]]
BeforeToolCall = Callable[[BeforeToolCallContext, Union[AbortSignal, None]], Awaitable[Union[BeforeToolCallResult, None]]]
AfterToolCall = Callable[[AfterToolCallContext, Union[AbortSignal, None]], Awaitable[Union[AfterToolCallResult, None]]]

# StreamFn: (model, context, options) -> AssistantMessageEventStream（同步返回，内部异步跑）
StreamFn = Callable[[Model, TranscriptContext, Union[SimpleStreamOptions, None]], Any]


@dataclass
class AgentLoopConfig(SimpleStreamOptions):
	"""对照 types.ts: AgentLoopConfig。继承 SimpleStreamOptions 对应 TS 的 extends。"""

	model: Model | None = None
	convertToLlm: ConvertToLlm | None = None
	transformContext: TransformContext | None = None
	getApiKey: GetApiKey | None = None
	finishTurn: FinishTurn | None = None
	prepareRequest: PrepareRequest | None = None
	prepareNextTurn: PrepareNextTurn | None = None
	getSteeringMessages: GetMessages | None = None
	getFollowUpMessages: GetMessages | None = None
	toolExecution: ToolExecutionMode = "parallel"
	beforeToolCall: BeforeToolCall | None = None
	afterToolCall: AfterToolCall | None = None


@dataclass
class AgentState:
	"""对照 types.ts: AgentState。systemPrompt 是回放出来的只读视图。"""

	model: Model
	thinkingLevel: ThinkingLevel = "off"
	tools: list[AgentTool] = field(default_factory=list)
	messages: list[AgentMessage] = field(default_factory=list)
	isStreaming: bool = False
	streamingMessage: AgentMessage | None = None
	pendingToolCalls: set[str] = field(default_factory=set)
	errorMessage: str | None = None

	@property
	def systemPrompt(self) -> str:
		from ..ai.transcript import get_current_system_prompt

		return get_current_system_prompt(self.messages)