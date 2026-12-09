# pi-agent-py

`@earendil-works/pi-agent-core` **核心循环**的 Python 学习复刻。逐模块对照 TS 源码翻译，
保留 pi 的事件驱动设计；LLM 层不复制 pi-ai 的 2 万行多厂商抽象，而是用官方 `openai` SDK
写一个薄适配器对齐 pi 的事件协议。

对照的 TypeScript 源码版本为 [Pi 提交 `22fc026b8`](https://github.com/earendil-works/pi/commit/22fc026b8)。上游 MIT 许可证见 [LICENSE.upstream](LICENSE.upstream)。

## 模块映射

| TS 源（pi/packages/） | Python（pi_agent/） | 说明 |
|---|---|---|
| `agent/src/agent-loop.ts` (952 行) | `core/agent_loop.py` | 双层循环、steering/follow-up、工具批执行、before/after 钩子 |
| `agent/src/agent.ts` (623 行) | `core/agent.py` | Agent 类、状态归约、消息队列、订阅 |
| `agent/src/types.ts` | `core/types.py` | AgentTool/AgentEvent/AgentLoopConfig 等 |
| `agent/src/stream-fn.ts` | `core/stream_fn.py` | 默认 StreamFn 注册表 |
| `ai/src/types.ts`（消息/事件部分） | `ai/types.py` | 只保留 core 用到的类型 |
| `ai/src/utils/event-stream.ts` | `ai/event_stream.py` | TS 手工 FIFO+waiter → asyncio.Queue |
| `ai/src/utils/transcript.ts` + `text.ts` | `ai/transcript.py` | system 消息回放、工具增量声明 |
| `ai/src/utils/validation.ts` | `ai/validation.py` | pi-schema coerce+校验 → jsonschema+轻量 coerce |
| `ai/src/api/openai-completions.ts` | `ai/providers/openai_completions.py` | 薄适配器，覆盖一切 OpenAI 兼容端点 |
| `coding-agent/src/core/extensions/types.ts` + `tools/tool-definition-wrapper.ts` + `agent-session.ts`（注册链部分） | `registration.py` | ToolDefinition/ToolRegistry/激活子集/wrap 注入 ctx/嵌套 execute_tool |
| （平台 API AbortSignal） | `abort.py` | asyncio.Event 模拟 |

**有意省略**：harness（tools/session/compaction/skills）、proxy、pi-ai 的其余厂商/compat/
telemetry/deferred、`resolveTranscriptTools` 等传输层辅助。

## 关键设计决策

1. **字段名保持 camelCase**（`toolCallId`、`stopReason`…），与 TS 源码逐字对应，方便对照阅读；
   方法名用 snake_case（Python 惯例）。`Agent.continue` 是关键字，改名 `continue_()`。
2. **dataclass 而非 pydantic**：pi 的消息是可变plain对象（流式 partial 原地生长），
   dataclass 语义最接近，也最轻。
3. **钩子同步/异步均可**：TS 钩子返回 `T | Promise<T>`，Python 用 `_maybe_await` 统一处理。
4. **AbortSignal**：Python 无对应物，用 `asyncio.Event` 实现 `.aborted`/`.abort()`；
   provider 按 chunk 粒度检查（TS 版把 signal 传给 fetch，粒度更细）。
5. **校验差异**：pi-schema 做全量 coerce+format 校验；这里只覆盖模型最常见的三类错误
   （`"42"`→42、单值→数组、可选属性 null→省略），其余交给 jsonschema。
6. **provider 差异**：reasoning 级别→厂商参数映射未实现；`trust_env=False` 显式禁用环境代理
   （本机 `NO_PROXY` 会被 httpx 误解析为代理导致 `Invalid port` 错误）。
7. **注册层取最小核心字段**：`ToolDefinition` 保留 name/label/description/parameters/
   execute(…,ctx)/executionMode/defaultActive；省略 TS 版的 renderers/exposure/namespace/
   promptSnippet/promptGuidelines 等 UI 与提示词装配字段（它们属于 coding-agent 会话层）。

## 运行

需要 Python 3.11 或以上。以下命令在 `pi-agent-py/` 目录执行。

```bash
python -m pip install -e .

# 无需 API key：mock provider 验证事件序列 + 工具链路 + steering
python examples/mock_agent.py

# 无需 API key：工具定义→注册→激活→包装注入→声明→嵌套执行 全链路
python examples/registration_agent.py

# 真实模型（key 读 ~/.pi/agent/auth.json，与 TS 实验共用）
python examples/real_agent.py gateway   # vercel-ai-gateway 转发 zai/glm-4.6（默认）
python examples/real_agent.py zai       # zai-coding-cn/glm-4.7 直连（注意 5 小时配额）
```

## 已验证行为（对照 TS）

- 事件序列：`agent_start → turn_start → message_* → tool_execution_* → turn_end → agent_end`
- 工具调用 → toolResult → 下一轮 LLM 闭环（mock 与真实 GLM 均通过）
- steering：工具执行期间排队的用户消息在下一轮 LLM 调用前注入
- 并行工具批：一条 assistant 消息含多个 toolCall 时并发执行，
  `tool_execution_end` 按完成顺序、toolResult 消息按源顺序发出
- 错误编码为 `stopReason=error/aborted` 的最终消息而非异常（429/401 均验证）
- 注册链：`defaultActive=False` 不声明给模型；`set_active_tools` 去重/过滤/保序；
  创建后挂载工具触发 `declareToolChanges` 补 `toolsAdded` system 消息；
  `ctx.execute_tool` 嵌套调用走完整 prepare/校验/钩子，id 为 `<父id>/<n>`，结果不进 transcript

## 学习笔记入口

读代码建议顺序：`ai/types.py`（消息协议）→ `ai/event_stream.py`（流）→
`core/agent_loop.py` 的 `_run_loop`（双层循环是全部控制流的核心）→
`_stream_assistant_response`（AgentMessage→LLM 边界）→ 工具三段式
（`_prepare/_execute_prepared/_finalize`）→ `core/agent.py`（状态封装）→
`registration.py`（定义→注册→激活→包装注入的会话层链路）。