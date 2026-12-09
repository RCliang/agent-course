import json

from lesson.money import cents, text_amount
from lesson.tool import Tool

PARAMETERS = {
    "type": "object",
    "properties": {
        "metric": {"type": "string", "description": "指标。这份口径只定义了确认收入"},
        "department": {
            "enum": ["全部", "一部", "二部", "三部"],
            "description": "部门。全部表示三个部门一起汇总",
        },
        "timeRange": {
            "type": "object",
            "description": "时间范围，要和口径期间一致",
            "properties": {
                "start": {"type": "string", "description": "开始日期，YYYY-MM-DD"},
                "end": {"type": "string", "description": "结束日期，YYYY-MM-DD"},
            },
            "required": ["start", "end"],
            "additionalProperties": False,
        },
        "metricId": {"type": "string", "description": "口径 id，来自 read_metric_spec"},
    },
    "required": ["metric", "department", "timeRange", "metricId"],
    "additionalProperties": False,
}


def run_aggregate(data, arguments):
    spec = next((item for item in data["specs"] if item["id"] == arguments["metricId"]), None)
    if spec is None:
        raise LookupError(f"没有这份口径：{arguments['metricId']}")
    if spec["interpretations"]:
        raise RuntimeError(f"口径有两种解释：{'；'.join(spec['interpretations'])}")
    if arguments["metric"] != "确认收入":
        raise RuntimeError("这份口径只定义了指标：确认收入")
    time_range = arguments["timeRange"]
    if time_range["start"] != spec["period"]["start"] or time_range["end"] != spec["period"]["end"]:
        start, end = spec["period"]["start"], spec["period"]["end"]
        raise RuntimeError(f"时间范围与口径期间不一致。口径期间是 {start} 至 {end}")

    scope = list(spec["departments"]) if arguments["department"] == "全部" else [arguments["department"]]
    in_period = [
        row
        for row in data["rows"]
        if row["department"] in scope and spec["period"]["start"] <= row["date"] <= spec["period"]["end"]
    ]
    kept, removed = _dedupe(in_period)

    for department in scope:
        if not any(row["department"] == department for row in kept):
            raise RuntimeError(f"缺行：{department} 在该时间范围内没有明细，不能当成 0")

    groups = {}
    total = 0
    signed_totals = spec["signedTotals"] or {}
    for department in scope:
        amount = sum(
            -row["amountCents"] if row["subject"] == "退款" else row["amountCents"]
            for row in kept
            if row["department"] == department
        )
        signed = signed_totals.get(department)
        if signed is not None and amount != cents(signed):
            raise RuntimeError(
                f"差额对不上：{department} 算出 {text_amount(amount)}，口径核对值是 {signed}。停下来问人，不要补一个总数"
            )
        groups[department] = text_amount(amount)
        total += amount

    body = {
        "total": text_amount(total),
        "groups": groups,
        "coveredRowCount": len(kept),
        "metricVersion": spec["version"],
    }
    return {
        "content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False, indent=2)}],
        "details": {
            "metricId": spec["id"],
            "removedDuplicateOrderIds": removed,
            "timeRange": time_range,
        },
    }


def create_aggregate_tool(data):
    return Tool(
        name="aggregate",
        label="汇总",
        description=(
            "按已发布口径对订单明细做汇总。参数只有指标、部门、时间范围、口径 id。"
            "科目冲突、缺行、差额对不上、口径有两种解释时失败，不返回总额。"
        ),
        parameters=PARAMETERS,
        execute=lambda arguments: run_aggregate(data, arguments),
    )


def _dedupe(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["orderId"], []).append(row)
    kept = []
    removed = []
    for order_id, group in grouped.items():
        signatures = {(row["subject"], row["amountCents"]) for row in group}
        if len(signatures) > 1:
            raise RuntimeError(f"科目冲突：订单 {order_id} 有两笔不同的科目或金额。停下来问人，不要补一个总数")
        if len(group) > 1:
            removed.append(order_id)
        kept.append(group[0])
    return kept, removed
