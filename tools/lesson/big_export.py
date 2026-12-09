"""一份 2000 行的订单导出，用来看一次工具结果能占多少上下文。按规则生成，每次都一样。"""

from pathlib import Path

PATH = Path(__file__).resolve().parent.parent / "notes" / "orders-2026-10.csv"
ROWS = 2000
DEPARTMENTS = ("一部", "二部", "三部")


def build():
    lines = ["订单编号,部门,日期,科目,金额"]
    for i in range(ROWS):
        day = 1 + i % 25
        subject = "退款" if i % 17 == 0 else "确认收入"
        amount = (i * 137) % 500000 / 100
        lines.append(f"A{i + 1:05d},{DEPARTMENTS[i % 3]},2026-10-{day:02d},{subject},{amount:.2f}")
    return "\n".join(lines) + "\n"


def ensure_export():
    """文件不在就生成一份。演示完可以删，下次运行会再生成。"""
    if not PATH.exists():
        PATH.write_text(build(), encoding="utf-8")
    return PATH
