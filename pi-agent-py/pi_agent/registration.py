"""工具定义与注册层。对照源: pi/packages/coding-agent/src/core/

这条链在 TS 里横跨 coding-agent 的 extension API 与 AgentSession：
  定义 ToolDefinition (extensions/types.ts:600)
  → 注册 pi.registerTool (extensions/types.ts:1717) → AgentSession._toolDefinitions Map (agent-session.ts:512)
  → 激活 _setActiveTools (agent-session.ts:1618)
  → 包装 wrapToolDefinition (tools/tool-definition-wrapper.ts:27)  # ToolDefinition → core AgentTool，注入 ctx
  → 注入 agent.state.tools = declared (agent-session.ts:1714)
  → 向模型声明 declareToolChanges / toToolDeclaration  # 已在 core/agent_loop.py 移植

本模块把前 5 步补齐（最小核心字段），第 6 步复用 core。
省略: 渲染器 renderCall/renderResult、exposure、namespace、promptSnippet/promptGuidelines 等 TUI/编排字段。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Union

from .abort import AbortSignal
from .ai.types import AssistantMessage, TextContent, ToolCall, Usage
from .core.agent_loop import RunToolCallOptions, run_tool_call
from .core.types import (
	AgentContext,
	AgentTool,
	AgentToolCallOutcome,
	AgentToolResult,
	ToolExecutionMode,
)

# ToolDefinition.execute 比 core AgentTool.execute 多第 5 参 ctx（ExtensionToolContext）。
ToolDefinitionExecute = Callable[
	[str, Any, Union[AbortSignal, None], Any, Any],
	Awaitable[AgentToolResult],
]
ToolContextFactory = Callable[[str, Union[AbortSignal, None]], Any]


@dataclass
class ToolDefinition:
	"""对照 extensions/types.ts:600 ToolDefinition（最小核心字段）。"""

	name: str
	label: str
	description: str
	parameters: dict  # JSON Schema
	execute: ToolDefinitionExecute
	executionMode: ToolExecutionMode | None = None
	defaultActive: bool = True
	prepareArguments: Callable[[Any], Any] | None = None
	outputSchema: dict | None = None
	constrainedSampling: Any = None


def define_tool(tool: ToolDefinition) -> ToolDefinition:
	"""对照 extensions/types.ts:711 defineTool。TS 里是保类型推断的恒等函数；
	Python 无此需求，保留仅为 API 对称。"""
	return tool


@dataclass
class ToolContext:
	"""ExtensionToolContext 的最小替身。核心是 execute_tool：工具内调用其他工具，
	走与模型发起调用相同的 prepare/校验/钩子流程（core.run_tool_call）。"""

	execute_tool: Callable[..., Awaitable[AgentToolCallOutcome]]


class ToolRegistry:
	"""对照 AgentSession._toolDefinitions + _setActiveTools。注册表 + 激活子集。"""

	def __init__(self):
		self._definitions: dict[str, ToolDefinition] = {}
		self._active: list[str] = []

	def register_tool(self, definition: ToolDefinition) -> None:
		self._definitions[definition.name] = definition
		if definition.defaultActive and definition.name not in self._active:
			self._active.append(definition.name)

	def get(self, name: str) -> ToolDefinition | None:
		return self._definitions.get(name)

	def list_definitions(self) -> list[ToolDefinition]:
		return list(self._definitions.values())

	def set_active_tools(self, names: list[str]) -> None:
		# 只保留已注册的名字，去重且保持传入顺序（对照 _setActiveTools 的 loadout 语义）
		seen: set[str] = set()
		active: list[str] = []
		for name in names:
			if name in self._definitions and name not in seen:
				seen.add(name)
				active.append(name)
		self._active = active

	@property
	def active_names(self) -> list[str]:
		return list(self._active)

	def active_definitions(self) -> list[ToolDefinition]:
		return [self._definitions[n] for n in self._active]


def wrap_tool_definition(definition: ToolDefinition, ctx_factory: ToolContextFactory | None = None) -> AgentTool:
	"""对照 tools/tool-definition-wrapper.ts:27 wrapToolDefinition。
	ToolDefinition → core AgentTool：把 5 参 execute 收敛成 core 的 4 参，ctx 由 ctx_factory 注入。"""

	async def execute(toolCallId: str, params: Any, signal: AbortSignal | None, onUpdate: Any) -> AgentToolResult:
		ctx = ctx_factory(toolCallId, signal) if ctx_factory else None
		return await definition.execute(toolCallId, params, signal, onUpdate, ctx)

	return AgentTool(
		name=definition.name,
		label=definition.label,
		description=definition.description,
		parameters=definition.parameters,
		outputSchema=definition.outputSchema,
		constrainedSampling=definition.constrainedSampling,
		prepareArguments=definition.prepareArguments,
		executionMode=definition.executionMode,
		execute=execute,
	)


def wrap_tool_definitions(
	definitions: list[ToolDefinition], ctx_factory: ToolContextFactory | None = None
) -> list[AgentTool]:
	return [wrap_tool_definition(d, ctx_factory) for d in definitions]


def make_context_factory(agent: Any) -> ToolContextFactory:
	"""把 ctx 绑定到 agent，使 ToolContext.execute_tool 能用当前 transcript/工具集跑嵌套调用。
	对照 ExtensionToolContext.executeTool：嵌套调用 id 为 `<calling id>/<n>`，不进 transcript。"""

	def factory(toolCallId: str, signal: AbortSignal | None) -> ToolContext:
		counter = {"n": 0}

		async def execute_tool(name: str, args: dict, options: Any = None) -> AgentToolCallOutcome:
			counter["n"] += 1
			call = ToolCall(id=f"{toolCallId}/{counter['n']}", name=name, arguments=args)
			assistant_message = next(
				(m for m in reversed(agent.state.messages) if getattr(m, "role", None) == "assistant"),
				None,
			)
			if assistant_message is None:
				assistant_message = AssistantMessage(
					content=[TextContent(text="")], api="unknown", provider="unknown",
					model="unknown", usage=Usage(), stopReason="stop", timestamp=0,
				)
			run_options = RunToolCallOptions(
				tools=list(agent.state.tools),
				assistantMessage=assistant_message,
				context=AgentContext(messages=list(agent.state.messages), tools=list(agent.state.tools)),
				signal=signal,
				onUpdate=getattr(options, "onUpdate", None),
				beforeToolCall=getattr(agent, "beforeToolCall", None),
				afterToolCall=getattr(agent, "afterToolCall", None),
			)
			return await run_tool_call(call, run_options)

		return ToolContext(execute_tool=execute_tool)

	return factory


def apply_registry(agent: Any, registry: ToolRegistry, ctx_factory: ToolContextFactory | None = None) -> None:
	"""对照 agent-session.ts:1714 `agent.state.tools = declared`。
	激活子集 → 包装成 AgentTool → 写进 agent.state.tools。下一轮请求由 core 的
	declareToolChanges 自动把差集声明给模型。"""
	if ctx_factory is None:
		ctx_factory = make_context_factory(agent)
	agent.state.tools = wrap_tool_definitions(registry.active_definitions(), ctx_factory)