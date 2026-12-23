"""第三课上集 · 最基础概念演示：文本追加 vs 结构化记忆更新 + 敏感日志脱敏（仅标准库）"""

from dataclasses import dataclass
import re


@dataclass
class MemoryItem:
    key: str
    value: str
    updated_at: str


class StructuredProfileMemory:
    """用 key 索引的结构化长期记忆：支持 ADD / UPDATE 覆盖，避免新旧偏好打架。"""

    def __init__(self) -> None:
        self.items: dict[str, MemoryItem] = {}

    def upsert(self, key: str, value: str, date: str) -> str:
        old = self.items.get(key)
        if old and old.value == value:
            return "NOOP"
        action = "UPDATE" if old else "ADD"
        self.items[key] = MemoryItem(key=key, value=value, updated_at=date)
        return action


SECRET_PATTERN = re.compile(r"(Bearer\s+|sk-|AKIA)[A-Za-z0-9_\-]{6,}")


def sanitize_log(text: str) -> str:
    """入库前做最小密钥脱敏，防止把 Token / AK 写进长期记忆。"""
    return SECRET_PATTERN.sub("[REDACTED]", text)


def main() -> None:
    events = [
        ("2026-11-01", "service", "pay-gateway", "我负责支付网关，示例用 Go，接口按 v1 看"),
        ("2026-11-01", "lang", "Go", None),
        ("2026-11-01", "api_version", "v1", None),
        ("2026-11-15", "service", "auth-center", "这周转去权限中心了，代码改用 Python FastAPI"),
        ("2026-11-15", "lang", "Python/FastAPI", None),
        ("2026-12-01", "api_version", "v2", "接口文档全部切到 v2 了"),
    ]

    # 1. 反例：直接追加自由文本（旧偏好不清理，上下文里新旧打架）
    append_notes = [f"[{d}] {note}" for d, _, _, note in events if note]

    # 2. 正例：结构化 KV 覆盖更新（记录 ADD / UPDATE 与更新时间）
    profile = StructuredProfileMemory()
    trace = [f"{profile.upsert(k, v, d):6s} {k}={v} ({d})" for d, k, v, _ in events]

    print("=== 1) 直接追加文本笔记（新旧偏好共存冲突）===")
    for line in append_notes:
        print(" ", line)

    print("\n=== 2) 结构化记忆更新轨迹（ADD / UPDATE）===")
    for line in trace:
        print(" ", line)
    print("当前有效画像：", {k: f"{v.value} @{v.updated_at}" for k, v in profile.items.items()})

    # 3. 敏感日志脱敏演示
    raw_msg = "排障报错，这是请求头 Authorization: Bearer sk-live-9f8e7d6c5b4a 请帮我看下"
    print("\n=== 3) 入库前敏感日志脱敏 ===")
    print("  原句：", raw_msg)
    print("  脱敏：", sanitize_log(raw_msg))


if __name__ == "__main__":
    main()
