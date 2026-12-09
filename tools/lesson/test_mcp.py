import unittest

import anyio

from lesson.fixtures import PERIOD
from lesson.to_agent_tool import connect, to_agent_tools


async def run_remote(tool, arguments):
    try:
        result = await tool.execute(arguments)
    except Exception as error:
        return {"isError": True, "content": [{"type": "text", "text": str(error)}], "details": {}}
    return {"isError": False, **result}


class McpTests(unittest.TestCase):
    def test_two_servers_keep_the_same_contract(self):
        anyio.run(self._roundtrip)

    async def _roundtrip(self):
        async with connect("lesson.warehouse_server") as warehouse, connect("lesson.metrics_server") as metrics:
            warehouse_tools = await to_agent_tools("warehouse", warehouse)
            metric_tools = await to_agent_tools("metrics", metrics)
            self.assertEqual(
                [tool.name for tool in warehouse_tools],
                ["mcp__warehouse__describe_schema", "mcp__warehouse__aggregate", "mcp__warehouse__sample_rows"],
            )
            self.assertEqual([tool.name for tool in metric_tools], ["mcp__metrics__read_metric_spec"])

            aggregate = warehouse_tools[1]
            week = {
                "metric": "确认收入",
                "department": "全部",
                "timeRange": PERIOD,
                "metricId": "confirmed-revenue",
            }
            result = await run_remote(aggregate, week)
            self.assertFalse(result["isError"])
            self.assertIn('"total": "9000.00"', result["content"][0]["text"])
            self.assertEqual(result["details"], {"server": "warehouse", "tool": "aggregate"})

            draft = await run_remote(aggregate, {**week, "metricId": "confirmed-revenue-draft"})
            self.assertTrue(draft["isError"])
            self.assertIn("口径有两种解释", draft["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
