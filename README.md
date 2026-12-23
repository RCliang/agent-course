# Agent 开发系列 · 可运行示例

各课均提供可离线运行的示例脚本。

| 课程 | 代码 | 内容 |
| --- | --- | --- |
| 第一课 · Agent Loop | [`loop/`](loop/README.md) | 最小工具循环、可控宿主、DeepSeek Tool Calls、报表工具 |
| 第二课 · 工具、MCP、Skill | [`tools/`](tools/README.md) | 工具契约、报错、上下文开销、按需加载、MCP 服务和部门汇总 Skill |
| 第二课配套实现 | [`pi-agent-py/`](pi-agent-py/README.md) | Pi 核心循环的 Python 学习移植，用于跑第二课的上下文和工具注册示例 |
| 第三课 · Agent 记忆与检索 | [`memory/`](memory/README.md) | 结构化记忆更新与脱敏、BM25 与 RRF 混合融合、Agentic 检索与记忆工具闭环 |

## 第一课

需要 Python 3.9 或以上。离线版使用标准库。

```bash
cd loop
python lesson.py --all
```

## 第二课

从仓库根目录进入 `tools/`。需要 Python 3.11 或以上。下面是 macOS 和 Linux 的命令。Windows 激活方式见[第二课运行说明](tools/README.md)。

```bash
cd tools
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m lesson.demo_context
python -m unittest discover -s lesson -t . -v
```

## 第三课

需要 Python 3.11 或以上，仅使用标准库。

```bash
cd memory
python ep1_memory_formats.py
python ep2_bm25_and_rrf.py
python ep3_agentic_search_tool.py
```

第一课的在线演示从本地 `.env` 或环境变量读取 API Key。各组件的运行产物保留在本地。
