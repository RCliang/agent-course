"""延迟加载：工具都注册，但只把用得上的几个声明给模型，用到再加。

运行：python -m lesson.demo_lazy_load（需要 pi-agent-py 的依赖：openai、jsonschema）
"""

import asyncio

from lesson.demo_context import WEEK, all_tools
from lesson.pi_bridge import apply_registry, make_agent, make_registry, newest_tool_change, print_tool_events

ACTIVE = ["read_file", "read_metric_spec", "aggregate"]
SAMPLE = {"department": "全部", "timeRange": WEEK["timeRange"], "limit": 3}
ASK_SAMPLE = "抽三行明细给我看"
ASK_TOTAL = "汇总一下本周确认收入"
RULES = {"抽": [("sample_rows", SAMPLE)], "汇总": [("aggregate", WEEK)]}


def show_newest_change(agent, step):
    added, removed = newest_tool_change(agent)
    print(f"  [{step}] 对话记录里最新的工具增减：toolsAdded={added} toolsRemoved={removed}")


async def main():
    print("## 注册 5 个，只激活 3 个")
    registry = make_registry(all_tools(), ACTIVE)
    print(f"  激活：{registry.active_names}")

    def on_request(n, size):
        print(f"请求 {n}  工具定义 {len(size['tools'])} 个 {size['toolChars']} 字符  {size['tools']}")

    agent = make_agent(RULES, on_request)
    apply_registry(agent, registry)
    print_tool_events(agent)

    print("\n## 用户要抽样，但 sample_rows 还没加载，模型硬调")
    await agent.prompt(ASK_SAMPLE)

    print("\n## 程序把 sample_rows 加进来")
    registry.set_active_tools([*ACTIVE, "sample_rows"])
    apply_registry(agent, registry)
    print(f"  激活：{registry.active_names}")
    await agent.prompt(ASK_SAMPLE)
    show_newest_change(agent, "加")

    print("\n## 用完了，拿回去")
    registry.set_active_tools(ACTIVE)
    apply_registry(agent, registry)
    print(f"  激活：{registry.active_names}")
    await agent.prompt(ASK_TOTAL)
    show_newest_change(agent, "减")


async def collect():
    """和 main() 同样的四步，每次请求的大小，不打印。Remotion 里画请求包用的就是这份数。"""
    sizes = []
    registry = make_registry(all_tools(), ACTIVE)
    agent = make_agent(RULES, lambda n, size: sizes.append(size))
    apply_registry(agent, registry)
    await agent.prompt(ASK_SAMPLE)
    registry.set_active_tools([*ACTIVE, "sample_rows"])
    apply_registry(agent, registry)
    await agent.prompt(ASK_SAMPLE)
    registry.set_active_tools(ACTIVE)
    apply_registry(agent, registry)
    await agent.prompt(ASK_TOTAL)
    return sizes


if __name__ == "__main__":
    asyncio.run(main())
