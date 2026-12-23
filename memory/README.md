# 第三课 · Agent 记忆与检索（基础演示）

本目录提供第三课（上 / 中 / 下）视频里展示的**最基础概念演示脚本**，全部仅依赖 Python 3.11+ 标准库，无需安装第三方包或配置 API Key，拉下来即可直接离线运行看效果。

## 运行方式

从仓库根目录进入 `memory/` 后执行：

```bash
cd memory
python ep1_memory_formats.py        # 上集：文本追加冲突 vs 结构化 KV 覆盖更新 + 敏感日志脱敏
python ep2_bm25_and_rrf.py          # 中集：BM25 稀疏检索 + RRF 倒数排名融合
python ep3_agentic_search_tool.py   # 下集：把目录检索、正文按需读取与记忆写入包成 AgentTool
```

## 说明

- 这些脚本仅用于看懂核心原理，省略了生产级分词、真实 Embedding 模型、持久化数据库、记忆自动提取流水线和评测套件。
