import json

from lesson.tool import Tool

PARAMETERS = {
    "type": "object",
    "properties": {
        "metricId": {"type": "string", "description": "口径 id"},
    },
    "required": ["metricId"],
    "additionalProperties": False,
}


def run_read_metric_spec(data, arguments):
    spec = next((item for item in data["specs"] if item["id"] == arguments["metricId"]), None)
    if spec is None:
        raise LookupError(f"没有这份口径：{arguments['metricId']}")
    body = {
        "metricId": spec["id"],
        "version": spec["version"],
        "period": spec["period"],
        "rule": spec["rule"],
        "departments": spec["departments"],
        "signedTotals": spec["signedTotals"],
        "interpretations": spec["interpretations"],
    }
    return {
        "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False, indent=2)}],
        "details": {},
    }


def create_read_metric_spec_tool(data):
    return Tool(
        name="read_metric_spec",
        label="读口径",
        description="读取一份口径说明，返回口径 id、版本和规则，不计算金额。",
        parameters=PARAMETERS,
        execute=lambda arguments: run_read_metric_spec(data, arguments),
    )
