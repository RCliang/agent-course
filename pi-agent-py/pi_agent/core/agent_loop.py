"""Agent loop。对照源: pi/packages/agent/src/agent-loop.ts

全程使用 AgentMessage，只在 LLM 调用边界经 convertToLlm 转成 Message[]。
结构索引（对照 TS 函数名）:
- agent_loop / agent_loop_continue      事件流入口（后台任务 + EventStream）
- run_agent_loop / run_agent_loop_continue  await 版入口（Agent 类用这两个）
- _run_loop                             双层循环：内层跑工具+steering，外层等 follow-up
- _declare_tool_changes                 工具装载变化 → system 消息增量声明
- _stream_assistant_response            AgentMessage[] → Message[] → streamFn → 事件
- _execute_tool_calls(_sequential/_parallel)  工具批执行
- _prepare/_execute_prepared/_finalize  单工具调用三段式 + before/after 钩子
- run_tool_call                         工具内嵌套调用工具的公共入口（无事件）
"""

from __future__ import annotations

import asyncio
import copy
import time
from dataclasses import dataclass, replace
from typing import Any, Awaitable, Callable, Union

from ..ai.event_stream import EventStream, now_ms
from ..ai.transcript import (
	ToolStateChanges,
	get_current_tools,
	get_tool_state_changes,
	normalize_context,
	to_tool_declaration,
)
from ..ai.types import (
	AgentMessage,
	AssistantMessage,
	Context,
	SystemMessage,
	TextContent,
	ToolCall,
	ToolResultMessage,
)
from ..ai.validation import validate_tool_arguments
from ..abort import AbortSignal
from .stream_fn import get_default_stream_fn
from .types import (
	AfterToolCallContext,
	AgentContext,
	AgentEvent,
	AgentLoopConfig,
	AgentTool,
	AgentToolCallOutcome,
	AgentToolResult,
	AgentTurnContext,
	BeforeToolCallContext,
	PrepareRequestContext,
	StreamFn,
)

AgentEventSink = Callable[[AgentEvent], Union[None, Awaitable[None]]]


async def _maybe_await(value: Any) -> Any:
	if asyncio.iscoroutine(value) or isinstance(value, asyncio.Future):
		return await value
	return value


async def _emit(emit: AgentEventSink, event: AgentEvent) -> None:
	await _maybe_await(emit(event))


def _level_to_reasoning(thinking_level: str | None, current: str | None) -> str | None:
	if thinking_level is None:
		return current
	return None if thinking_level == "off" else thinking_level


# --- 事件流入口 (agent-loop.ts: agentLoop / agentLoopContinue) ---


def _create_agent_stream() -> EventStream[AgentEvent, list[AgentMessage]]:
	return EventStream(
		lambda e: e.type == "agent_end",
		lambda e: e.messages if e.messages is not None else [],
	)


def agent_loop(
	prompts: list[AgentMessage],
	context: AgentContext,
	config: AgentLoopConfig,
	signal: AbortSignal | None,
	stream_fn: StreamFn | None,
) -> EventStream[AgentEvent, list[AgentMessage]]:
	stream = _create_agent_stream()

	async def emit(event: AgentEvent) -> None:
		stream.push(event)

	async def run() -> None:
		messages = await run_agent_loop(prompts, context, config, emit, signal, stream_fn)
		stream.end(messages)

	task = asyncio.get_running_loop().create_task(run())
	task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
	return stream


def agent_loop_continue(
	context: AgentContext,
	config: AgentLoopConfig,
	signal: AbortSignal | None,
	stream_fn: StreamFn | None,
) -> EventStream[AgentEvent, list[AgentMessage]]:
	_check_continuable(context)
	stream = _create_agent_stream()

	async def emit(event: AgentEvent) -> None:
		stream.push(event)

	async def run() -> None:
		messages = await run_agent_loop_continue(context, config, emit, signal, stream_fn)
		stream.end(messages)

	task = asyncio.get_running_loop().create_task(run())
	task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
	return stream


def _check_continuable(context: AgentContext) -> None:
	if not context.messages:
		raise RuntimeError("Cannot continue: no messages in context")
	if context.messages[-1].role == "assistant":
		raise RuntimeError("Cannot continue from message role: assistant")


# --- await 版入口 (agent-loop.ts: runAgentLoop / runAgentLoopContinue) ---


async def run_agent_loop(
	prompts: list[AgentMessage],
	context: AgentContext,
	config: AgentLoopConfig,
	emit: AgentEventSink,
	signal: AbortSignal | None,
	stream_fn: StreamFn | None,
) -> list[AgentMessage]:
	initial_messages = _declare_tool_changes(context, prompts)
	new_messages: list[AgentMessage] = list(initial_messages)
	current_context = AgentContext(
		messages=[*context.messages, *initial_messages],
		tools=context.tools,
	)

	await _emit(emit, AgentEvent(type="agent_start"))
	await _emit(emit, AgentEvent(type="turn_start"))
	for message in initial_messages:
		await _emit(emit, AgentEvent(type="message_start", message=message))
		await _emit(emit, AgentEvent(type="message_end", message=message))

	await _run_loop(current_context, new_messages, config, signal, emit, stream_fn or get_default_stream_fn())
	return new_messages


async def run_agent_loop_continue(
	context: AgentContext,
	config: AgentLoopConfig,
	emit: AgentEventSink,
	signal: AbortSignal | None,
	stream_fn: StreamFn | None,
) -> list[AgentMessage]:
	_check_continuable(context)
	new_messages: list[AgentMessage] = []
	current_context = AgentContext(messages=list(context.messages), tools=context.tools)

	await _emit(emit, AgentEvent(type="agent_start"))
	await _emit(emit, AgentEvent(type="turn_start"))

	await _run_loop(current_context, new_messages, config, signal, emit, stream_fn or get_default_stream_fn())
	return new_messages


# --- 主循环 (agent-loop.ts: runLoop) ---


async def _get_steering(config: AgentLoopConfig) -> list[AgentMessage]:
	return (await config.getSteeringMessages()) if config.getSteeringMessages else []


async def _run_loop(
	initial_context: AgentContext,
	new_messages: list[AgentMessage],
	initial_config: AgentLoopConfig,
	signal: AbortSignal | None,
	emit: AgentEventSink,
	stream_function: StreamFn,
) -> None:
	current_context = initial_context
	config = initial_config
	last_completed_turn: AgentTurnContext | None = None
	explicit_continuation = False
	# 启动时先查一次 steering（用户可能在等待时已输入）
	pending_messages = await _get_steering(config)

	# 外层循环：agent 本该停下时，若有排队的 follow-up 消息则继续
	while True:
		has_more_tool_calls = True

		# 内层循环：处理工具调用与 steering 消息
		while has_more_tool_calls or pending_messages:
			prepared_messages: list[AgentMessage] = []
			if last_completed_turn is not None:
				snapshot = (
					await _maybe_await(config.prepareNextTurn(last_completed_turn)) if config.prepareNextTurn else None
				)
				if snapshot is not None:
					current_context = snapshot.context if snapshot.context is not None else current_context
					prepared_messages = snapshot.messages or []
					config = replace(
						config,
						model=snapshot.model if snapshot.model is not None else config.model,
						reasoning=_level_to_reasoning(snapshot.thinkingLevel, config.reasoning),
					)
				# prepare 可能耗时（如 compaction）。期间排队的 steering 在这里取走；
				# 仅当上一次 poll 为空才再 poll，否则 one-at-a-time 模式一轮会送两条。
				if not pending_messages:
					pending_messages = await _get_steering(config)
				await _emit(emit, AgentEvent(type="turn_start"))

			# 下一轮 assistant 响应前，先处理 prepared 与排队消息
			for message in _declare_tool_changes(current_context, [*prepared_messages, *pending_messages]):
				await _emit(emit, AgentEvent(type="message_start", message=message))
				await _emit(emit, AgentEvent(type="message_end", message=message))
				current_context.messages.append(message)
				new_messages.append(message)
			pending_messages = []

			if config.prepareRequest:
				request_update = await _maybe_await(
					config.prepareRequest(
						PrepareRequestContext(
							context=current_context,
							model=config.model,
							thinkingLevel=config.reasoning or "off",
						),
						signal,
					)
				)
				if request_update is not None:
					current_context = request_update.context if request_update.context is not None else current_context
					config = replace(
						config,
						model=request_update.model if request_update.model is not None else config.model,
						reasoning=_level_to_reasoning(request_update.thinkingLevel, config.reasoning),
					)

			# 流式获取 assistant 响应
			message = await _stream_assistant_response(current_context, config, signal, emit, stream_function)
			new_messages.append(message)

			if message.stopReason in ("error", "aborted"):
				last_completed_turn = AgentTurnContext(
					message=message, toolResults=[], context=current_context, newMessages=new_messages
				)
				if config.finishTurn:
					await _maybe_await(config.finishTurn(last_completed_turn, signal))
				await _emit(emit, AgentEvent(type="turn_end", message=message, toolResults=[]))
				await _emit(emit, AgentEvent(type="agent_end", messages=new_messages))
				return

			tool_calls = [c for c in message.content if c.type == "toolCall"]
			tool_results: list[ToolResultMessage] = []
			has_more_tool_calls = False
			if tool_calls:
				# stopReason=length 表示输出被 token 上限截断，参数可能不完整：全部报错而不是执行
				batch = (
					await _fail_tool_calls_from_truncated_message(tool_calls, emit)
					if message.stopReason == "length"
					else await _execute_tool_calls(current_context, message, config, signal, emit)
				)
				tool_results.extend(batch.messages)
				has_more_tool_calls = not batch.terminate
				for result in tool_results:
					current_context.messages.append(result)
					new_messages.append(result)

			last_completed_turn = AgentTurnContext(
				message=message, toolResults=tool_results, context=current_context, newMessages=new_messages
			)
			decision = await _maybe_await(config.finishTurn(last_completed_turn, signal)) if config.finishTurn else None
			await _emit(emit, AgentEvent(type="turn_end", message=message, toolResults=tool_results))

			if decision is not None and decision.action == "end":
				await _emit(emit, AgentEvent(type="agent_end", messages=new_messages))
				return

			explicit_continuation = decision is not None and decision.action == "continue"
			pending_messages = await _get_steering(config)
			if has_more_tool_calls or pending_messages:
				explicit_continuation = False

		# agent 本该在此停下。检查 follow-up 消息。
		follow_up_messages = (await config.getFollowUpMessages()) if config.getFollowUpMessages else []
		if follow_up_messages:
			explicit_continuation = False
			pending_messages = follow_up_messages
			continue

		# 没有自然请求可跑，用一轮纯上下文请求兑现 continue 决定
		if explicit_continuation:
			explicit_continuation = False
			continue

		break

	await _emit(emit, AgentEvent(type="agent_end", messages=new_messages))


# --- 工具变化声明 (agent-loop.ts: declareToolChanges / withToolChanges) ---

_NO_CHANGES = ToolStateChanges(toolsAdded=[], toolsRemoved=[])


def _with_tool_changes(message: SystemMessage, changes: ToolStateChanges) -> SystemMessage:
	return replace(
		message,
		toolsAdded=list(changes.toolsAdded) if changes.toolsAdded else None,
		toolsRemoved=list(changes.toolsRemoved) if changes.toolsRemoved else None,
	)


def _declare_tool_changes(context: AgentContext, pending_messages: list[AgentMessage]) -> list[AgentMessage]:
	"""context.tools 是运行时可执行的；transcript 的 system 消息声明模型可调用什么。
	每次请求前把差集变成 system 消息上的 toolsAdded/toolsRemoved。"""
	system_index = -1
	for i in range(len(pending_messages) - 1, -1, -1):
		if getattr(pending_messages[i], "role", None) == "system":
			system_index = i
			break
	pending = pending_messages[system_index] if system_index >= 0 else None
	if pending is not None:
		baseline = [
			_with_tool_changes(pending, _NO_CHANGES) if i == system_index else m
			for i, m in enumerate(pending_messages)
		]
	else:
		baseline = pending_messages
	changes = get_tool_state_changes(
		get_current_tools([*context.messages, *baseline]),
		[to_tool_declaration(t) for t in (context.tools or [])],
	)
	unchanged = not changes.toolsAdded and not changes.toolsRemoved

	if pending is not None:
		if unchanged and not pending.toolsAdded and not pending.toolsRemoved:
			return pending_messages
		return [
			_with_tool_changes(pending, changes) if i == system_index else m
			for i, m in enumerate(pending_messages)
		]
	if unchanged:
		return pending_messages
	update = _with_tool_changes(SystemMessage(content="", timestamp=now_ms()), changes)
	insert_index = next(
		(i for i, m in enumerate(pending_messages) if getattr(m, "role", None) != "system"),
		len(pending_messages),
	)
	return [*pending_messages[:insert_index], update, *pending_messages[insert_index:]]


# --- 流式响应 (agent-loop.ts: streamAssistantResponse) ---


async def _stream_assistant_response(
	context: AgentContext,
	config: AgentLoopConfig,
	signal: AbortSignal | None,
	emit: AgentEventSink,
	stream_function: StreamFn,
) -> AssistantMessage:
	messages = context.messages
	if config.transformContext:
		messages = await config.transformContext(messages, signal)

	llm_messages = await _maybe_await(config.convertToLlm(messages))
	llm_context = normalize_context(Context(messages=llm_messages))

	resolved_api_key = None
	if config.getApiKey:
		resolved_api_key = await _maybe_await(config.getApiKey(config.model.provider))
	resolved_api_key = resolved_api_key or config.apiKey

	response = stream_function(config.model, llm_context, replace(config, apiKey=resolved_api_key, signal=signal))

	async def result() -> AssistantMessage:
		final = await response.result()
		final.thinkingLevel = config.reasoning or "off"
		return final

	partial_message: AssistantMessage | None = None
	added_partial = False

	async for event in response:
		if event.type == "start":
			partial_message = event.partial
			context.messages.append(partial_message)
			added_partial = True
			await _emit(emit, AgentEvent(type="message_start", message=copy.copy(partial_message)))
		elif event.type in (
			"text_start",
			"text_delta",
			"text_end",
			"thinking_start",
			"thinking_delta",
			"thinking_end",
			"toolcall_start",
			"toolcall_delta",
			"toolcall_end",
		):
			if partial_message is not None:
				partial_message = event.partial
				context.messages[-1] = partial_message
				await _emit(
					emit,
					AgentEvent(type="message_update", assistantMessageEvent=event, message=copy.copy(partial_message)),
				)
		elif event.type in ("done", "error"):
			final_message = await result()
			if added_partial:
				context.messages[-1] = final_message
			else:
				context.messages.append(final_message)
				await _emit(emit, AgentEvent(type="message_start", message=copy.copy(final_message)))
			await _emit(emit, AgentEvent(type="message_end", message=final_message))
			return final_message

	final_message = await result()
	if added_partial:
		context.messages[-1] = final_message
	else:
		context.messages.append(final_message)
		await _emit(emit, AgentEvent(type="message_start", message=copy.copy(final_message)))
	await _emit(emit, AgentEvent(type="message_end", message=final_message))
	return final_message


# --- 工具批执行 (agent-loop.ts: executeToolCalls 系列) ---


@dataclass
class _ExecutedToolCallBatch:
	messages: list[ToolResultMessage]
	terminate: bool


@dataclass
class _PreparedToolCall:
	toolCall: ToolCall
	tool: AgentTool
	args: Any


@dataclass
class _ImmediateToolCallOutcome:
	result: AgentToolResult
	isError: bool


@dataclass
class _ExecutedToolCallOutcome:
	result: AgentToolResult
	isError: bool
	durationMs: int


def _should_terminate_tool_batch(finalized_calls: list[AgentToolCallOutcome]) -> bool:
	return bool(finalized_calls) and all(f.result.terminate is True for f in finalized_calls)


async def _fail_tool_calls_from_truncated_message(
	tool_calls: list[ToolCall], emit: AgentEventSink
) -> _ExecutedToolCallBatch:
	messages: list[ToolResultMessage] = []
	for tool_call in tool_calls:
		await _emit(
			emit,
			AgentEvent(type="tool_execution_start", toolCallId=tool_call.id, toolName=tool_call.name, args=tool_call.arguments),
		)
		finalized = AgentToolCallOutcome(
			toolCall=tool_call,
			result=_create_error_tool_result(
				f'Tool call "{tool_call.name}" was not executed: the response hit the output token limit, '
				"so its arguments may be truncated. Re-issue the tool call with complete arguments."
			),
			isError=True,
		)
		await _emit_tool_execution_end(finalized, emit)
		tool_result_message = _create_tool_result_message(finalized)
		await _emit_tool_result_message(tool_result_message, emit)
		messages.append(tool_result_message)
	return _ExecutedToolCallBatch(messages=messages, terminate=False)


async def _execute_tool_calls(
	current_context: AgentContext,
	assistant_message: AssistantMessage,
	config: AgentLoopConfig,
	signal: AbortSignal | None,
	emit: AgentEventSink,
) -> _ExecutedToolCallBatch:
	tool_calls = [c for c in assistant_message.content if c.type == "toolCall"]
	tools_by_name = {t.name: t for t in (current_context.tools or [])}
	has_sequential_tool_call = any(
		tools_by_name.get(tc.name) is not None and tools_by_name[tc.name].executionMode == "sequential"
		for tc in tool_calls
	)
	if config.toolExecution == "sequential" or has_sequential_tool_call:
		return await _execute_tool_calls_sequential(current_context, assistant_message, tool_calls, config, signal, emit)
	return await _execute_tool_calls_parallel(current_context, assistant_message, tool_calls, config, signal, emit)


async def _execute_tool_calls_sequential(
	current_context: AgentContext,
	assistant_message: AssistantMessage,
	tool_calls: list[ToolCall],
	config: AgentLoopConfig,
	signal: AbortSignal | None,
	emit: AgentEventSink,
) -> _ExecutedToolCallBatch:
	finalized_calls: list[AgentToolCallOutcome] = []
	messages: list[ToolResultMessage] = []

	for tool_call in tool_calls:
		await _emit(
			emit,
			AgentEvent(type="tool_execution_start", toolCallId=tool_call.id, toolName=tool_call.name, args=tool_call.arguments),
		)
		preparation = await _prepare_tool_call(current_context, assistant_message, tool_call, config, signal)
		if isinstance(preparation, _ImmediateToolCallOutcome):
			finalized = AgentToolCallOutcome(toolCall=tool_call, result=preparation.result, isError=preparation.isError)
		else:
			executed = await _execute_prepared_tool_call(preparation, signal, _tool_update_sink(tool_call, emit))
			finalized = await _finalize_executed_tool_call(
				current_context, assistant_message, preparation, executed, config, signal
			)
		await _emit_tool_execution_end(finalized, emit)
		tool_result_message = _create_tool_result_message(finalized)
		await _emit_tool_result_message(tool_result_message, emit)
		finalized_calls.append(finalized)
		messages.append(tool_result_message)

	return _ExecutedToolCallBatch(messages=messages, terminate=_should_terminate_tool_batch(finalized_calls))


async def _execute_tool_calls_parallel(
	current_context: AgentContext,
	assistant_message: AssistantMessage,
	tool_calls: list[ToolCall],
	config: AgentLoopConfig,
	signal: AbortSignal | None,
	emit: AgentEventSink,
) -> _ExecutedToolCallBatch:
	# prepare 按顺序做（钩子可能串行敏感），执行并发；
	# tool_execution_end 按完成顺序发，toolResult 消息按 assistant 源顺序发。
	entries: list[Union[AgentToolCallOutcome, Callable[[], Awaitable[AgentToolCallOutcome]]]] = []

	for tool_call in tool_calls:
		await _emit(
			emit,
			AgentEvent(type="tool_execution_start", toolCallId=tool_call.id, toolName=tool_call.name, args=tool_call.arguments),
		)
		preparation = await _prepare_tool_call(current_context, assistant_message, tool_call, config, signal)
		if isinstance(preparation, _ImmediateToolCallOutcome):
			finalized = AgentToolCallOutcome(toolCall=tool_call, result=preparation.result, isError=preparation.isError)
			await _emit_tool_execution_end(finalized, emit)
			entries.append(finalized)
			continue

		async def run_prepared(
			prepared: _PreparedToolCall = preparation, call: ToolCall = tool_call
		) -> AgentToolCallOutcome:
			if signal is not None and signal.aborted:
				finalized = AgentToolCallOutcome(
					toolCall=call, result=_create_error_tool_result("Operation aborted"), isError=True
				)
				await _emit_tool_execution_end(finalized, emit)
				return finalized
			executed = await _execute_prepared_tool_call(prepared, signal, _tool_update_sink(call, emit))
			finalized = await _finalize_executed_tool_call(
				current_context, assistant_message, prepared, executed, config, signal
			)
			await _emit_tool_execution_end(finalized, emit)
			return finalized

		entries.append(run_prepared)

	async def resolve(entry: Any) -> AgentToolCallOutcome:
		return await entry() if callable(entry) else entry

	ordered = await asyncio.gather(*(resolve(entry) for entry in entries))
	messages: list[ToolResultMessage] = []
	for finalized in ordered:
		tool_result_message = _create_tool_result_message(finalized)
		await _emit_tool_result_message(tool_result_message, emit)
		messages.append(tool_result_message)

	return _ExecutedToolCallBatch(messages=list(messages), terminate=_should_terminate_tool_batch(list(ordered)))


# --- 单工具调用三段式 (agent-loop.ts: prepareToolCall / executePreparedToolCall / finalizeExecutedToolCall) ---


def _prepare_tool_call_arguments(tool: AgentTool, tool_call: ToolCall) -> ToolCall:
	if tool.prepareArguments is None:
		return tool_call
	prepared = tool.prepareArguments(tool_call.arguments)
	if prepared is tool_call.arguments:
		return tool_call
	return replace(tool_call, arguments=prepared)


async def _prepare_tool_call(
	current_context: AgentContext,
	assistant_message: AssistantMessage,
	tool_call: ToolCall,
	config: Any,  # 含 beforeToolCall/afterToolCall 钩子的配置（AgentLoopConfig 或 RunToolCallOptions）
	signal: AbortSignal | None,
	tools: list[AgentTool] | None = None,
) -> Union[_PreparedToolCall, _ImmediateToolCallOutcome]:
	# 已中止则跳过 prepare 与钩子；调用方仍会记录结果，保证每个调用都有归宿
	if signal is not None and signal.aborted:
		return _ImmediateToolCallOutcome(result=_create_error_tool_result("Operation aborted"), isError=True)
	if tools is None:
		tools = current_context.tools or []
	tool = next((t for t in tools if t.name == tool_call.name), None)
	if tool is None:
		return _ImmediateToolCallOutcome(
			result=_create_error_tool_result(f"Tool {tool_call.name} not found"), isError=True
		)
	try:
		prepared_tool_call = _prepare_tool_call_arguments(tool, tool_call)
		validated_args = validate_tool_arguments(tool, prepared_tool_call)
		if getattr(config, "beforeToolCall", None):
			before_result = await config.beforeToolCall(
				BeforeToolCallContext(
					assistantMessage=assistant_message, toolCall=tool_call, args=validated_args, context=current_context
				),
				signal,
			)
			if signal is not None and signal.aborted:
				return _ImmediateToolCallOutcome(result=_create_error_tool_result("Operation aborted"), isError=True)
			if before_result is not None and before_result.block:
				result = _create_error_tool_result(before_result.reason or "Tool execution was blocked")
				if before_result.terminate is True:
					result.terminate = True
				return _ImmediateToolCallOutcome(result=result, isError=True)
		return _PreparedToolCall(toolCall=tool_call, tool=tool, args=validated_args)
	except Exception as error:
		return _ImmediateToolCallOutcome(result=_create_error_tool_result(str(error)), isError=True)


def _tool_update_sink(tool_call: ToolCall, emit: AgentEventSink) -> Callable[[AgentToolResult], Any]:
	def sink(partial_result: AgentToolResult) -> Any:
		return _emit(
			emit,
			AgentEvent(
				type="tool_execution_update",
				toolCallId=tool_call.id,
				toolName=tool_call.name,
				args=tool_call.arguments,
				partialResult=partial_result,
			),
		)

	return sink


async def _execute_prepared_tool_call(
	prepared: _PreparedToolCall,
	signal: AbortSignal | None,
	on_update: Callable[[AgentToolResult], Any],
) -> _ExecutedToolCallOutcome:
	update_events: list[asyncio.Future] = []
	accepting_updates = True
	started_at = time.perf_counter()

	def elapsed() -> int:
		return round((time.perf_counter() - started_at) * 1000)

	def on_update_wrapper(partial_result: AgentToolResult) -> None:
		if not accepting_updates:
			return
		value = on_update(partial_result)
		if asyncio.iscoroutine(value):
			update_events.append(asyncio.ensure_future(value))

	try:
		result = await prepared.tool.execute(prepared.toolCall.id, prepared.args, signal, on_update_wrapper)
		duration_ms = elapsed()
		accepting_updates = False
		if update_events:
			await asyncio.gather(*update_events)
		return _ExecutedToolCallOutcome(result=result, isError=result.isError is True, durationMs=duration_ms)
	except Exception as error:
		duration_ms = elapsed()
		accepting_updates = False
		if update_events:
			await asyncio.gather(*update_events)
		return _ExecutedToolCallOutcome(
			result=_create_error_tool_result(str(error)), isError=True, durationMs=duration_ms
		)
	finally:
		accepting_updates = False


async def _finalize_executed_tool_call(
	current_context: AgentContext,
	assistant_message: AssistantMessage,
	prepared: _PreparedToolCall,
	executed: _ExecutedToolCallOutcome,
	config: Any,
	signal: AbortSignal | None,
) -> AgentToolCallOutcome:
	result = executed.result
	is_error = executed.isError

	if getattr(config, "afterToolCall", None):
		try:
			after_result = await config.afterToolCall(
				AfterToolCallContext(
					assistantMessage=assistant_message,
					toolCall=prepared.toolCall,
					args=prepared.args,
					result=result,
					isError=is_error,
					context=current_context,
				),
				signal,
			)
			if after_result is not None:
				# content 被替换而 structuredContent 没跟着替换时，丢弃后者（可能已不匹配）
				structured_content = (
					after_result.structuredContent
					if after_result.structuredContent is not None
					else (None if after_result.content is not None else result.structuredContent)
				)
				result = replace(
					result,
					content=after_result.content if after_result.content is not None else result.content,
					details=after_result.details if after_result.details is not None else result.details,
					usage=after_result.usage if after_result.usage is not None else result.usage,
					terminate=after_result.terminate if after_result.terminate is not None else result.terminate,
					structuredContent=structured_content,
				)
				is_error = after_result.isError if after_result.isError is not None else is_error
		except Exception as error:
			result = _create_error_tool_result(str(error))
			is_error = True

	return AgentToolCallOutcome(
		toolCall=prepared.toolCall, result=result, isError=is_error, durationMs=executed.durationMs
	)


@dataclass
class RunToolCallOptions:
	"""run_tool_call 的选项。对照 agent-loop.ts: RunToolCallOptions。"""

	tools: list[AgentTool]
	assistantMessage: AssistantMessage
	context: AgentContext
	signal: AbortSignal | None = None
	onUpdate: Callable[[AgentToolResult], Any] | None = None
	beforeToolCall: Any = None
	afterToolCall: Any = None


async def run_tool_call(tool_call: ToolCall, options: RunToolCallOptions) -> AgentToolCallOutcome:
	"""工具内调用其他工具时走这里：与模型发起的调用同样的 prepare/校验/钩子流程，但不发事件。
	永不因工具失败而抛异常：中止、未知工具、校验失败、block、抛错都变成 isError=True。"""
	preparation = await _prepare_tool_call(
		options.context, options.assistantMessage, tool_call, options, options.signal, options.tools
	)
	if isinstance(preparation, _ImmediateToolCallOutcome):
		return AgentToolCallOutcome(toolCall=tool_call, result=preparation.result, isError=preparation.isError)
	executed = await _execute_prepared_tool_call(
		preparation, options.signal, options.onUpdate or (lambda partial: None)
	)
	return await _finalize_executed_tool_call(
		options.context, options.assistantMessage, preparation, executed, options, options.signal
	)


# --- 结果与消息构造 ---


def _create_error_tool_result(message: str) -> AgentToolResult:
	return AgentToolResult(content=[TextContent(text=message)], details={})


async def _emit_tool_execution_end(finalized: AgentToolCallOutcome, emit: AgentEventSink) -> None:
	await _emit(
		emit,
		AgentEvent(
			type="tool_execution_end",
			toolCallId=finalized.toolCall.id,
			toolName=finalized.toolCall.name,
			result=finalized.result,
			isError=finalized.isError,
			durationMs=finalized.durationMs,
		),
	)


def _create_tool_result_message(finalized: AgentToolCallOutcome) -> ToolResultMessage:
	return ToolResultMessage(
		toolCallId=finalized.toolCall.id,
		toolName=finalized.toolCall.name,
		content=finalized.result.content if finalized.result.content is not None else [],
		details=finalized.result.details,
		usage=finalized.result.usage,
		isError=finalized.isError,
		durationMs=finalized.durationMs,
		timestamp=now_ms(),
	)


async def _emit_tool_result_message(tool_result_message: ToolResultMessage, emit: AgentEventSink) -> None:
	await _emit(emit, AgentEvent(type="message_start", message=tool_result_message))
	await _emit(emit, AgentEvent(type="message_end", message=tool_result_message))