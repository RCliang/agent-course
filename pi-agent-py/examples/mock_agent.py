"""示例 1：mock provider 跑通完整 agent loop（无需 API key）。

验证点（对照 experiments/02-agent-loop.ts 的学习目标）:
1. 工具调用 → 工具结果 → 下一轮 LLM 的完整链路
2. AgentEvent 事件序列: agent_start → turn_start → message_* → tool_execution_* → turn_end → agent_end
3. steering: 工具执行期间排队的用户消息，在下一轮 LLM 调用前注入

运行: python examples/mock_agent.py   （在 pi-agent-py 目录下）
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from pi_agent import Agent, AgentInitialState, AgentOptions, AgentTool, AgentToolResult
from pi_agent.ai.event_stream import AssistantMessageEventStream, now_ms
from pi_agent.ai.types import (
	AssistantMessage,
	AssistantMessageEvent,
	Model,
	TextContent,
	ToolCall,
	Usage,
	UserMessage,
)

MOCK_MODEL = Model(id="mock-1", name="Mock", api="mock", provider="mock")


def mock_stream_fn(model, context, options=None) -> AssistantMessageEventStream:
	"""脚本化 StreamFn：第一轮发工具调用，第二轮发文本总结。"""
	stream = AssistantMessageEventStream()
	asyncio.get_running_loop().create_task(_respond(context, stream))
	return stream


async def _respond(context, stream: AssistantMessageEventStream) -> None:
	await asyncio.sleep(0.01)  # 模拟网络延迟
	partial = AssistantMessage(
		content=[], api="mock", provider="mock", model="mock-1",
		usage=Usage(), stopReason="pending", timestamp=now_ms(),
	)
	stream.push(AssistantMessageEvent(type="start", partial=partial))

	assistant_count = sum(1 for m in context.messages if getattr(m, "role", None) == "assistant")
	if assistant_count == 0:
		tc = ToolCall(id="call_1", name="get_weather", arguments={"city": "北京"})
		partial.content.append(tc)
		stream.push(AssistantMessageEvent(type="toolcall_start", contentIndex=0, partial=partial))
		stream.push(AssistantMessageEvent(type="toolcall_delta", contentIndex=0, delta=json.dumps(tc.arguments, ensure_ascii=False), partial=partial))
		stream.push(AssistantMessageEvent(type="toolcall_end", contentIndex=0, toolCall=tc, partial=partial))
		partial.stopReason = "toolUse"
		stream.push(AssistantMessageEvent(type="done", reason="toolUse", message=partial))
	else:
		text = "北京今天晴，25°C，适合出门。（mock 总结）"
		block = TextContent(text="")
		partial.content.append(block)
		stream.push(AssistantMessageEvent(type="text_start", contentIndex=0, partial=partial))
		for i in range(0, len(text), 6):
			chunk = text[i:i + 6]
			block.text += chunk
			stream.push(AssistantMessageEvent(type="text_delta", contentIndex=0, delta=chunk, partial=partial))
			await asyncio.sleep(0.005)
		stream.push(AssistantMessageEvent(type="text_end", contentIndex=0, content=block.text, partial=partial))
		partial.stopReason = "stop"
		stream.push(AssistantMessageEvent(type="done", reason="stop", message=partial))


async def get_weather(tool_call_id, params, signal, on_update):
	await asyncio.sleep(0.02)
	return AgentToolResult(
		content=[TextContent(text=f"{params['city']}：晴，25°C")],
		details={"city": params["city"], "temp": 25},
	)


weather_tool = AgentTool(
	name="get_weather",
	description="查询指定城市的当前天气",
	parameters={
		"type": "object",
		"properties": {"city": {"type": "string", "description": "城市名"}},
		"required": ["city"],
	},
	label="天气查询",
	execute=get_weather,
)


async def main() -> None:
	agent = Agent(AgentOptions(
		initialState=AgentInitialState(
			systemPrompt="你是一个 helpful 的助手。",
			model=MOCK_MODEL,
			tools=[weather_tool],
		),
		streamFn=mock_stream_fn,
	))

	steered = False

	async def on_event(event, signal):
		nonlocal steered
		if event.type == "message_update" and event.assistantMessageEvent.type == "text_delta":
			print(event.assistantMessageEvent.delta, end="", flush=True)
		elif event.type == "tool_execution_start":
			print(f"\n[事件] {event.type}: {event.toolName}({event.args})")
			if not steered:
				steered = True
				agent.steer(UserMessage(content="回答时顺便说一句你好。", timestamp=now_ms()))
				print("[steering] 已在工具执行期间排队一条用户消息")
		elif event.type in ("agent_start", "agent_end", "turn_start", "turn_end", "message_start", "message_end", "tool_execution_end"):
			detail = ""
			if event.type == "message_end":
				detail = f" role={event.message.role}"
			if event.type == "tool_execution_end":
				detail = f" {event.toolName} isError={event.isError} durationMs={event.durationMs}"
			print(f"[事件] {event.type}{detail}")

	agent.subscribe(on_event)
	await agent.prompt("北京天气怎么样？")

	print("\n\n=== 最终 transcript ===")
	for m in agent.state.messages:
		text = m.content if isinstance(m.content, str) else " | ".join(
			getattr(b, "text", None) or getattr(b, "name", "") for b in m.content
		)
		print(f"{m.role:>11}: {text}")

	roles = [m.role for m in agent.state.messages]
	assert roles == ["system", "user", "assistant", "toolResult", "user", "assistant"], roles
	assert not agent.state.isStreaming
	print("\n断言通过：system → user → assistant(toolCall) → toolResult → user(steering) → assistant(text)")


if __name__ == "__main__":
	asyncio.run(main())