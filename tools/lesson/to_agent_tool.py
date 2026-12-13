"""MCP 工具收成同一份工具契约。名字带上服务，执行仍走原来的工具。"""

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters, stdio_client

from lesson.tool import Tool

ROOT = Path(__file__).resolve().parent.parent


@asynccontextmanager
async def connect(module):
    params = StdioServerParameters(command=sys.executable, args=["-m", module], cwd=ROOT)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


async def to_agent_tools(server_name, session):
    listed = await session.list_tools()
    tools = []
    for remote in listed.tools:
        tools.append(_wrap(server_name, session, remote))
    return tools


def _wrap(server_name, session, remote):
    async def execute(arguments):
        result = await session.call_tool(remote.name, arguments=arguments)
        text = "\n".join(block.text for block in result.content if getattr(block, "type", None) == "text")
        if getattr(result, "isError", getattr(result, "is_error", False)):
            raise RuntimeError(text)
        return {
            "content": [{"type": "text", "text": text}],
            "details": {"server": server_name, "tool": remote.name},
        }

    return Tool(
        name=f"mcp__{server_name}__{remote.name}",
        label=f"{server_name}/{remote.name}",
        description=remote.description or "",
        parameters=getattr(remote, "inputSchema", None) or getattr(remote, "input_schema", {}),
        execute=execute,
    )
