"""工具占多少上下文：定义部分每轮都发，结果部分进了对话记录就一直在。

运行：python -m lesson.demo_context（需要 pi-agent-py 的依赖：openai、jsonschema）
"""

import asyncio

from lesson.aggregate import create_aggregate_tool
from lesson.big_export import ensure_export
from lesson.describe_schema import describe_schema_tool
from lesson.fixtures import NORMAL_ROWS, PERIOD, snapshot
from lesson.pi_bridge import apply_registry, chars, make_agent, make_registry, print_tool_events, tool_payload
from lesson.read_file import read_file_tool
from lesson.read_metric_spec import create_read_metric_spec_tool
from lesson.sample_rows import create_sample_rows_tool


def all_tools():
    data = snapshot(NORMAL_ROWS)
    return [
        read_file_tool,
        describe_schema_tool,
        create_read_metric_spec_tool(data),
        create_aggregate_tool(data),
        create_sample_rows_tool(data),
    ]


def show_definitions():
    print("\n## 一、工具定义有多大（模型每次请求都会收到这一份）")
    sizes = {}
    for tool in all_tools():
        sizes[tool.name] = chars(tool_payload(tool))
        print(f"{tool.name:<20}{sizes[tool.name]:>6} 字符")
    total = sum(sizes.values())
    average = total // len(sizes)
    print(f"{'合计':<20}{total:>6} 字符")
    print(f"平均一个 {average} 字符；照这个大小，50 个工具约 {average * 50} 字符")


def reporter(title):
    """按请求打印：第几次、声明了几个工具、定义多少字符、消息多少字符（比上一次多多少）。"""
    print(f"\n## {title}")
    previous = [None]

    def on_request(n, size):
        delta = "" if previous[0] is None else f"（比上次 {size['messageChars'] - previous[0]:+d}）"
        previous[0] = size["messageChars"]
        print(
            f"请求 {n}  工具定义 {len(size['tools'])} 个 {size['toolChars']} 字符"
            f" ｜ 消息 {size['messageChars']} 字符{delta}"
            f" ｜ 合计 {size['toolChars'] + size['messageChars']} 字符"
        )

    return on_request


WEEK = {
    "metric": "确认收入",
    "department": "全部",
    "timeRange": PERIOD,
    "metricId": "confirmed-revenue",
}


async def run(rules, prompts, title, quiet=False):
    """跑一段会话，返回每次请求的 request_size。quiet=True 时不打印，给别的脚本取数用。"""
    sizes = []
    report = (lambda n, size: None) if quiet else reporter(title)
    agent = make_agent(rules, lambda n, size: (report(n, size), sizes.append(size)))
    apply_registry(agent, make_registry(all_tools()))
    if not quiet:
        print_tool_events(agent, "size")
    for prompt in prompts:
        await agent.prompt(prompt)
    return sizes


async def collect():
    """三段会话每次请求的大小，不打印。Remotion 里画请求包用的就是这份数。"""
    export = ensure_export()
    read_export = [("read_file", {"path": export.name})]
    return {
        "small": await run({"读": [("read_file", {"path": "week.txt"})]}, ["读一下 week.txt"], "", quiet=True),
        "big": await run({"读": read_export}, ["读一下订单导出", "三个部门各多少"], "", quiet=True),
        "aggregate": await run({"汇总": [("aggregate", WEEK)]}, ["汇总一下本周确认收入"], "", quiet=True),
    }


def main():
    show_definitions()

    asyncio.run(run({"读": [("read_file", {"path": "week.txt"})]}, ["读一下 week.txt"], "二、读一个 64 字节的文件"))

    export = ensure_export()
    print(f"\n（{export.name}：{len(export.read_text(encoding='utf-8'))} 字符，2000 行）")
    asyncio.run(
        run(
            {"读": [("read_file", {"path": export.name})]},
            ["读一下订单导出", "三个部门各多少"],
            f"三、读 {export.name}，再追问一句",
        )
    )

    asyncio.run(run({"汇总": [("aggregate", WEEK)]}, ["汇总一下本周确认收入"], "四、同样的事交给 aggregate"))


if __name__ == "__main__":
    main()
