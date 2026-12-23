"""第三课下集 · 最基础概念演示：把检索与记忆包成 AgentTool 的多步闭环（仅标准库）"""

from dataclasses import dataclass
from typing import Any, Callable

# 模拟 L1 轻量索引（常驻/优先扫描）与 L2 文档正文（按需读取）
DOC_STORE = {
    "policy_sales_commission_2026.md": {
        "summary": "2026 销售提成新规：华东区客户退款时的季度提成扣减与豁免规则",
        "body": (
            "# 2026 销售提成管理新规（财务与销售联合发布）\n"
            "生效日期：2026-03-01 | 适用范围：全国各销售大区\n"
            "第三条（客户退款与提成扣减）：\n"
            "1) 若退款由销售虚假承诺或我方交付违约引起，全额倒扣对应季度提成；\n"
            "2) 若签约满 90 天后因客户自身业务调整发起部分退款，且合同无全额退赔条款，"
            "不倒扣销售已核发的季度提成，但需附合同编号与财务审批单备案。"
        ),
    },
    "contract_east_china_ht202608.md": {
        "summary": "华东区客户合同 HT-2026-08 补充协议：退款原因与免责条款",
        "body": (
            "# 华东区客户合同 HT-2026-08 补充说明\n"
            "签约日期：2025-11-10 | 退款申请日：2026-03-18（已满 90 天）\n"
            "退款原因：客户华东分公司组织架构调整，缩减部分席位，非我方产品或交付违约。\n"
            "财务审批状态：已通过华东区财务复核，归档号 FIN-2026-0318。"
        ),
    },
    "policy_travel_bx204.md": {
        "summary": "2026 差旅报销规范 BX-204：非常规住宿超额核销说明",
        "body": (
            "# 2026 差旅报销规范 · BX-204 住宿超额核销说明\n"
            "适用场景：出差遇大型展会或旺季，协议酒店满房导致实际住宿费超出职级标准。\n"
            "核销要求：须提前在 OA 提交 BX-204 超标申请，附周边三家酒店比价截图，"
            "经部门负责人与财务双重审批后可按实报销。"
        ),
    },
}

USER_MEMORY: dict[str, str] = {}


@dataclass
class AgentTool:
    """对齐第二课的工具契约：name / description / parameters 给模型，execute 留给程序。"""

    name: str
    description: str
    parameters: dict[str, Any]
    execute: Callable[..., str]


def list_doc_index(keyword: str = "") -> str:
    hits = [f"- {name}: {doc['summary']}" for name, doc in DOC_STORE.items() if keyword in name + doc["summary"]]
    return "\n".join(hits) or "未命中相关文档目录"


def read_doc_section(doc_id: str) -> str:
    if doc_id not in DOC_STORE:
        raise FileNotFoundError(f"文档不存在: {doc_id}，请先调用 list_doc_index 确认文件名")
    return DOC_STORE[doc_id]["body"]


def save_user_memory(key: str, value: str) -> str:
    USER_MEMORY[key] = value
    return f"已更新长期记忆: {key}={value}"


TOOLS = {
    "list_doc_index": AgentTool("list_doc_index", "按关键词查 L1 文档目录摘要", {"keyword": "str"}, list_doc_index),
    "read_doc_section": AgentTool("read_doc_section", "按文件名读取 L2 文档正文", {"doc_id": "str"}, read_doc_section),
    "save_user_memory": AgentTool("save_user_memory", "保存或覆盖用户长期偏好", {"key": "str", "value": "str"}, save_user_memory),
}


def main() -> None:
    full_chars = sum(len(d["body"]) for d in DOC_STORE.values())
    index_text = list_doc_index("")
    print(f"L1 目录索引仅 {len(index_text)} 字符 vs 全部正文 {full_chars} 字符\n")

    # 模拟 Agent 在 Loop 中自主完成三步调用
    plan = [
        ("list_doc_index", {"keyword": "提成"}),
        ("read_doc_section", {"doc_id": "policy_sales_commission_2026.md"}),
        ("save_user_memory", {"key": "reply_style", "value": "先结论后条款"}),
    ]
    print("用户提问：这笔华东区的客户退款，到底要不要扣销售的季度提成？以后回答制度问题默认先给结论、再附条款。")
    for step, (tool_name, args) in enumerate(plan, start=1):
        result = TOOLS[tool_name].execute(**args)
        print(f"\n[Step {step}] ToolCall -> {tool_name}({args})")
        print(f"[Result] {result}")

    print("\n当前用户长期记忆：", USER_MEMORY)


if __name__ == "__main__":
    main()
