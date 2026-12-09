"""跨进程只把 content 交回去。工具抛错时，这里标成 isError。"""

import anyio
import mcp_types as types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server


def serve(name, tools):
    async def on_list_tools(_ctx, _params):
        return types.ListToolsResult(
            tools=[
                types.Tool(name=tool.name, description=tool.description, input_schema=tool.parameters)
                for tool in tools
            ]
        )

    async def on_call_tool(_ctx, params):
        tool = next((item for item in tools if item.name == params.name), None)
        arguments = params.arguments or {}
        if tool is None:
            return _error(f"没有这个工具：{params.name}")
        try:
            result = tool.execute(arguments)
        except Exception as error:
            return _error(str(error))
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=block["text"]) for block in result["content"]],
            is_error=False,
        )

    server = Server(name, on_list_tools=on_list_tools, on_call_tool=on_call_tool)

    async def run():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream, server.create_initialization_options())

    anyio.run(run)


def _error(message):
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=message)],
        is_error=True,
    )
