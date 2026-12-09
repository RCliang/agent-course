"""pi-agent-py: @earendil-works/pi-agent-core 核心循环的 Python 学习复刻。

pi_agent.ai           —— 薄 pi-ai 层（消息类型/事件流/transcript 回放/校验 + OpenAI 兼容 provider）
pi_agent.core         —— agent loop 与 Agent 类（对照 pi/packages/agent/src）
pi_agent.registration —— 工具定义与注册层（对照 coding-agent 的 ToolDefinition/registerTool/_setActiveTools）
"""

from .abort import AbortSignal
from .core import Agent, AgentInitialState, AgentOptions, AgentTool, AgentToolResult, set_default_stream_fn
from .registration import (
	ToolContext,
	ToolDefinition,
	ToolRegistry,
	apply_registry,
	define_tool,
	make_context_factory,
	wrap_tool_definition,
	wrap_tool_definitions,
)

__all__ = [
	"AbortSignal",
	"Agent",
	"AgentInitialState",
	"AgentOptions",
	"AgentTool",
	"AgentToolResult",
	"set_default_stream_fn",
	"ToolContext",
	"ToolDefinition",
	"ToolRegistry",
	"apply_registry",
	"define_tool",
	"make_context_factory",
	"wrap_tool_definition",
	"wrap_tool_definitions",
]