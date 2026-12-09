"""金额用分做整数运算，展示时再写成两位小数。"""


def cents(amount):
    whole, dot, frac = amount.partition(".")
    if dot != "." or not whole.isdigit() or len(frac) != 2 or not frac.isdigit():
        raise ValueError(f"金额需要精确到分：{amount}")
    return int(whole) * 100 + int(frac)


def text_amount(value):
    sign = "-" if value < 0 else ""
    absolute = abs(value)
    return f"{sign}{absolute // 100}.{absolute % 100:02d}"
