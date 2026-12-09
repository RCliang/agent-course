"""示例 2：真实模型跑通 agent loop（OpenAI 兼容端点）。

API key 读取 ~/.pi/agent/auth.json（与 TS 实验共用同一份凭据）。
工具: get_current_time + add，验证模型自主决定调用工具 → 拿结果 → 总结。

运行: python examples/real_agent.py [zai|gateway]   （在 pi-agent-py 目录下）
- zai:     zai-coding-cn/glm-4.7（coding 套餐，注意 5 小时配额）
- gateway: vercel-ai-gateway 转发的 zai/glm-4.6（默认）
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")

from pi_agent import Agent, AgentInitialState, AgentOptions, AgentTool, AgentToolResult
from pi_agent.ai.providers import stream_openai_completions
from pi_agent.ai.types import Model, TextContent

PROVIDERS = {
	"zai": (
		Model(
			id="glm-4.7", name="GLM-4.7", api="openai-completions", provider="zai-coding-cn",
			baseUrl="https://open.bigmodel.cn/api/coding/paas/v4",
			reasoning=True, contextWindow=200000, maxTokens=128000,
		),
		"zai-coding-cn",
	),
	"gateway": (
		Model(
			id="zai/glm-4.6", name="GLM-4.6 (Vercel Gateway)", api="openai-completions",
			provider="vercel-ai-gateway", baseUrl="https://ai-gateway.vercel.sh/v1",
			reasoning=True, contextWindow=200000, maxTokens=128000,
		),
		"vercel-ai-gateway",
	),
}


async def get_current_time(tool_call_id, params, signal, on_update):
	now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
	return AgentToolResult(content=[TextContent(text=now)], details={"iso": now})


async def add(tool_call_id, params, signal, on_update):
	result = params["a"] + params["b"]
	return AgentToolResult(content=[TextContent(text=str(result))], details={"result": result})


TOOLS = [
	AgentTool(
		name="get_current_time",
		description="获取当前日期和时间",
		parameters={"type": "object", "properties": {}},
		label="当前时间",
		execute=get_current_time,
	),
	AgentTool(
		name="add",
		description="计算两个数的和",
		parameters={
			"type": "object",
			"properties": {"a": {"type": "number"}, "b": {"type": "number"}},
			"required": ["a", "b"],
		},
		label="加法",
		execute=add,
	),
]


def load_api_key(auth_name: str) -> str:
	auth_path = Path.home() / ".pi" / "agent" / "auth.json"
	auth = json.loads(auth_path.read_text(encoding="utf-8"))
	key = auth.get(auth_name, {}).get("key")
	if not key:
		raise SystemExit(f"未在 {auth_path} 找到 {auth_name} 的 key")
	return key


async def main() -> None:
	choice = sys.argv[1] if len(sys.argv) > 1 else "gateway"
	if choice not in PROVIDERS:
		raise SystemExit(f"用法: python examples/real_agent.py [{'|'.join(PROVIDERS)}]")
	model, auth_name = PROVIDERS[choice]
	api_key = load_api_key(auth_name)
	print(f"[provider] {model.provider}/{model.id}")

	agent = Agent(AgentOptions(
		initialState=AgentInitialState(
			systemPrompt="你是一个简洁的助手。需要实时信息或精确计算时必须使用工具。",
			model=model,
			tools=TOOLS,
		),
		streamFn=stream_openai_completions,
		getApiKey=lambda provider: api_key,
	))

	async def on_event(event, signal):
		if event.type == "message_update":
			sub = event.assistantMessageEvent
			if sub.type == "text_delta":
				print(sub.delta, end="", flush=True)
			elif sub.type == "thinking_delta":
				pass  # 思考流不打印，保持输出干净
		elif event.type == "tool_execution_start":
			print(f"\n[工具] {event.toolName}({json.dumps(event.args, ensure_ascii=False)})")
		elif event.type == "tool_execution_end":
			text = " ".join(b.text for b in event.result.content if b.type == "text")
			print(f"[工具结果] {text}  (isError={event.isError}, {event.durationMs}ms)")
		elif event.type == "turn_end":
			usage = event.message.usage
			print(f"\n[turn 结束] stopReason={event.message.stopReason} tokens={usage.input}+{usage.output}")

	agent.subscribe(on_event)
	await agent.prompt("现在几点了？另外帮我算一下 17 加 25 等于多少。")

	print("\n\n=== transcript 角色序列 ===")
	print(" → ".join(m.role for m in agent.state.messages))
	assert any(m.role == "toolResult" for m in agent.state.messages), "模型没有调用工具"
	assert agent.state.messages[-1].role == "assistant"
	assert agent.state.messages[-1].stopReason == "stop"
	print("断言通过：真实模型完成了 工具调用 → 结果 → 总结 的闭环")


if __name__ == "__main__":
	asyncio.run(main())