import json

from lesson.tool import Tool

PARAMETERS = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}

BODY = {
    "tables": [
        {
            "name": "orders",
            "fields": [
                {"name": "订单编号", "type": "string"},
                {"name": "部门", "type": "string"},
                {"name": "日期", "type": "date"},
                {"name": "科目", "type": "string", "values": ["确认收入", "退款"]},
                {"name": "金额", "type": "decimal"},
            ],
        }
    ]
}


def execute(_arguments):
    return {
        "content": [{"type": "text", "text": json.dumps(BODY, ensure_ascii=False, indent=2)}],
        "details": {},
    }


describe_schema_tool = Tool(
    name="describe_schema",
    label="看表结构",
    description="返回订单表的表名和字段，不做计算。",
    parameters=PARAMETERS,
    execute=execute,
)
