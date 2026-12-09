import json

from lesson.fixtures import DEPARTMENTS
from lesson.money import text_amount
from lesson.tool import Tool

PARAMETERS = {
    "type": "object",
    "properties": {
        "department": {
            "enum": ["全部", "一部", "二部", "三部"],
            "description": "部门。全部表示三个部门都看",
        },
        "timeRange": {
            "type": "object",
            "description": "时间范围",
            "properties": {
                "start": {"type": "string", "description": "开始日期，YYYY-MM-DD"},
                "end": {"type": "string", "description": "结束日期，YYYY-MM-DD"},
            },
            "required": ["start", "end"],
            "additionalProperties": False,
        },
        "limit": {"type": "integer", "description": "抽取条数，1 到 5", "minimum": 1, "maximum": 5},
    },
    "required": ["department", "timeRange", "limit"],
    "additionalProperties": False,
}


def run_sample_rows(data, arguments):
    limit = arguments["limit"]
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 5:
        raise ValueError("条数要在 1 到 5 之间")
    scope = DEPARTMENTS if arguments["department"] == "全部" else (arguments["department"],)
    time_range = arguments["timeRange"]
    matched = [
        row
        for row in data["rows"]
        if row["department"] in scope and time_range["start"] <= row["date"] <= time_range["end"]
    ]
    matched.sort(key=lambda row: (row["date"], row["orderId"]))
    picked = matched[:limit]
    body = {
        "sample": True,
        "rule": "按日期、订单编号排序后取前 N 行。这是样本，不是全量，不能用来出总数。",
        "limit": limit,
        "rows": [
            {
                "orderId": row["orderId"],
                "department": row["department"],
                "date": row["date"],
                "subject": row["subject"],
                "amount": text_amount(row["amountCents"]),
            }
            for row in picked
        ],
    }
    return {
        "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False, indent=2)}],
        "details": {"rowsInRange": len(matched), "timeRange": time_range},
    }


def create_sample_rows_tool(data):
    return Tool(
        name="sample_rows",
        label="抽样",
        description="按日期顺序抽取少量订单明细。返回的是样本和抽样规则，不是全量，不能用来出总数。",
        parameters=PARAMETERS,
        execute=lambda arguments: run_sample_rows(data, arguments),
    )
