# 第二课 · 工具、MCP、Skill

配套代码是 Python，对着讲。上集讲工具怎么设计：怎么定义，占多少上下文，什么时候可以延迟加载。机制对着 pi-agent-py 讲，数字用 lesson 里的工具量出来。下集把同一批工具放进两个 MCP 服务，步骤写在 skill 里。

工具的形状和 pi 的 `AgentTool` 一样：`description`、参数说明、`content`、`details`，失败就抛错。下集使用 MCP Python SDK 1.30.0 的 FastMCP。如果你跑过上集，请在虚拟环境里重新执行 `python -m pip install -r requirements.txt`，以便切换到兼容的 SDK 版本。

## 先跑一遍

需要 Python 3.11 或以上。仓库根目录下的 `tools/` 和 `pi-agent-py/` 保持并列。进入 `tools/` 后创建虚拟环境。

```bash
cd tools
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell 使用 `.venv\Scripts\Activate.ps1` 激活环境。以下演示和测试均在 `tools/` 目录运行，无需 API Key。

上集：

```bash
python -m unittest lesson.test_tools lesson.test_pi_bridge
python -m lesson.demo_context       # 工具定义多大，一次请求里都有什么
python -m lesson.demo_lazy_load     # 注册五个，只激活三个，用到再加
python -m lesson.demo_errors        # 六种失败的工具调用
python -m lesson.demo_read_file     # read_file 的成功和失败
python -m lesson.demo_tools         # 四个业务工具的正常结果和四种失败
```

下集：

```bash
python -m unittest lesson.test_mcp lesson.test_skill_load
python -m lesson.demo_mcp
python -m lesson.demo_skill_load
```

- `demo_mcp` 通过 stdio 启动数仓和财务两个子进程，列出 4 个工具。使用已确认的 v3 口径时合计为 9000.00。最后一次调用故意传入草稿口径，预期返回 `isError: true` 和「口径有两种解释」。
- `demo_skill_load` 先加载「部门汇总」，再用这份 Skill 和 19 份模拟流程对比提示词长度。全部放进系统提示要 29,462 个字符，只保留基础规则和目录要 685 个字符，常驻部分减少 97.7%。按需加入「部门汇总」正文后合计 935 个字符。这里按字符计数。

`demo_context`、`demo_lazy_load`、`demo_errors`、`pi_bridge` 和 `test_pi_bridge` 会从上一级的 `../pi-agent-py` 导入 pi-agent-py，所以那份代码要放在旁边。`demo_read_file`、`demo_tools` 和 `test_tools` 只要标准库。要运行 `test_pi_bridge`，先安装上面的依赖。

`demo_context` 第一次运行会在 `notes/` 下生成一份两千行的订单导出 `orders-2026-10.csv`，按规则生成，每次都一样，已经在 `.gitignore` 里。

数据是虚构的，和第一课同一周：一部 3000.00，二部 4000.00，三部 2000.00，合计 9000.00。

## 上集用到的文件

| 页 | 文件 |
| --- | --- |
| P02 一个工具由什么组成 | `../pi-agent-py/pi_agent/ai/types.py`、`core/types.py`、`ai/transcript.py`、`ai/providers/openai_completions.py` |
| P03 说明和参数怎么写 | `lesson/read_file.py`、`lesson/aggregate.py` |
| P04 返回什么，失败了怎么办 | `../pi-agent-py/pi_agent/core/types.py`、`core/agent_loop.py`、`lesson/read_file.py`，再跑 `python -m lesson.demo_errors` |
| P05、P06 占多少上下文 | 跑 `python -m lesson.demo_context`；那份两千行的导出由 `lesson/big_export.py` 生成 |
| P07 延迟加载 | `../pi-agent-py/pi_agent/registration.py`、`core/agent_loop.py`、`ai/transcript.py`，再跑 `python -m lesson.demo_lazy_load` |
| 把 lesson 的工具接到 pi 上 | `lesson/pi_bridge.py`。`request_size` 量的是一次请求里工具定义和消息各多少字符 |
| 把口播稿里的数字锁住 | `lesson/test_pi_bridge.py`。改了任何工具的说明文字，这个测试会失败 |

稿子里引用的数字：五个工具的定义合计 2022 字符，每次请求带 2028；读 week.txt 之后消息 347，读两千行的导出之后 69,300，追问一句 69,398；同样的事交给 aggregate 是 637；延迟加载前后工具定义从 1227 变成 1846。

## 下集打开这些文件

| 页 | 文件 |
| --- | --- |
| `warehouse`：表结构、汇总、抽样 | `lesson/warehouse_server.py` |
| `metrics`：口径 | `lesson/metrics_server.py` |
| 用 FastMCP 注册业务工具 | `lesson/mcp_serve.py` |
| 把远程工具包装成本地 Tool | `lesson/to_agent_tool.py` |
| 两个进程跑同一份契约 | `python -m lesson.demo_mcp` |
| Skill「部门汇总」 | `skill/部门汇总/SKILL.md` |
| 生成 Skill 目录，按需返回正文 | `lesson/skill_loader.py` |
| 对比常驻目录与全量正文的开销 | `lesson/demo_skill_load.py`、`lesson/test_skill_load.py` |
| 系统提示 | `system-prompt.txt` |

`aggregate` 成功时，模型看到的 `content` 是总额、分组、覆盖行数、口径版本。去掉的重复单号在 `details` 里。四种失败都抛错，内容里没有总额。

本例的服务端只返回 `content` 文本，客户端用服务名和工具名重建 `details`。工具抛出异常时，FastMCP 将结果标为 `isError`，`to_agent_tool.py` 再抛出异常，沿用上集的错误处理逻辑。
