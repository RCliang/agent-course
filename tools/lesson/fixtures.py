"""和第一课同一周、同一套部门核对值。数字是虚构的。"""

PERIOD = {"start": "2026-10-19", "end": "2026-10-25"}

DEPARTMENTS = ("一部", "二部", "三部")

NORMAL_ROWS = (
    {"orderId": "A101", "department": "一部", "date": "2026-10-20", "subject": "确认收入", "amountCents": 120_000},
    {"orderId": "A102", "department": "一部", "date": "2026-10-21", "subject": "确认收入", "amountCents": 80_000},
    {"orderId": "A103", "department": "一部", "date": "2026-10-23", "subject": "确认收入", "amountCents": 100_000},
    {"orderId": "A103", "department": "一部", "date": "2026-10-23", "subject": "确认收入", "amountCents": 100_000},
    {"orderId": "A199", "department": "一部", "date": "2026-10-01", "subject": "确认收入", "amountCents": 999_900},
    {"orderId": "B201", "department": "二部", "date": "2026-10-20", "subject": "确认收入", "amountCents": 150_000},
    {"orderId": "B202", "department": "二部", "date": "2026-10-22", "subject": "确认收入", "amountCents": 250_000},
    {"orderId": "B202", "department": "二部", "date": "2026-10-22", "subject": "确认收入", "amountCents": 250_000},
    {"orderId": "C301", "department": "三部", "date": "2026-10-21", "subject": "确认收入", "amountCents": 230_000},
    {"orderId": "C302", "department": "三部", "date": "2026-10-24", "subject": "退款", "amountCents": 30_000},
)

CONFIRMED_REVENUE = {
    "id": "confirmed-revenue",
    "version": "v3",
    "period": PERIOD,
    "departments": list(DEPARTMENTS),
    "rule": "确认收入计入，退款扣除。同一订单编号且科目、金额都相同，只计一次。核对值：一部 3000.00，二部 4000.00，三部 2000.00。",
    "signedTotals": {"一部": "3000.00", "二部": "4000.00", "三部": "2000.00"},
    "interpretations": None,
}

DRAFT_REVENUE = {
    "id": "confirmed-revenue-draft",
    "version": "v2-draft",
    "period": PERIOD,
    "departments": list(DEPARTMENTS),
    "rule": "这份草稿同时写了两种算法。",
    "signedTotals": None,
    "interpretations": ["退款从确认收入中扣除", "退款单独列出，不从确认收入扣除"],
}


def snapshot(rows):
    return {"rows": rows, "specs": [CONFIRMED_REVENUE, DRAFT_REVENUE]}


def conflict_rows(rows):
    """同一张单出现两笔不同金额。"""
    seen = False
    copied = []
    for row in rows:
        if row["orderId"] != "B202":
            copied.append(row)
            continue
        if not seen:
            seen = True
            copied.append(row)
            continue
        copied.append({**row, "amountCents": 260_000})
    return copied


def missing_rows(rows):
    """三部整组缺失。不能把它当成 0。"""
    return [row for row in rows if row["department"] != "三部"]


def unexplained_rows(rows):
    """二部算出来是 4100.00，口径核对值仍是 4000.00。"""
    return [{**row, "amountCents": 160_000} if row["orderId"] == "B201" else row for row in rows]
