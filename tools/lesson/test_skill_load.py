import unittest

from lesson.demo_skill_load import collect
from lesson.skill_loader import create_load_skill_tool, discover_skills
from lesson.tool import run_tool


class SkillLoadTests(unittest.TestCase):
    def test_discover_and_progressive_load(self):
        skills = discover_skills()
        self.assertEqual([skill.name for skill in skills], ["部门汇总"])

        load_tool = create_load_skill_tool(skills)
        self.assertEqual(load_tool.parameters["properties"]["name"]["enum"], ["部门汇总"])

        ok = run_tool(load_tool, {"name": "部门汇总"})
        self.assertFalse(ok["isError"])
        self.assertIn("read_metric_spec", ok["content"][0]["text"])
        self.assertEqual(ok["details"]["skill"], "部门汇总")

        missing = run_tool(load_tool, {"name": "未知技能"})
        self.assertTrue(missing["isError"])
        self.assertIn("找不到技能", missing["content"][0]["text"])

    def test_demo_numbers_are_locked(self):
        stats = collect()
        self.assertEqual(stats["basePromptChars"], 13)
        self.assertEqual(stats["l1EntryChars"], 24)
        self.assertEqual(stats["l1SystemPromptChars"], 71)
        self.assertEqual(stats["l2BodyChars"], 250)
        self.assertEqual(stats["twentyCount"], 20)
        self.assertEqual(stats["twentyAllInChars"], 29462)
        self.assertEqual(stats["twentyL1Chars"], 685)
        self.assertEqual(stats["twentyL1PlusOneL2Chars"], 935)


if __name__ == "__main__":
    unittest.main()
