---
name: 部门汇总
description: 用户要一份对得上的部门汇总时使用。
---

1. 先调用 `read_metric_spec`，拿到口径 id 和版本。
2. 字段拿不准时再调用 `describe_schema`。
3. 用这个口径 id 调 `aggregate`。指标用确认收入，时间范围用口径里的期间。
4. 要核对明细时调用 `sample_rows`。它标明是样本，总数以 `aggregate` 为准。
5. `aggregate` 抛出科目冲突、缺行、差额对不上、口径有两种解释时，向用户说明卡在哪，然后停止。
6. 成功时报告总额、分组、覆盖行数、口径版本。
