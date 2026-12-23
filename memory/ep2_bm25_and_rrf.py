"""第三课中集 · 最基础概念演示：BM25 稀疏检索 + RRF 混合融合（仅标准库）"""

from collections import Counter
import math
import re

DOCS = {
    "D1": "ERR_AUTH_4019：JWT 刷新令牌时钟偏移导致 401，需校准 NTP 或开启 30s 宽限期",
    "D2": "网关超时设计文档：连接池 max_idle_conns 配置过小会引发支付回调排队超时",
    "D3": "会话中断排障指南：客户端出现非预期登出或 401 鉴权失败，优先排查刷新令牌与时间同步",
    "D4": "Python SDK v2.4.1 升级说明：废弃 v1 签名头，统一改用 X-Pulse-Sig",
    "D5": "历史令牌巡检周报：" + "令牌检查正常，" * 18 + "未发现异常事件，仅做例行归档说明",
}


def tokenize(text: str) -> list[str]:
    """保留错误码/版本号等英文标识符，中文按单字切分（仅教学最小实现）。"""
    return re.findall(r"[A-Za-z0-9_.\-]+|[\u4e00-\u9fff]", text.lower())


def bm25_rank(query: str, docs: dict[str, str], k1: float = 1.5, b: float = 0.75) -> list[tuple[str, float]]:
    tokenized = {doc_id: tokenize(text) for doc_id, text in docs.items()}
    n = len(tokenized)
    avgdl = sum(len(toks) for toks in tokenized.values()) / n
    q_terms = tokenize(query)

    scores: dict[str, float] = {}
    for doc_id, toks in tokenized.items():
        tf_map = Counter(toks)
        dl = len(toks)
        score = 0.0
        for term in q_terms:
            tf = tf_map[term]
            if tf == 0:
                continue
            df = sum(1 for t in tokenized.values() if term in t)
            idf = math.log((n - df + 0.5) / (df + 0.5) + 1.0)
            # 核心：k1 控制词频饱和，b 控制文档长度归一化
            score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / avgdl))
        scores[doc_id] = round(score, 3)
    return sorted(scores.items(), key=lambda x: x[1], reverse=True)


def rrf_fuse(rank_lists: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """倒数排名融合：不看绝对分，只看各路排名 1 / (k + rank)。"""
    fused: dict[str, float] = Counter()
    for ranks in rank_lists:
        for pos, doc_id in enumerate(ranks, start=1):
            fused[doc_id] += 1.0 / (k + pos)
    return sorted(((d, round(s, 5)) for d, s in fused.items()), key=lambda x: x[1], reverse=True)


def main() -> None:
    # 教学演示：用预排好的语义顺序模拟稠密向量召回（真实向量与 Milvus 接入见实战项目）
    cases = [
        ("ERR_AUTH_4019 令牌过期", ["D3", "D1", "D5", "D2", "D4"]),
        ("员工反映每隔半小时就要重新输密码", ["D1", "D3", "D2", "D4", "D5"]),
    ]

    for query, dense_ranks in cases:
        bm25_res = bm25_rank(query, DOCS)
        bm25_ranks = [doc_id for doc_id, score in bm25_res if score > 0]
        fused_res = rrf_fuse([bm25_ranks, dense_ranks])

        print(f"\n=== 查询：{query} ===")
        print("  BM25 排序 :", bm25_res[:3])
        print("  向量 排序 :", dense_ranks[:3])
        print("  RRF  融合 :", fused_res[:3])


if __name__ == "__main__":
    main()
