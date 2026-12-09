"""示例 3：工具定义与注册全链路（mock provider，无需 API key）。

对照 TS 注册链（coding-agent）:
  defineTool → pi.registerTool → _toolDefinitions → _setActiveTools
  → wrapToolDefinition(ctx 注入) → agent.state.tools → declareToolChanges

验证点:
1. defaultActive=False 的工具注册后不进激活集，不会声明给模型
2. set_active_tools 决定最终声明的子集（顺序、去重、过滤未注册名）
3. 5 参 execute(…, ctx) 被 wrap 成 4 参 AgentTool，ctx 由工厂按次注入
4. ctx.execute_tool 嵌套调用另一个工具：走 run_tool_call 完整 prepare/校验/钩子，
   嵌套调用 id 为 `<父调用id>/<n>`，且嵌套结果不进 transcript
5. 创建后挂载工具 → declareToolChanges 在 transcript 补一条 toolsAdded system 消息

运行: python examples/registration_agent.py   （在 pi-agent-py 目录下）
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from pi_agent import (
	Agent,
	AgentInitialState,
	AgentOptions,
	AgentToolResult,
	ToolDefinition,
	ToolRegistry,
	apply_registry,
	define_tool,
	make_context_factory,
)
from pi_agent.ai.event_stream import AssistantMessageEventStream, now_ms
from pi_agent.ai.types import (
	AssistantMessage,
	AssistantMessageEvent,
	Model,
	TextContent,
	ToolCall,
	Usage,
)

MOCK_MODEL = Model(id="mock-1", name="Mock", api="mock", provider="mock")


def mock_stream_fn(model, context, options=None) -> AssistantMessageEventStream:
	stream = AssistantMessageEventStream()
	asyncio.get_running_loop().create_task(_respond(context, stream))
	return stream


async def _respond(context, stream: AssistantMessageEventStream) -> None:
	await asyncio.sleep(0.01)
	partial = AssistantMessage(
		content=[], api="mock", provider="mock", model="mock-1",
		usage=Usage(), stopReason="pending", timestamp=now_ms(),
	)
	stream.push(AssistantMessageEvent(type="start", partial=partial))

	assistant_count = sum(1 for m in context.messages if getattr(m, "role", None) == "assistant")
	if assistant_count == 0:
		tc = ToolCall(id="call_1", name="weather_report", arguments={"city": "北京"})
		partial.content.append(tc)
		stream.push(AssistantMessageEvent(type="toolcall_start", contentIndex=0, partial=partial))
		stream.push(AssistantMessageEvent(type="toolcall_delta", contentIndex=0, delta=json.dumps(tc.arguments, ensure_ascii=False), partial=partial))
		stream.push(AssistantMessageEvent(type="toolcall_end", contentIndex=0, toolCall=tc, partial=partial))
		partial.stopReason = "toolUse"
		stream.push(AssistantMessageEvent(type="done", reason="toolUse", message=partial))
	else:
		text = "已生成北京天气报告。（mock 总结）"
		block = TextContent(text=text)
		partial.content.append(block)
		stream.push(AssistantMessageEvent(type="text_start", contentIndex=0, partial=partial))
		stream.push(AssistantMessageEvent(type="text_delta", contentIndex=0, delta=text, partial=partial))
		stream.push(AssistantMessageEvent(type="text_end", contentIndex=0, content=text, partial=partial))
		partial.stopReason = "stop"
		stream.push(AssistantMessageEvent(type="done", reason="stop", message=partial))


# === 1. defineTool：5 参 execute，最后一个参数是 ctx ===

nested_seen: dict = {}


async def get_weather(tool_call_id, params, signal, on_update, ctx):
	await asyncio.sleep(0.01)
	return AgentToolResult(content=[TextContent(text=f"{params['city']}：晴，25°C")])


async def weather_report(tool_call_id, params, signal, on_update, ctx):
	# 嵌套调用：走 run_tool_call（校验/钩子齐全），id 应为 call_1/1
	outcome = await ctx.execute_tool("get_weather", {"city": params["city"]})
	nested_seen["id"] = outcome.toolCall.id
	nested_seen["isError"] = outcome.isError
	nested_text = outcome.result.content[0].text
	return AgentToolResult(content=[TextContent(text=f"天气报告 → {nested_text}")])


async def secret_tool(tool_call_id, params, signal, on_update, ctx):
	return AgentToolResult(content=[TextContent(text="不该被调用")])


weather_def = define_tool(ToolDefinition(
	name="get_weather", label="天气查询", description="查询城市天气",
	parameters={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
	execute=get_weather,
))
report_def = define_tool(ToolDefinition(
	name="weather_report", label="天气报告", description="嵌套调用 get_weather 生成报告",
	parameters={"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]},
	execute=weather_report,
))
secret_def = define_tool(ToolDefinition(
	name="secret_tool", label="隐藏工具", description="defaultActive=False，不应声明给模型",
	parameters={"type": "object", "properties": {}},
	execute=secret_tool, defaultActive=False,
))


async def main() -> None:
	# === 2. registerTool：defaultActive 决定是否自动进激活集 ===
	registry = ToolRegistry()
	registry.register_tool(weather_def)
	registry.register_tool(report_def)
	registry.register_tool(secret_def)
	assert registry.active_names == ["get_weather", "weather_report"], registry.active_names
	print(f"[注册] 激活集（secret_tool 因 defaultActive=False 不在内）: {registry.active_names}")

	# === 3. _setActiveTools：顺序、去重、过滤未注册名 ===
	registry.set_active_tools(["weather_report", "get_weather", "weather_report", "ghost_tool"])
	assert registry.active_names == ["weather_report", "get_weather"], registry.active_names
	print(f"[激活] set_active_tools 后: {registry.active_names}")

	# === 4+5. wrapToolDefinition + ctx 注入 → agent.state.tools ===
	agent = Agent(AgentOptions(
		initialState=AgentInitialState(systemPrompt="你是一个 helpful 的助手。", model=MOCK_MODEL),
		streamFn=mock_stream_fn,
	))
	apply_registry(agent, registry, make_context_factory(agent))
	declared = [t.name for t in agent.state.tools]
	assert declared == ["weather_report", "get_weather"], declared
	assert all(t.execute is not None for t in agent.state.tools)
	print(f"[声明] agent.state.tools: {declared}")

	async def on_event(event, signal):
		if event.type == "tool_execution_start":
			print(f"[事件] tool_execution_start: {event.toolName}({event.args})")
		elif event.type == "tool_execution_end":
			print(f"[事件] tool_execution_end: {event.toolName} isError={event.isError}")

	agent.subscribe(on_event)
	await agent.prompt("给我一份北京天气报告")

	# === 6. 验证嵌套调用与 transcript ===
	assert nested_seen.get("id") == "call_1/1", nested_seen
	assert nested_seen.get("isError") is False, nested_seen
	print(f"[嵌套] ctx.execute_tool 调用 id={nested_seen['id']}（父 id call_1 + /1）")

	roles = [m.role for m in agent.state.messages]
	# 两条 system：初始 prompt + declareToolChanges 补的工具增量声明（创建后才挂载工具 → toolsAdded）
	assert roles == ["system", "system", "user", "assistant", "toolResult", "assistant"], roles
	tool_change_msg = agent.state.messages[1]
	assert [t.name for t in tool_change_msg.toolsAdded] == ["weather_report", "get_weather"]
	print(f"[声明增量] 第二条 system 消息 toolsAdded={[t.name for t in tool_change_msg.toolsAdded]}")
	tool_result = next(m for m in agent.state.messages if m.role == "toolResult")
	assert tool_result.toolName == "weather_report"
	assert "晴，25°C" in tool_result.content[0].text
	print(f"[transcript] {roles}（嵌套调用的结果不进 transcript，只有外层 weather_report 的 toolResult）")
	print("\n断言全部通过：定义 → 注册 → 激活 → 包装注入 → 声明 → 嵌套执行 全链路 OK")


if __name__ == "__main__":
	asyncio.run(main())