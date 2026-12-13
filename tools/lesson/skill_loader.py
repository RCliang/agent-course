"""Skill 渐进式加载：启动时只把 name + description 目录放进系统提示，命中后再按需读正文。"""

from dataclasses import dataclass
from pathlib import Path

from lesson.tool import Tool

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SKILL_DIR = ROOT / "skill"
DEFAULT_SYSTEM_PROMPT = ROOT / "system-prompt.txt"


@dataclass(frozen=True)
class SkillMeta:
    name: str
    description: str
    path: Path
    body: str


def parse_skill_markdown(text, path):
    """解析 SKILL.md：顶部 YAML frontmatter（name / description）+ 正文。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError(f"Skill 缺少 frontmatter 开头：{path}")

    end_index = None
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            end_index = index
            break
    if end_index is None:
        raise ValueError(f"Skill 缺少 frontmatter 结束标记：{path}")

    fields = {}
    for line in lines[1:end_index]:
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip()

    name = fields.get("name", "")
    description = fields.get("description", "")
    if not name or not description:
        raise ValueError(f"Skill 必须包含 name 和 description：{path}")

    body = "\n".join(lines[end_index + 1 :]).strip()
    return SkillMeta(name=name, description=description, path=Path(path), body=body)


def discover_skills(skill_dir=DEFAULT_SKILL_DIR):
    """扫描 skill/*/SKILL.md，按名称排序返回所有 SkillMeta。"""
    root = Path(skill_dir)
    if not root.exists():
        return []
    skills = []
    for path in sorted(root.glob("*/SKILL.md")):
        skills.append(parse_skill_markdown(path.read_text(encoding="utf-8"), path))
    return sorted(skills, key=lambda item: item.name)


def render_skill_index(skills):
    """L1 常驻目录：只暴露 name 和 description，正文不进初始系统提示。"""
    if not skills:
        return ""
    lines = ["可用技能（命中时先调用 load_skill 读取详细步骤）："]
    for skill in skills:
        lines.append(f"- {skill.name}：{skill.description}")
    return "\n".join(lines)


def build_system_prompt(base_prompt, skills):
    """把全局底线提示词和 L1 技能目录拼在一起。"""
    index = render_skill_index(skills)
    if not index:
        return base_prompt.strip()
    return f"{base_prompt.strip()}\n\n{index}"


def create_load_skill_tool(skills):
    """L2 按需加载工具：用 enum 锁死已发现的技能名，调用时才返回正文。"""
    by_name = {skill.name: skill for skill in skills}

    def execute(arguments):
        name = arguments.get("name", "")
        skill = by_name.get(name)
        if skill is None:
            available = "、".join(by_name) or "无"
            raise ValueError(f"找不到技能「{name}」，当前可用：{available}")
        return {
            "content": [{"type": "text", "text": skill.body}],
            "details": {
                "skill": skill.name,
                "path": str(skill.path.relative_to(ROOT)) if skill.path.is_relative_to(ROOT) else str(skill.path),
                "bodyChars": len(skill.body),
            },
        }

    return Tool(
        name="load_skill",
        label="加载技能正文",
        description="按名称加载指定技能的详细执行步骤（SKILL.md 正文）。仅在任务匹配到技能目录时调用。",
        parameters={
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "enum": list(by_name.keys()),
                    "description": "要加载的技能名称，必须来自系统提示中的可用技能目录。",
                }
            },
            "required": ["name"],
            "additionalProperties": False,
        },
        execute=execute,
    )
