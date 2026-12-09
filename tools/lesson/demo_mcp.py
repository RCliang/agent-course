import json

import anyio

from lesson.fixtures import PERIOD
from lesson.to_agent_tool import connect, to_agent_tools
from lesson.tool import text_of


async def run_remote(tool, arguments):
    try:
        result = await tool.execute(arguments)
    except Exception as error:
        return {"isError": True, "content": [{"type": "text", "text": str(error)}], "details": {}}
    return {"isError": False, **result}


def show(title, result):
    print(f"\n## {title}")
    print("isError: true" if result["isError"] else "isError: false")
    print(text_of(result))
    if not result["isError"] and result["details"]:
        print("details:")
        print(json.dumps(result["details"], ensure_ascii=False, indent=2))


async def main():
    async with connect("lesson.warehouse_server") as warehouse, connect("lesson.metrics_server") as metrics:
        tools = [
            *(await to_agent_tools("warehouse", warehouse)),
            *(await to_agent_tools("metrics", metrics)),
        ]
        print("\n".join(tool.name for tool in tools))
        aggregate = next(tool for tool in tools if tool.name == "mcp__warehouse__aggregate")
        read_spec = next(tool for tool in tools if tool.name == "mcp__metrics__read_metric_spec")
        week = {
            "metric": "确认收入",
            "department": "全部",
            "timeRange": PERIOD,
            "metricId": "confirmed-revenue",
        }
        show("metrics · read_metric_spec", await run_remote(read_spec, {"metricId": "confirmed-revenue"}))
        show("warehouse · aggregate", await run_remote(aggregate, week))
        show(
            "warehouse · aggregate · 口径草稿",
            await run_remote(aggregate, {**week, "metricId": "confirmed-revenue-draft"}),
        )


if __name__ == "__main__":
    anyio.run(main)
