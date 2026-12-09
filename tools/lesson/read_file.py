from pathlib import Path

from lesson.tool import Tool

NOTES_DIR = Path(__file__).resolve().parent.parent / "notes"

PARAMETERS = {
    "type": "object",
    "properties": {
        "path": {"type": "string", "description": "notes 目录里的文件名，例如 week.txt"},
    },
    "required": ["path"],
    "additionalProperties": False,
}


def execute(arguments):
    requested = arguments["path"]
    filename = Path(requested).name
    full = NOTES_DIR / filename
    if filename != requested or full.parent != NOTES_DIR or not full.is_file():
        raise FileNotFoundError(f"File not found: {requested}")
    text = full.read_text(encoding="utf-8")
    return {
        "content": [{"type": "text", "text": text}],
        "details": {"path": filename, "bytes": len(text.encode("utf-8"))},
    }


read_file_tool = Tool(
    name="read_file",
    label="读文件",
    description="读取 notes 目录里的一个文本文件。",
    parameters=PARAMETERS,
    execute=execute,
)
