import asyncio
import tempfile
import unittest
from pathlib import Path

try:
    from lesson.big_export import ROWS, build
    from lesson.demo_context import WEEK, all_tools
    from lesson.pi_bridge import apply_registry, chars, make_agent, make_registry, newest_tool_change, tool_payload
    import lesson.read_file as read_file
except (ImportError, SyntaxError):  # 没装 pi-agent-py 的依赖，或 Python 版本低于 3.11 时整份跳过
    raise unittest.SkipTest("需要 Python 3.11+ 和 pi-agent-py 的依赖：openai、jsonschema")

SAMPLE = {"department": "全部", "timeRange": WEEK["timeRange"], "limit": 3}
ACTIVE = ["read_file", "read_metric_spec", "aggregate"]


def run_session(rules, prompts, tools, active=None):
    """跑一段会话，返回 (agent, 每次请求的 request_size)。"""
    sizes = []
    agent = make_agent(rules, lambda n, size: sizes.append(size))
    apply_registry(agent, make_registry(tools, active))
    for prompt in prompts:
        asyncio.run(agent.prompt(prompt))
    return agent, sizes


class PiBridgeTests(unittest.TestCase):
    def test_declaration_sizes_are_the_ones_read_in_the_episode(self):
        sizes = {tool.name: chars(tool_payload(tool)) for tool in all_tools()}
        self.assertEqual(
            sizes,
            {
                "read_file": 250,
                "describe_schema": 181,
                "read_metric_spec": 254,
                "aggregate": 719,
                "sample_rows": 618,
            },
        )
        self.assertEqual(sum(sizes.values()), 2022)
        self.assertEqual((sum(sizes.values()) // 5) * 50, 20200)

    def test_definitions_travel_with_every_request(self):
        _, sizes = run_session({"读": [("read_file", {"path": "week.txt"})]}, ["读一下 week.txt", "再读一次"], all_tools())
        self.assertEqual(len(sizes), 4)
        self.assertEqual({size["toolChars"] for size in sizes}, {2028})

    def test_an_inactive_tool_is_neither_declared_nor_callable(self):
        rules = {"抽": [("sample_rows", SAMPLE)], "汇总": [("aggregate", WEEK)]}
        agent, sizes = run_session(rules, ["抽三行明细给我看"], all_tools(), ACTIVE)
        self.assertEqual(sizes[0]["tools"], ACTIVE)
        self.assertEqual(sizes[0]["toolChars"], 1227)
        result = next(m for m in agent.state.messages if m.role == "toolResult")
        self.assertTrue(result.isError)
        self.assertEqual(result.content[0].text, "Tool sample_rows not found")

        registry = make_registry(all_tools(), ACTIVE)
        registry.set_active_tools([*ACTIVE, "sample_rows"])
        self.assertEqual(registry.active_names, [*ACTIVE, "sample_rows"])
        self.assertEqual(chars(tool_payload(registry.get("sample_rows"))), 618)

    def test_a_big_tool_result_stays_in_every_later_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            export = Path(tmp) / "orders-2026-10.csv"
            export.write_text(build(), encoding="utf-8")
            self.assertEqual(len(build()), 66970)
            self.assertEqual(build().count("\n"), ROWS + 1)
            original = read_file.NOTES_DIR
            read_file.NOTES_DIR = Path(tmp)
            try:
                rules = {"读": [("read_file", {"path": export.name})]}
                _, sizes = run_session(rules, ["读一下订单导出", "三个部门各多少"], all_tools())
            finally:
                read_file.NOTES_DIR = original
        self.assertLess(sizes[0]["messageChars"], 200)
        self.assertGreater(sizes[1]["messageChars"], 69000)
        self.assertLess(sizes[2]["messageChars"] - sizes[1]["messageChars"], 500)

    def test_activating_and_removing_a_tool_is_written_into_the_transcript(self):
        rules = {"抽": [("sample_rows", SAMPLE)], "汇总": [("aggregate", WEEK)]}
        agent, _ = run_session(rules, ["抽三行明细给我看"], all_tools(), ACTIVE)
        # 第一轮请求前，初始激活的三个工具作为一条 toolsAdded 写进对话记录
        self.assertEqual(newest_tool_change(agent), (ACTIVE, []))

        apply_registry(agent, make_registry(all_tools(), [*ACTIVE, "sample_rows"]))
        asyncio.run(agent.prompt("抽三行明细给我看"))
        self.assertEqual(newest_tool_change(agent), (["sample_rows"], []))

        apply_registry(agent, make_registry(all_tools(), ACTIVE))
        asyncio.run(agent.prompt("汇总一下本周确认收入"))
        self.assertEqual(newest_tool_change(agent), ([], ["sample_rows"]))


if __name__ == "__main__":
    unittest.main()
