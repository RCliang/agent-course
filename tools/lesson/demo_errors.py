"""几种失败的工具调用，看它们交回给模型的时候长什么样：都是 isError=True，后面跟着一段说明。

运行：python -m lesson.demo_errors（需要 pi-agent-py 的依赖：openai、jsonschema）
"""

import asyncio
import json

from lesson.pi_bridge import apply_registry, make_agent, make_registry
from lesson.read_file import read_file_tool

from pi_agent.ai.types import AssistantMessage, TextContent, ToolCall, Usage
from pi_agent.core.agent_loop import RunToolCallOptions, run_tool_call
from pi_agent.core.types import AgentContext

CASES = [
    ("文件不存在", "read_file", {"path": "missing.txt"}),
    ("路径越界", "read_file", {"path": "../README.md"}),
    ("类型不对", "read_file", {"path": 123}),
    ("缺必填参数", "read_file", {}),
    ("多传了字段", "read_file", {"path": "week.txt", "extra": 1}),
    ("工具没注册", "no_such_tool", {}),
]


async def main():
    agent = make_agent({}, lambda n, size: None)
    apply_registry(agent, make_registry([read_file_tool]))
    # run_tool_call 需要一条所属的 assistant 消息和一份上下文，这里给个空的
    blank = AssistantMessage(
        content=[TextContent(text="")], api="mock", provider="mock", model="mock-1",
        usage=Usage(), stopReason="stop", timestamp=0,
    )
    for title, name, arguments in CASES:
        outcome = await run_tool_call(
            ToolCall(id="call_1", name=name, arguments=arguments),
            RunToolCallOptions(
                tools=list(agent.state.tools),
                assistantMessage=blank,
                context=AgentContext(messages=list(agent.state.messages), tools=list(agent.state.tools)),
            ),
        )
        body = "\n".join(block.text for block in outcome.result.content if block.type == "text")
        print(f"\n## {title}：{name}({json.dumps(arguments, ensure_ascii=False)})")
        print(f"isError: {str(outcome.isError).lower()}")
        print(body.split("\n\n")[0])


if __name__ == "__main__":
    asyncio.run(main())
