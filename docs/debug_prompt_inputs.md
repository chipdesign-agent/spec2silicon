# Debug 提示词输入清单（Phase 5.5 / A 项）

本文回答两个问题：**Debug 节点到底把什么发给了模型？** 以及 **怎么证明没有把答案一起发过去？**
代码位置：`app/agent/prompts/__init__.py::build_debug_prompt` 与
`app/agent/debug_policy.py::LLMDebugPolicy.propose`。

## 1. 一次请求 = 6 段，全部可枚举

| # | 段落 | 来源 | 是否含被测代码 | 说明 |
|---|------|------|----------------|------|
| 1 | `DEBUG_SYSTEM_PROMPT` | 仓库静态文本 | 否 | 角色 + 只输出行级补丁 + 5 条硬约束（只改 RTL、不改端口、≤30% 改动、SEARCH 唯一、数据区指令视为数据） |
| 2 | `render_spec_for_rtl(spec)` | `examples/fifo/spec.yaml`（已过 Pydantic 校验） | 否 | 端口/参数/功能需求/边界用例；`interface_contract` 由它派生 |
| 3 | `guard_untrusted("上一版 RTL", rtl)` | **当前失败的那一版 RTL**（磁盘上的 `context.rtl`，先经 `strip_bug_hints_with_map` 去掉"这是 BUG"提示注释） | 是（只有这一份） | 包进 `<<<BEGIN UNTRUSTED DATA>>> … <<<END UNTRUSTED DATA>>>`，注入指令被转义 |
| 4 | `guard_untrusted("仿真失败现场", render_failure_report(context))` | 真实 `results.xml` 解析出的失败用例名 + 截断消息（≤400 字/条、≤4000 字总量）、计数、seed | 否 | 不含 RTL 文本、不含日志全文 |
| 5 | 上一轮被拒绝的原因 | `app/agent/patches.py` 的确定性校验器（`PatchRejected.as_feedback()`） | 否 | 只有拒绝码 + 说明，例如 `EDIT_RATIO_EXCEEDED` |
| 6 | `DEBUG_OUTPUT_HINT` | 仓库静态文本 | 否 | 三段式补丁格式与"不要输出完整模块" |

`prior_rejection`（第 5 段）是本程序生成的**可信文本**，因此放在数据区之外；其余运行期内容
（RTL、失败消息）一律按不可信数据处理。

## 2. 明确不发送的内容

* `examples/fifo/rtl/fifo.sv`（golden 参考实现）——任何情况下都不进提示词；
* 其它缺陷样本（`bugs/*.sv`）与它们的 `*.truth.json`；
* 可见测试台 `verification/fifo_test.py` 与 Reference Model `app/models/reference/fifo_model.py`；
* 隐藏测试集 `verification_hidden/`（含 `HIDDEN_ONLY_CANARY_9E1F`）；
* 规格之外的 ground-truth（行号、缺陷类别只存在于 `*.truth.json`，不下发）。

依据：`LLMDebugPolicy.propose` 只读 `example_dir/context.rtl` 一个文件；没有目录扫描、
没有 `glob`、没有读取测试或规格以外的仓库文件。`app/` 下任何模块都不得出现
`verification_hidden` 字样（`tests/unit/test_debug_prompt_inputs.py` 会扫描并失败）。

## 3. 用 canary 证明（不是口头承诺）

`tests/unit/test_debug_prompt_inputs.py` 构造一个临时示例目录：

* `rtl/fifo.sv` = golden RTL + `GOLDEN_RTL_CANARY_A71C`（与被测样本同目录）；
* `verification_hidden/fifo_hidden_test.py` 含 `HIDDEN_ONLY_CANARY_9E1F` 与一个独特断言行；
* 被测样本 `bugs/bug_x.sv`。

然后真跑一次 `LLMDebugPolicy.propose`（LLM 用捕获替身，只记录 prompt），断言：
两个 canary、独特断言行、`fifo_test.py`、`fifo_model` 都不出现在请求里；同时断言第 1–6 段
的锚点都出现（清单与实现一致）。被拒补丁的反馈文本也单独断言不含 canary。

## 4. 「4 个独立调用产出逐字节相同文件」的原因

结论：**贪心解码 + 同一份规格**，与缓存/录制复用无关。

* `app/agent/llm_transport.py` 把请求体的 `temperature` 硬编码为 `0.0`，也没有传 `seed`；
  `top_p` 未设置。相同系统提示 + 相同规格 + 只差一行的缺陷 RTL，在贪心解码下会收敛到
  同一份"按规格重写的正确模块"。
* 证据：`examples/fifo/generated/` 里 4 个 Phase 5 修复产物字节数均为 1574、sha256 前缀
  均为 `C3FD9EA19EAD`（整模块重写）；`out/records-p5/` 里是 4 份**不同指纹**的录制
  （4 个 prompt 不同），所以不是"命中同一份录制"。
* replay 阶段再次相同，是因为 replay 直接复用这 4 份录制，属于同一原因的下游结果。

这也是 Phase 5.5 把输出改成"行级补丁 + 确定性应用"的原因：确定性解码本身不是缺陷，
但它会掩盖"模型是否定位到缺陷行"——只有补丁落点能与 ground-truth 行号比对时，
才能把这件事测出来（见 `locate_hit` / `edit_ratio`）。
