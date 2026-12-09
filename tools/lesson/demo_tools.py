import json

from lesson.aggregate import create_aggregate_tool
from lesson.describe_schema import describe_schema_tool
from lesson.fixtures import NORMAL_ROWS, PERIOD, conflict_rows, missing_rows, snapshot, unexplained_rows
from lesson.read_metric_spec import create_read_metric_spec_tool
from lesson.sample_rows import create_sample_rows_tool
from lesson.tool import run_tool, text_of

WEEK = {
    "metric": "确认收入",
    "department": "全部",
    "timeRange": PERIOD,
    "metricId": "confirmed-revenue",
}


def show(title, result):
    print(f"\n## {title}")
    print("isError: true" if result["isError"] else "isError: false")
    print(text_of(result))
    if not result["isError"] and result["details"]:
        print("details:")
        print(json.dumps(result["details"], ensure_ascii=False, indent=2))


def main():
    data = snapshot(NORMAL_ROWS)
    show("describe_schema", run_tool(describe_schema_tool, {}))
    show("read_metric_spec", run_tool(create_read_metric_spec_tool(data), {"metricId": "confirmed-revenue"}))
    show("aggregate · 正常", run_tool(create_aggregate_tool(data), WEEK))
    show(
        "sample_rows",
        run_tool(create_sample_rows_tool(data), {"department": "全部", "timeRange": PERIOD, "limit": 3}),
    )
    show("aggregate · 科目冲突", run_tool(create_aggregate_tool(snapshot(conflict_rows(NORMAL_ROWS))), WEEK))
    show("aggregate · 缺行", run_tool(create_aggregate_tool(snapshot(missing_rows(NORMAL_ROWS))), WEEK))
    show("aggregate · 差额对不上", run_tool(create_aggregate_tool(snapshot(unexplained_rows(NORMAL_ROWS))), WEEK))
    show(
        "aggregate · 口径有两种解释",
        run_tool(create_aggregate_tool(data), {**WEEK, "metricId": "confirmed-revenue-draft"}),
    )


if __name__ == "__main__":
    main()
