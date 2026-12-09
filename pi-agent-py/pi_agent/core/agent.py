"""有状态 Agent。对照源: pi/packages/agent/src/agent.ts

Agent 拥有 transcript、发生命周期事件、执行工具，并暴露 steering/follow-up 队列 API。
命名约定: 方法用 snake_case（Python 惯例），钩子属性保持 camelCase 与 AgentLoopConfig 一致。
`continue` 是 Python 关键字，对应方法名为 continue_。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Union

from ..ai.event_stream import now_ms
from ..ai.transcript import create_initial_system_message, get_current_system_message, to_tool_declaration
from ..ai.types import (
	AgentMessage,
	AssistantMessage,
	ImageContent,
	Message,
	Model,
	TextContent,
	ThinkingLevel,
	ToolResultMessage,
	Usage,
	UserMessage,
)
from ..abort import AbortSignal
from .agent_loop import _maybe_await, run_agent_loop, run_agent_loop_continue
from .stream_fn import get_default_stream_fn
from .types import (
	AgentContext,
	AgentEvent,
	AgentLoopConfig,
	AgentLoopTurnUpdate,
	AgentState,
	AgentTool,
	AgentTurnContext,
	QueueMode,
	StreamFn,
	ToolExecutionMode,
)

Listener = Callable[[AgentEvent, AbortSignal], Union[None, Awaitable[None]]]


def default_convert_to_llm(messages: list[AgentMessage]) -> list[Message]:
	return [m for m in messages if getattr(m, "role", None) in ("system", "user", "assistant", "toolResult")]


DEFAULT_MODEL = Model(id="unknown", name="unknown", api="unknown", provider="unknown")


@dataclass
class AgentInitialState:
	systemPrompt: str | None = None
	model: Model | None = None
	thinkingLevel: ThinkingLevel = "off"
	tools: list[AgentTool] = field(default_factory=list)
	messages: list[AgentMessage] = field(default_factory=list)


@dataclass
class AgentOptions:
	initialState: AgentInitialState | None = None
	streamFn: StreamFn | None = None
	convertToLlm: Callable | None = None
	transformContext: Callable | None = None
	getApiKey: Callable | None = None
	beforeToolCall: Callable | None = None
	afterToolCall: Callable | None = None
	finishTurn: Callable | None = None
	prepareRequest: Callable | None = None
	prepareNextTurn: Callable | None = None
	prepareNextTurnWithContext: Callable | None = None
	steeringMode: QueueMode = "one-at-a-time"
	followUpMode: QueueMode = "one-at-a-time"
	sessionId: str | None = None
	toolExecution: ToolExecutionMode = "parallel"


class _PendingMessageQueue:
	"""对照 agent.ts: PendingMessageQueue。mode 控制每次 drain 取全部还是只取最旧一条。"""

	def __init__(self, mode: QueueMode):
		self.mode = mode
		self._messages: list[AgentMessage] = []

	def enqueue(self, message: AgentMessage) -> None:
		self._messages.append(message)

	def has_items(self) -> bool:
		return bool(self._messages)

	def peek(self) -> list[AgentMessage]:
		if self.mode == "all":
			return list(self._messages)
		return self._messages[:1]

	def drain(self) -> list[AgentMessage]:
		drained = self.peek()
		self._messages = self._messages[len(drained):]
		return drained

	def clear(self) -> None:
		self._messages = []


@dataclass
class _ActiveRun:
	task: asyncio.Task
	signal: AbortSignal


class Agent:
	def __init__(self, options: AgentOptions | None = None):
		options = options or AgentOptions()
		initial = options.initialState or AgentInitialState()
		tools = list(initial.tools)
		messages = list(initial.messages)
		initial_message = create_initial_system_message(initial.systemPrompt, [to_tool_declaration(t) for t in tools])
		if initial_message is not None and (not messages or getattr(messages[0], "role", None) != "system"):
			messages.insert(0, initial_message)

		self._state = AgentState(
			model=initial.model if initial.model is not None else DEFAULT_MODEL,
			thinkingLevel=initial.thinkingLevel,
			tools=tools,
			messages=messages,
		)
		self._listeners: list[Listener] = []
		self._steering_queue = _PendingMessageQueue(options.steeringMode)
		self._follow_up_queue = _PendingMessageQueue(options.followUpMode)
		self._active_run: _ActiveRun | None = None

		self.convertToLlm = options.convertToLlm or default_convert_to_llm
		self.transformContext = options.transformContext
		self.streamFunction = options.streamFn or get_default_stream_fn()
		self.getApiKey = options.getApiKey
		self.beforeToolCall = options.beforeToolCall
		self.afterToolCall = options.afterToolCall
		self.finishTurn = options.finishTurn
		self.prepareRequest = options.prepareRequest
		self.prepareNextTurn = options.prepareNextTurn
		self.prepareNextTurnWithContext = options.prepareNextTurnWithContext
		self.sessionId = options.sessionId
		self.toolExecution = options.toolExecution

	# --- 状态与订阅 ---

	@property
	def state(self) -> AgentState:
		return self._state

	def subscribe(self, listener: Listener) -> Callable[[], None]:
		"""订阅生命周期事件。listener 按订阅顺序 await，计入本次 run 的收尾。
		agent_end 是最后一个事件，但所有 listener 落定后 agent 才回到 idle。"""
		self._listeners.append(listener)

		def unsubscribe() -> None:
			if listener in self._listeners:
				self._listeners.remove(listener)

		return unsubscribe

	# --- 队列 API ---

	@property
	def steeringMode(self) -> QueueMode:
		return self._steering_queue.mode

	@steeringMode.setter
	def steeringMode(self, mode: QueueMode) -> None:
		self._steering_queue.mode = mode

	@property
	def followUpMode(self) -> QueueMode:
		return self._follow_up_queue.mode

	@followUpMode.setter
	def followUpMode(self, mode: QueueMode) -> None:
		self._follow_up_queue.mode = mode

	def steer(self, message: AgentMessage) -> None:
		"""排队一条消息，在当前 assistant turn 结束后注入。"""
		self._steering_queue.enqueue(message)

	def follow_up(self, message: AgentMessage) -> None:
		"""排队一条消息，等 agent 本该停下时才处理。"""
		self._follow_up_queue.enqueue(message)

	def clear_steering_queue(self) -> None:
		self._steering_queue.clear()

	def clear_follow_up_queue(self) -> None:
		self._follow_up_queue.clear()

	def clear_all_queues(self) -> None:
		self.clear_steering_queue()
		self.clear_follow_up_queue()

	def has_queued_messages(self) -> bool:
		return self._steering_queue.has_items() or self._follow_up_queue.has_items()

	def peek_queued_messages(self) -> list[AgentMessage]:
		steering = self._steering_queue.peek()
		return steering if steering else self._follow_up_queue.peek()

	# --- 运行控制 ---

	@property
	def signal(self) -> AbortSignal | None:
		return self._active_run.signal if self._active_run else None

	def abort(self) -> None:
		if self._active_run:
			self._active_run.signal.abort()

	async def wait_for_idle(self) -> None:
		if self._active_run:
			await asyncio.shield(self._active_run.task)

	def reset(self) -> None:
		"""清空会话与队列，保留回放出的 prompt/工具基线 system 消息。"""
		if self._active_run:
			raise RuntimeError("Agent is already processing. Wait for completion before resetting.")
		baseline = get_current_system_message(self._state.messages)
		self._state.messages = [baseline] if baseline else []
		self._state.isStreaming = False
		self._state.streamingMessage = None
		self._state.pendingToolCalls = set()
		self._state.errorMessage = None
		self.clear_all_queues()

	async def prompt(
		self, input: Union[str, AgentMessage, list[AgentMessage]], images: list[ImageContent] | None = None
	) -> None:
		if self._active_run:
			raise RuntimeError(
				"Agent is already processing a prompt. Use steer() or follow_up() to queue messages, or wait for completion."
			)
		messages = self._normalize_prompt_input(input, images)
		await self._run_prompt_messages(messages)

	async def continue_(self) -> None:
		"""从当前 transcript 继续。最后一条消息必须是 user 或 toolResult。"""
		if self._active_run:
			raise RuntimeError("Agent is already processing. Wait for completion before continuing.")
		messages = self._state.messages
		if not messages or all(getattr(m, "role", None) == "system" for m in messages):
			raise RuntimeError("No messages to continue from")
		if messages[-1].role == "assistant":
			queued_steering = self._steering_queue.drain()
			if queued_steering:
				await self._run_prompt_messages(queued_steering, skip_initial_steering_poll=True)
				return
			queued_follow_ups = self._follow_up_queue.drain()
			if queued_follow_ups:
				await self._run_prompt_messages(queued_follow_ups)
				return
			raise RuntimeError("Cannot continue from message role: assistant")
		await self._run_continuation()

	# --- 内部实现 ---

	def _normalize_prompt_input(
		self, input: Union[str, AgentMessage, list[AgentMessage]], images: list[ImageContent] | None
	) -> list[AgentMessage]:
		if isinstance(input, list):
			return input
		if not isinstance(input, str):
			return [input]
		content: list[Any] = [TextContent(text=input)]
		if images:
			content.extend(images)
		return [UserMessage(content=content, timestamp=now_ms())]

	async def _run_prompt_messages(self, messages: list[AgentMessage], skip_initial_steering_poll: bool = False) -> None:
		async def executor(signal: AbortSignal) -> None:
			await run_agent_loop(
				messages,
				self._create_context_snapshot(),
				self._create_loop_config(skip_initial_steering_poll),
				self._process_event,
				signal,
				self.streamFunction,
			)

		await self._run_with_lifecycle(executor)

	async def _run_continuation(self) -> None:
		async def executor(signal: AbortSignal) -> None:
			await run_agent_loop_continue(
				self._create_context_snapshot(),
				self._create_loop_config(),
				self._process_event,
				signal,
				self.streamFunction,
			)

		await self._run_with_lifecycle(executor)

	def _create_context_snapshot(self) -> AgentContext:
		return AgentContext(messages=list(self._state.messages), tools=list(self._state.tools))

	def _create_loop_config(self, skip_initial_steering_poll: bool = False) -> AgentLoopConfig:
		skip = skip_initial_steering_poll

		async def get_steering() -> list[AgentMessage]:
			nonlocal skip
			if skip:
				skip = False
				return []
			return self._steering_queue.drain()

		async def get_follow_ups() -> list[AgentMessage]:
			return self._follow_up_queue.drain()

		prepare_next_turn = None
		if self.prepareNextTurnWithContext or self.prepareNextTurn:
			async def prepare_next_turn(context: AgentTurnContext) -> AgentLoopTurnUpdate | None:
				if self.prepareNextTurnWithContext:
					return await _maybe_await(self.prepareNextTurnWithContext(context, self.signal))
				return await _maybe_await(self.prepareNextTurn(self.signal))

		return AgentLoopConfig(
			model=self._state.model,
			reasoning=None if self._state.thinkingLevel == "off" else self._state.thinkingLevel,
			sessionId=self.sessionId,
			toolExecution=self.toolExecution,
			beforeToolCall=self.beforeToolCall,
			afterToolCall=self.afterToolCall,
			finishTurn=self.finishTurn,
			prepareRequest=self.prepareRequest,
			prepareNextTurn=prepare_next_turn,
			convertToLlm=self.convertToLlm,
			transformContext=self.transformContext,
			getApiKey=self.getApiKey,
			getSteeringMessages=get_steering,
			getFollowUpMessages=get_follow_ups,
		)

	async def _run_with_lifecycle(self, executor: Callable[[AbortSignal], Awaitable[None]]) -> None:
		if self._active_run:
			raise RuntimeError("Agent is already processing.")
		signal = AbortSignal()
		self._active_run = _ActiveRun(task=asyncio.current_task(), signal=signal)
		self._state.isStreaming = True
		self._state.streamingMessage = None
		self._state.errorMessage = None
		try:
			await executor(signal)
		except Exception as error:
			await self._handle_run_failure(error, signal.aborted)
		finally:
			self._finish_run()

	async def _handle_run_failure(self, error: Exception, aborted: bool) -> None:
		failure_message = AssistantMessage(
			content=[TextContent(text="")],
			api=self._state.model.api,
			provider=self._state.model.provider,
			model=self._state.model.id,
			usage=Usage(),
			stopReason="aborted" if aborted else "error",
			errorMessage=str(error),
			timestamp=now_ms(),
		)
		await self._process_event(AgentEvent(type="message_start", message=failure_message))
		await self._process_event(AgentEvent(type="message_end", message=failure_message))
		await self._process_event(AgentEvent(type="turn_end", message=failure_message, toolResults=[]))
		await self._process_event(AgentEvent(type="agent_end", messages=[failure_message]))

	def _finish_run(self) -> None:
		self._state.isStreaming = False
		self._state.streamingMessage = None
		self._state.pendingToolCalls = set()
		self._active_run = None

	async def _process_event(self, event: AgentEvent) -> None:
		"""先归约内部状态，再按序 await 所有 listener。"""
		if event.type in ("message_start", "message_update"):
			self._state.streamingMessage = event.message
		elif event.type == "message_end":
			self._state.streamingMessage = None
			self._state.messages.append(event.message)
		elif event.type == "tool_execution_start":
			self._state.pendingToolCalls = self._state.pendingToolCalls | {event.toolCallId}
		elif event.type == "tool_execution_end":
			self._state.pendingToolCalls = self._state.pendingToolCalls - {event.toolCallId}
		elif event.type == "turn_end":
			message = event.message
			if getattr(message, "role", None) == "assistant" and getattr(message, "errorMessage", None):
				self._state.errorMessage = message.errorMessage
		elif event.type == "agent_end":
			self._state.streamingMessage = None

		if self._active_run is None:
			raise RuntimeError("Agent listener invoked outside active run")
		signal = self._active_run.signal
		for listener in list(self._listeners):
			await _maybe_await(listener(event, signal))