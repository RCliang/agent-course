import json
import unittest
from pathlib import Path

from lesson.aggregate import create_aggregate_tool
from lesson.describe_schema import describe_schema_tool
from lesson.fixtures import (
    NORMAL_ROWS,
    PERIOD,
    conflict_rows,
    missing_rows,
    snapshot,
    unexplained_rows,
)
from lesson.read_file import read_file_tool
from lesson.read_metric_spec import create_read_metric_spec_tool
from lesson.sample_rows import create_sample_rows_tool
from lesson.tool import run_tool, text_of

ROOT = Path(__file__).resolve().parent.parent
WEEK = {
    "metric": "确认收入",
    "department": "全部",
    "timeRange": PERIOD,
    "metricId": "confirmed-revenue",
}


class LessonTests(unittest.TestCase):
    def test_read_file_returns_the_note_and_reports_a_missing_file(self):
        found = run_tool(read_file_tool, {"path": "week.txt"})
        self.assertFalse(found["isError"])
        self.assertIn("口径说明", text_of(found))
        self.assertEqual(found["details"], {"path": "week.txt", "bytes": len(text_of(found).encode("utf-8"))})

        missing = run_tool(read_file_tool, {"path": "missing.txt"})
        self.assertTrue(missing["isError"])
        self.assertEqual(text_of(missing), "File not found: missing.txt")

        escaped = run_tool(read_file_tool, {"path": "../README.md"})
        self.assertTrue(escaped["isError"])
        self.assertEqual(text_of(escaped), "File not found: ../README.md")

    def test_describe_schema_lists_fields_and_does_not_calculate(self):
        body = json.loads(text_of(run_tool(describe_schema_tool, {})))
        self.assertEqual(
            [field["name"] for field in body["tables"][0]["fields"]],
            ["订单编号", "部门", "日期", "科目", "金额"],
        )
        self.assertNotIn("total", body)

    def test_read_metric_spec_returns_id_version_and_both_draft_interpretations(self):
        tool = create_read_metric_spec_tool(snapshot(NORMAL_ROWS))
        clear = json.loads(text_of(run_tool(tool, {"metricId": "confirmed-revenue"})))
        self.assertEqual(clear["metricId"], "confirmed-revenue")
        self.assertEqual(clear["version"], "v3")
        self.assertIsNone(clear["interpretations"])

        draft = json.loads(text_of(run_tool(tool, {"metricId": "confirmed-revenue-draft"})))
        self.assertEqual(draft["interpretations"], ["退款从确认收入中扣除", "退款单独列出，不从确认收入扣除"])

    def test_aggregate_keeps_9000_after_dropping_duplicates(self):
        before = json.dumps(NORMAL_ROWS, ensure_ascii=False)
        result = run_tool(create_aggregate_tool(snapshot(NORMAL_ROWS)), WEEK)
        self.assertFalse(result["isError"])
        self.assertEqual(
            json.loads(text_of(result)),
            {
                "total": "9000.00",
                "groups": {"一部": "3000.00", "二部": "4000.00", "三部": "2000.00"},
                "coveredRowCount": 7,
                "metricVersion": "v3",
            },
        )
        self.assertEqual(
            result["details"],
            {"metricId": "confirmed-revenue", "removedDuplicateOrderIds": ["A103", "B202"], "timeRange": PERIOD},
        )
        self.assertEqual(json.dumps(NORMAL_ROWS, ensure_ascii=False), before)

    def test_aggregate_failures_do_not_publish_a_total(self):
        cases = [
            ("科目冲突", conflict_rows(NORMAL_ROWS), WEEK, "科目冲突：订单 B202"),
            ("缺行", missing_rows(NORMAL_ROWS), WEEK, "缺行：三部"),
            ("差额对不上", unexplained_rows(NORMAL_ROWS), WEEK, "差额对不上：二部 算出 4100.00，口径核对值是 4000.00"),
            (
                "口径有两种解释",
                NORMAL_ROWS,
                {**WEEK, "metricId": "confirmed-revenue-draft"},
                "口径有两种解释：退款从确认收入中扣除；退款单独列出，不从确认收入扣除",
            ),
        ]
        for title, rows, arguments, expected in cases:
            text = text_of(run_tool(create_aggregate_tool(snapshot(rows)), arguments))
            self.assertIn(expected, text, title)
            self.assertNotIn("9000.00", text, title)
            self.assertNotIn('"total"', text, title)

    def test_sample_rows_labels_itself_as_a_sample(self):
        result = run_tool(
            create_sample_rows_tool(snapshot(NORMAL_ROWS)),
            {"department": "全部", "timeRange": PERIOD, "limit": 2},
        )
        body = json.loads(text_of(result))
        self.assertTrue(body["sample"])
        self.assertIn("不是全量", body["rule"])
        self.assertEqual(len(body["rows"]), 2)
        self.assertNotIn("total", body)
        self.assertEqual(result["details"]["rowsInRange"], 9)

    def test_lecture_files_keep_the_prompt_and_skill_steps(self):
        prompt = (ROOT / "system-prompt.txt").read_text(encoding="utf-8").strip()
        self.assertEqual(prompt, "只依据工具返回的数字回答。")
        skill = (ROOT / "skill" / "部门汇总" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("name: 部门汇总", skill)
        self.assertIn("用户要一份对得上的部门汇总时使用", skill)
        for step in ("read_metric_spec", "describe_schema", "aggregate", "sample_rows", "然后停止", "口径版本"):
            self.assertIn(step, skill)


if __name__ == "__main__":
    unittest.main()
