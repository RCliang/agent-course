"""用 FastMCP 暴露业务工具：跨进程只传 content，工具抛错自动标成 isError。"""

import inspect
from typing import Any

from mcp.server.fastmcp import FastMCP

from lesson.tool import text_of


def serve(name, tools, transport="stdio"):
    mcp = FastMCP(name)

    for tool in tools:
        _register(mcp, tool)

    mcp.run(transport=transport)


def _register(mcp, tool):
    props = tool.parameters.get("properties", {})
    required = set(tool.parameters.get("required", ()))

    def handler(**arguments):
        # 跨进程只返回给模型看的 content 文本，details 不跨进程；
        # 工具抛错时，FastMCP 会自动捕获并标成 isError=True 返回协议层。
        result = tool.execute(arguments)
        return text_of(result)

    handler.__signature__ = inspect.Signature(
        [
            inspect.Parameter(
                key,
                inspect.Parameter.KEYWORD_ONLY,
                default=inspect.Parameter.empty if key in required else None,
                annotation=Any,
            )
            for key in props
        ]
    )
    mcp.add_tool(handler, name=tool.name, description=tool.description)
    mcp._tool_manager._tools[tool.name].parameters = tool.parameters
