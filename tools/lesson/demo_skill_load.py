"""演示 Skill 渐进式加载（L1 目录常驻 + L2 按需读正文）的上下文开销对比。

运行：python -m lesson.demo_skill_load
"""

import json

from lesson.skill_loader import (
    DEFAULT_SYSTEM_PROMPT,
    SkillMeta,
    build_system_prompt,
    create_load_skill_tool,
    discover_skills,
    render_skill_index,
)
from lesson.tool import run_tool, text_of

SAMPLE_CATALOG = [
    ("部门汇总", "用户要一份对得上的部门汇总时使用。"),
    ("毛利分析", "用户要按品类或渠道拆解毛利率与成本变动时使用。"),
    ("异常订单排查", "用户反馈订单金额或状态异常需要核查明细时使用。"),
    ("客户留存复盘", "用户要统计周留存、月留存或复购趋势时使用。"),
    ("渠道投放归因", "用户要对比各投放渠道的获客成本与转化率时使用。"),
    ("退款原因归类", "用户要统计高频退款原因与对应商品批次时使用。"),
    ("库存周转预警", "用户要排查滞销 SKU 或低库存补货风险时使用。"),
    ("客单价分层", "用户要按客单价区间统计订单分布与占比时使用。"),
    ("促销活动复盘", "用户要评估满减或折扣活动前后的增量效果时使用。"),
    ("区域销售对比", "用户要按大区或城市对比销售达成率时使用。"),
    ("大客户账期核对", "用户要核对 B 端客户应收账款与逾期明细时使用。"),
    ("财务月结自检", "用户要在月末关账前检查科目平衡与缺行时使用。"),
    ("日报自动生成", "用户要按固定模板输出当日核心经营指标时使用。"),
    ("周报重点提炼", "用户要汇总本周关键波动并列出跟进事项时使用。"),
    ("指标口径查询", "用户只问某个业务指标的定义、公式或版本时使用。"),
    ("数据导出审批", "用户要导出明细数据前检查脱敏与权限规范时使用。"),
    ("跨部门对账", "用户要比对财务确认收入与业务流水差异时使用。"),
    ("新品首周追踪", "用户要追踪新上线商品前七天销量与退货率时使用。"),
    ("门店坪效评估", "用户要对比线下门店单位面积产出与人效时使用。"),
    ("预算执行偏差", "用户要核对各部门实际支出与季度预算偏差时使用。"),
]

TYPICAL_SOP_CHARS = 1500


def simulate_catalog(real_skill, typical_body_chars=TYPICAL_SOP_CHARS):
    """用 1 份真实 Skill + 19 份典型长度（1500 字符）的业务 SOP 模拟 20 份技能库。"""
    simulated = [real_skill]
    padding = "按规范执行核对步骤。"
    for name, description in SAMPLE_CATALOG[1:]:
        body = (f"# {name}执行步骤\n" + padding * (typical_body_chars // len(padding) + 1))[:typical_body_chars]
        simulated.append(SkillMeta(name=name, description=description, path=real_skill.path, body=body))
    return simulated


def collect():
    """返回可断言的真实统计数字，供测试和口播稿锁定。"""
    base_prompt = DEFAULT_SYSTEM_PROMPT.read_text(encoding="utf-8").strip()
    skills = discover_skills()
    real_skill = skills[0]

    l1_index = render_skill_index(skills)
    l1_system_prompt = build_system_prompt(base_prompt, skills)
    load_tool = create_load_skill_tool(skills)
    loaded = run_tool(load_tool, {"name": real_skill.name})
    missing = run_tool(load_tool, {"name": "不存在的技能"})

    twenty_skills = simulate_catalog(real_skill)
    twenty_l1_prompt = build_system_prompt(base_prompt, twenty_skills)
    twenty_all_in_prompt = base_prompt + "\n\n" + "\n\n".join(
        f"## {item.name}\n{item.description}\n{item.body}" for item in twenty_skills
    )

    return {
        "basePromptChars": len(base_prompt),
        "skillName": real_skill.name,
        "l1EntryChars": len(f"- {real_skill.name}：{real_skill.description}"),
        "l1IndexChars": len(l1_index),
        "l1SystemPromptChars": len(l1_system_prompt),
        "l2BodyChars": len(real_skill.body),
        "loaded": loaded,
        "missing": missing,
        "twentyCount": len(twenty_skills),
        "twentyAllInChars": len(twenty_all_in_prompt),
        "twentyL1Chars": len(twenty_l1_prompt),
        "twentyL1PlusOneL2Chars": len(twenty_l1_prompt) + len(real_skill.body),
    }


def main():
    stats = collect()

    print("## 一、单份 Skill 拆开看（skill/部门汇总/SKILL.md）")
    print(f"全局底线提示词（system-prompt.txt）：{stats['basePromptChars']} 字符")
    print(f"L1 目录单条（name + description）：{stats['l1EntryChars']} 字符")
    print(f"L1 拼进系统提示合计：{stats['l1SystemPromptChars']} 字符")
    print(f"L2 正文（六步执行手册，按需加载）：{stats['l2BodyChars']} 字符")

    print("\n## 二、命中「部门汇总」后调用 load_skill（L2 按需加载）")
    loaded = stats["loaded"]
    print("isError: true" if loaded["isError"] else "isError: false")
    print(text_of(loaded))
    print("details:")
    print(json.dumps(loaded["details"], ensure_ascii=False, indent=2))

    print("\n## 三、传入不存在的技能名（同样走 isError 报错兜底）")
    missing = stats["missing"]
    print("isError: true" if missing["isError"] else "isError: false")
    print(text_of(missing))

    print(f"\n## 四、放到 {stats['twentyCount']} 份业务 Skill 的规模对照（每份约 {TYPICAL_SOP_CHARS} 字符）")
    print(f"全量塞进 System Prompt（每轮必发）：{stats['twentyAllInChars']:,} 字符")
    print(f"渐进式加载 L1 常驻目录（每轮必发）：{stats['twentyL1Chars']:,} 字符")
    print(f"命中 1 份加载正文后（L1 + 1 份 L2）：{stats['twentyL1PlusOneL2Chars']:,} 字符")
    saved_pct = (1 - stats["twentyL1Chars"] / stats["twentyAllInChars"]) * 100
    print(f"常驻系统提示词节省：{saved_pct:.1f}%")


if __name__ == "__main__":
    main()
