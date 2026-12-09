"""把 lesson 的工具接到 pi-agent-py 上，顺带量一量每次请求有多大。"""

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT.parent / "pi-agent-py"))

from pi_agent import (
    Agent,
    AgentInitialState,
    AgentOptions,
    AgentToolResult,
    ToolDefinition,
    ToolRegistry,
    apply_registry,
)
from pi_agent.ai.event_stream import AssistantMessageEventStream, now_ms
from pi_agent.ai.providers.openai_completions import _to_openai_messages
from pi_agent.ai.transcript import get_current_tools
from pi_agent.ai.types import AssistantMessage, AssistantMessageEvent, Model, TextContent, ToolCall, Usage

from lesson.tool import text_of

MOCK_MODEL = Model(id="mock-1", name="Mock", api="mock", provider="mock")
PROMPT = "只依据工具返回的数字回答。"


def to_definition(tool, default_active=True):
    """lesson.tool.Tool → pi 的 ToolDefinition。工具里抛的错不在这里接，留给 pi 的运行时标成 isError。"""

    async def execute(tool_call_id, params, signal, on_update, ctx):
        result = tool.execute(params)
        return AgentToolResult(content=[TextContent(text=text_of(result))], details=result["details"])

    return ToolDefinition(
        name=tool.name,
        label=tool.label,
        description=tool.description,
        parameters=tool.parameters,
        execute=execute,
        defaultActive=default_active,
    )


def make_registry(tools, active=None):
    """全部注册进 pi 的注册表。active 是一开始就声明给模型的那几个，None 表示全要。"""
    registry = ToolRegistry()
    for tool in tools:
        default_active = active is None or tool.name in active
        registry.register_tool(to_definition(tool, default_active))
    return registry


def tool_payload(tool):
    """模型收到的工具定义。形状和 openai_completions.py 组请求时一样，只有名字、说明、参数。"""
    return {
        "type": "function",
        "function": {"name": tool.name, "description": tool.description, "parameters": tool.parameters},
    }


def chars(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def request_size(context):
    """一次请求里各部分的字符数。消息部分走 provider 真正的组装函数，不是另写一份。
    parts 是逐条消息的字符数，画请求包示意图的时候用。"""
    system_prompt, messages = _to_openai_messages(context)
    if system_prompt:
        messages = [{"role": "system", "content": system_prompt}, *messages]
    tools = get_current_tools(context.messages)
    return {
        "tools": [tool.name for tool in tools],
        "toolChars": chars([tool_payload(tool) for tool in tools]),
        "messageChars": chars(messages),
        "parts": [{"role": message["role"], "chars": chars(message)} for message in messages],
    }


def make_agent(rules, on_request):
    """建一个 agent，模型是写死剧本的假模型。"""
    counter = {"n": 0}

    def stream_fn(model, context, options=None):
        stream = AssistantMessageEventStream()
        asyncio.get_running_loop().create_task(respond(context, stream))
        return stream

    async def respond(context, stream):
        await asyncio.sleep(0.01)
        counter["n"] += 1
        on_request(counter["n"], request_size(context))

        # 用户的话里带哪个关键词，就调对应的那几个工具；都没命中就只回一句
        calls = []
        last = context.messages[-1]
        if getattr(last, "role", None) == "user":
            said = last.content if isinstance(last.content, str) else "".join(getattr(b, "text", "") for b in last.content)
            for keyword, planned in rules.items():
                if keyword in said:
                    calls = planned
                    break

        partial = AssistantMessage(
            content=[], api="mock", provider="mock", model="mock-1",
            usage=Usage(), stopReason="pending", timestamp=now_ms(),
        )
        stream.push(AssistantMessageEvent(type="start", partial=partial))
        if calls:
            for index, (name, arguments) in enumerate(calls):
                call = ToolCall(id=f"call_{counter['n']}_{index}", name=name, arguments=arguments)
                partial.content.append(call)
                stream.push(AssistantMessageEvent(type="toolcall_start", contentIndex=index, partial=partial))
                stream.push(AssistantMessageEvent(type="toolcall_end", contentIndex=index, toolCall=call, partial=partial))
            partial.stopReason = "toolUse"
            stream.push(AssistantMessageEvent(type="done", reason="toolUse", message=partial))
            return

        text = "收到。"
        block = TextContent(text=text)
        partial.content.append(block)
        stream.push(AssistantMessageEvent(type="text_start", contentIndex=0, partial=partial))
        stream.push(AssistantMessageEvent(type="text_end", contentIndex=0, content=text, partial=partial))
        partial.stopReason = "stop"
        stream.push(AssistantMessageEvent(type="done", reason="stop", message=partial))

    return Agent(AgentOptions(
        initialState=AgentInitialState(systemPrompt=PROMPT, model=MOCK_MODEL),
        streamFn=stream_fn,
    ))


def print_tool_events(agent, mode="head"):
    """每次工具调用结束时打印一行。mode="size" 打印正文字符数（details 另算），mode="head" 打印正文开头。"""

    async def on_event(event, signal):
        if event.type != "tool_execution_end":
            return
        body = "\n".join(block.text for block in event.result.content if block.type == "text")
        note = f"正文 {len(body)} 字符" if mode == "size" else " ".join(" ".join(body.splitlines()[:2]).split())
        print(f"  [工具] {event.toolName}  isError={event.isError}  {note}")
        if mode == "size" and event.result.details:
            print(f"         details 另有 {chars(event.result.details)} 字符，不发给模型")

    agent.subscribe(on_event)


def newest_tool_change(agent):
    """对话记录里最新一条带工具增减的 system 消息：(加进来的, 拿掉的)。没有就返回 None。"""
    newest = None
    for message in agent.state.messages:
        if getattr(message, "role", None) != "system":
            continue
        added = [tool.name for tool in message.toolsAdded or []]
        removed = [ref.name for ref in message.toolsRemoved or []]
        if added or removed:
            newest = (added, removed)
    return newest
