# LogFusion-Agent

**证据驱动的安全日志调查 Agent**

模型在预算内自己决定查什么：规划 2–4 条可证伪假设 → 每轮选择一个只读工具并给出判断理由 → 读观察、推进假设状态 → 在完整性闸门前自证覆盖是否充分 → 输出每条结论都能回溯到具体日志行的报告。

这是一个 **Agent 项目，不是打分器**：把检测模型的分数拿掉，调查仍能完成（走规则候选信号）；把调查循环拿掉，系统就只剩一个打分器。

- **工具契约**：7 个只读工具，参数范围写进 JSON Schema、`rationale` 必填；越界以可读文本回灌，模型自修而非终止 —— 工具报错率 1.00 → 0.10，完成率 0.43 → 0.95
- **终止与降级**：token / 步数 / 时间三重预算 + 预留收尾 + 收尾终端化 + 空结果熔断；任何路径都不伪装成功，缺口写进 `limitations`
- **完整性闸门**：结束前检查失败簇是否查过后继登录、成功登录是否核对上下文、假设是否都有结论；缺项退回，实测 0.7 次/次真实拦截
- **上下文层**：三层记忆（指令 / 工作记忆 / 情景台账）+ 可插拔 `ContextPolicy`；44 条实测轨迹降 13.6%、长轨迹 22.1%，台账模式 16 步 −49.5%
- **日志方言层**：`LogProfile` 承载事件分类、失败/成功语义、完成查询与话术；默认 `ssh_auth`，`auth_generic` 已端到端跑通，CLI `--profile` 切换

来源说明：多视图检测、融合与案例库源码沿用 [LogFusion-LLM / public-upload](https://github.com/kingofbuilding/LogFusion-LLM/tree/public-upload)，在本项目中作为被调用的**证据源**；Agent 主循环、工具层、上下文层、方言层与评测为新增。固定来源见 [UPSTREAM.md](UPSTREAM.md)。

## 两种运行方式

| 方式 | 如何决定下一步 | 条件 |
| --- | --- | --- |
| 规则调查演示 | 根据前序结果执行 SSH 剧本；无失败簇时跳过后续登录查询 | Python 3.10+，CLI 仅需标准库 |
| LLM Agent | 模型观察工具结果，每轮选择工具；结束后由 Agent 调用综合研判 | 支持工具调用的模型及本地密钥 |
| 完整链路模拟演示 | 真实日志查询与案例检索，综合研判阶段使用模拟模型 | 无需密钥，不代表真实 LLM 效果 |

规则剧本不等于 LLM 自主规划。两者使用同一证据层：规则发现按显式关联规则生成；LLM 模式另外调用模型综合已查日志与参考案例，输出带引用的辅助研判。

## 快速体验

```bash
git clone https://github.com/kingofbuilding/LogFusion-Agent.git
cd LogFusion-Agent
python -m src.agent --demo
# 查看含综合研判、建议和引用的完整模拟链路：
python -m src.agent --demo --mode simulated
```

无需密钥或权重。结果位于 `outputs/investigations/INV-*/`，包含 `report.md` 与完整的 `investigation.json`。演示是合成日志，IP 使用文档保留地址，包含不同账号、主机和时间的干扰事件。

```bash
pip install -r requirements-agent.txt
streamlit run frontend/agent_app.py
```

工作台默认进入明确标注的完整模拟演示。页面支持综合研判、规则发现、证据时间线、工具轨迹四个页签，以及 Markdown/JSON 下载。可展开每条判断查看原始日志与参考案例。

在「上传日志」中可选择「SSH 认证日志」或「通用认证日志」。切换后会按新模式重新解析上传的文件，清除上一次研判结果。通用模式适合含有登录失败、授权成功或会话开启等记录的认证服务日志。

## 使用 LLM Agent

复制 `.env.example` 为 `.env`，配置支持工具调用的服务：

```dotenv
AGENT_API_KEY=your_actual_key
AGENT_BASE_URL=https://api.deepseek.com
AGENT_MODEL=deepseek-chat
```

```bash
python -m src.agent --demo --mode llm
# 也可使用固定规则调查，只在综合研判阶段调用真实模型：
python -m src.agent --demo --llm-judge
python -m src.agent --input path/to/auth.jsonl --mode llm --goal "调查 SSH 暴力破解和后续登录"
```

也可使用 `DEEPSEEK_API_KEY` 或 `OPENAI_API_KEY` 及对应 Base URL。不要在实际 `.env` 中保留模板占位符。LLM 模式向配置的服务发送目标及部分日志；规则模式不外发日志。

## 七个只读工具

| 工具 | 能力 |
| --- | --- |
| `detect_anomalies` | 返回 top-N 风险窗口（跨度、分数、主要贡献视图），或规则候选信号 |
| `aggregate_events` | 按实体聚合失败；`group_by=user/ip/host` 可跨来源汇总，一次看出喷洒或撞库 |
| `search_logs` | 查询完整日志（紧凑投影、已见去重），包括低风险的成功登录 |
| `get_event_context` | 查询已观察事件前后同账号、同主机活动，返回原文 |
| `update_hypothesis` | 把计划中的假设标为 confirmed / refuted，并记录理由 |
| `retrieve_cases` | 检索解释性案例，与事件事实分离 |
| `build_timeline` | 汇总已查询证据，保留来源、行号和事件 ID |

```mermaid
flowchart TD
    A[目标与日志] --> B[规则剧本 / LLM Agent]
    B --> C[只读工具调用]
    C --> D[全量日志 / 检测 / 案例]
    D --> E[证据与轨迹]
    E --> B
    B --> F[结束 / 达到预算 / 异常]
    F --> G[证据规则校验与关联]
    G --> H[发现、引用、时间线与不确定性]
```

## 输入与关联规则

支持 UTF-8 的 `.log`、`.txt`、`.jsonl`、`.json` 对象数组和 `.csv`。结构化输入需有 `message` / `log_text` / `raw` / `content`，可提供 `timestamp`、`host`、`src_ip`、`user`。

```json
{"timestamp":"2026-01-15T10:00:00Z","host":"server-a","message":"sshd[1]: Failed password for alice from 198.51.100.23 port 51000 ssh2"}
```

- 支持常见 SSH/sudo syslog；完整年份 ISO 时间参与关联。无时区按 UTC；年不完整时不猜测年份。
- 同 IP、账号、主机 5 分钟内至少 5 次失败，标为疑似暴力破解；关联失败簇结束后 15 分钟内成功登录，再查后续 15 分钟账户上下文。
- 每个实体仅检查最密集失败窗口；规则剧本最多调查 3 组、深入查询 3 条成功登录。截断会披露。
- 最大 20 MiB / 100000 条；单条最多 32768 字符。
- 未允许字段（包括攻击标签与人工结论）不进入工具；原始 message 若包含答案或敏感信息，导入前仍需处理。

## 复用原检测与 RAG

训练和建索引方式见 [原项目说明](docs/UPSTREAM_README.md)。

```bash
pip install -r requirements.txt
# 按原说明准备数据、训练模型并构建案例索引后：
python -m src.agent --input path/to/auth.jsonl --with-detector --vector-rag
streamlit run frontend/app.py
```

原界面新增默认的 Agent 调查入口。公开仓库不含权重和私有日志。默认后端明确标记 `rule_signals` 和 `lexical_case_search`，不伪称训练模型或向量 RAG。显式启用模型/索引但文件缺失时会报错。

本地已有训练产物时，可从上游工程 `log_analysis_system_complete` 复制以下文件启用真实模型与向量索引：

```text
models/xgboost/xgboost_fusion.joblib
models/isolation_forest/iforest_model.joblib
models/bilstm/best_model.pth
data/vectors/rag_attack_cases.npz
```

启用后 `detect_anomalies` 返回 `upstream_three_view_xgboost` 的真实窗口分数。注意两点：其一，窗口分数按末行事件 ID 定位，整窗证据需由调用方展开，否则标注事件可能永远落在窗口内部而不可见；其二，迁移过来的向量索引以哈希回退嵌入构建（本机未装 sentence-transformers），与查询的余弦相似度很低，直接按 0.65/0.7 阈值检索会为空。

因此提供离线索引重建，Agent 按优先级选择索引：

```bash
python scripts/rebuild_rag_index.py            # TF-IDF（默认），67 条案例，2114 维，离线确定性
# 也可用本地 MiniLM ONNX（384 维）；需 onnxruntime + tokenizers：
python scripts/rebuild_rag_index.py --backend minilm --model-dir /path/to/all-MiniLM-L6-v2
```

在 104 条标注异常模板上（AIT-LDS v2，按 attack_type 命中）：哈希索引 type@1 0.798、TF-IDF 0.567、MiniLM **0.894**、1:6 加权混合 0.894；type@3 分别为 0.923 / 0.769 / 0.971 / 0.971。因此默认走 `local_minilm_cases`，可用 `AGENT_RAG_BACKEND=hybrid|tfidf|hash` 切换。返回体包含 `raw_score`、`match_level`（MiniLM：strong ≥0.55 / medium ≥0.4；TF-IDF：≥0.35 / ≥0.2），案例始终只作解释参考，不参与结论；索引损坏或模型缺失会自动降级到下一后端，不影响调查。

原检测器的窗口分数映射到末行事件 ID。各视图仍遵循上游代理分数与 hash 回退逻辑；融合模型存在不代表所有视图模型已训练加载。

## Agent 循环与收尾

每一轮只做一件事：观察已有工具结果 → 选择下一个工具 → 执行 → 把结果写回轨迹。循环由预算控制，收尾由 Agent 自己完成，不依赖外部脚本：

| 阶段 | 预算 | 行为 |
|---|---|---|
| 计划 | 一次模型调用 | 提出 2–4 条待验证假设（`H1..H4`），写进 `investigation.json` 的 `plan` 字段 |
| 工具阶段 | `max_steps - 2` 步、token 的 2/3 | 自主选择工具；每次调用附带一句 `rationale`；可调用 `update_hypothesis` 把假设标为 confirmed/refuted |
| 收尾模式 | 工具 token 上限的 90% 或只差 2 步时进入 | 追加“停止探索”指令，工具只剩 `build_timeline` / `retrieve_cases` / `update_hypothesis` / `finish_investigation` |
| 收尾阶段 | 保留 ≥2 步、≥1/3 token | 补查案例、调用综合研判、生成报告 |
| 结束前 | 最多退回 2 次 | 完整性闸门：检查每个失败簇是否查过后继登录、相关成功登录是否核对上下文、计划假设是否都有结论；缺项则退回并列出缺口 |

轨迹里因此能看到“假设 → 动作（含理由）→ 观察 → 假设更新”，而不只是工具调用序列；报告会先列计划与每条假设的状态。

状态取值：

| 状态 | 含义 |
|---|---|
| `completed` | 正常结束，证据与研判都产出 |
| `completed_partial` | 收尾模式或降级收尾结束；报告完整，但调查未覆盖全部路径 |
| `limited` | 连收尾预算都不够（如总量过小），不发布研判 |
| `cancelled` / `error` | 用户取消 / 规划器或服务异常 |

三种常见的“快失败”都会降级为“带披露地完成”，而不是直接终止：

- 工具预算用尽 → `evidence_budget`：停止取证，用已查证据完成研判，限制里写明“提前收束”；
- 连续工具错误 → 同样收束，不把整次调查判为失败；
- 研判连续两次未通过校验 → `judgment_rejected`：只发布规则发现与证据，限制里注明研判未发布。

报告始终包含发现、证据时间线、引用与不确定性；`stop_reason` 记录真实的结束原因，不把降级结果标成完全成功。

## 预算与边界

```bash
python -m src.agent --demo --max-steps 16 --max-seconds 90 --max-tokens 24000
```

- 设轮数、累计 token、重复调用、工具错误限制，记录停止原因。
- 时间/token 在调用之间及模型返回后检查；在途调用可能超限，因此不是严格费用上限。单次输出上限 1200 tokens，网络默认超时 20 秒，无自动重试。
- 模型每次最多查看 20 条事件预览，每条原文 600 字符；完整已查证据保留在 JSON。
- 支持结果保存，尚无进程重启后的恢复；同步 UI 暂无取消按钮。
- 没有自动封禁、Shell 或主机操作能力。上传文本作为不可信数据；工具白名单与证据规则不代表所有提示注入都已彻底解决。
- 成功登录不等于入侵成功，sudo 不等于恶意提权，未发现后续活动不等于证明安全。

## 验证

```bash
pip install -r requirements-dev.txt
python -m pytest -q
python -m src.agent --demo
```

覆盖实体误关联、时间窗口、完整流查询、引用、标签隔离、预算、模型工具调度与导出。LLM 自动测试使用模拟服务，覆盖规划→检索→综合研判整条链路、引用错误修正与拒绝。

## 事件级评测

```bash
python -m benchmarks.generate_cases                       # 42 条标注 SSH 用例，固定种子
python -m benchmarks.run_eval                              # B 组：规则剧本，离线、零 token
python -m benchmarks.run_eval --groups rule,simulated       # 加模拟研判全链路
python -m benchmarks.run_eval --groups upstream             # A 组：上游检测器一次性出证据
python -m benchmarks.run_eval --groups agent+upstream --limit 20   # D 组：Agent + 检测器 + 向量 RAG
python -m benchmarks.run_eval --groups llm --repeats 3 --limit 20  # C 组：纯 LLM 调查
python -m benchmarks.run_eval --groups rule --cases-dir benchmarks/cases_real  # 真实日志集
```

三类用例集：`cases/`（42 条合成场景）、`cases_hard/`（12 条规则盲区）、`cases_real/`（9 条 **AIT-LDS v2.1 真实日志切片**，标签取自官方逐行标注，数据来源与许可见评测报告 2.3 节）。标签只写入 `<case>.json`，工具只能读到 `<case>.jsonl`。指标为结论正确率、关键证据召回、证据精度、误关联、步数、token、完成率与工具报错率；证据精度用于暴露“窗口级证据”召回高但精度低的问题。首版结果与已知限制见 [评测报告](docs/EVAL_REPORT.md)；注意标注规则与证据层同源，结论正确率衡量的是管线一致性而非真实入侵检测能力。

实施过程中遇到并处理的工程问题（工具参数越界、窗口证据映射、哈希索引不可用、并行改动冲突等）记录在 [工程问题记录](docs/ENGINEERING_ISSUES.md)。

## 演示套件

```bash
python -m src.agent --demo-suite              # 规则模式：基线轨迹
python -m src.agent --demo-suite --mode llm   # 模型模式：可看到模型自行改用 group_by / 检测器
```

| 输入 | 期望轨迹 |
|---|---|
| 经典暴力破解 | 聚合出失败簇 → 查后续成功登录 → 查上下文 → 出报告 |
| 分布式喷洒 | 聚合无簇 → 按账号汇总发现跨 IP 失败 → 查后续成功登录（LLM 模式） |
| 良性重试 | 聚合无簇 → 确认低于阈值 → 提前结束，不做无谓查询 |

三种输入共用同一个 Agent 与同一套工具，差别只来自规划器；每次运行都保存计划、每步理由、假设状态与报告。

## 许可证

MIT，保留原项目许可。来源见 [UPSTREAM.md](UPSTREAM.md)。

默认 Agent 案例库位于 `data/agent/reference_cases.jsonl`，只使用上游内置通用案例，不使用从带标签实验日志抽取的模板。可选原向量 RAG 仍应自行审核其案例来源，避免评测泄漏。

## 综合研判与引用检查

Agent 完成调查后，若尚未成功检索案例，会先补查案例。随后调用 `synthesize_judgment`，将已查日志、规则发现、案例和覆盖范围送给研判模型。

输出包含：

- `assessment`：可疑、需人工复核或证据不足，不提供自动“确认入侵”判决。
- `claims`：分离观察与推断；每条必须引用实际发送给研判模型的日志 ID，案例 ID 独立记录。
- `recommendations`：建议及依据，不自动执行。
- `uncertainties`：缺失证据、替代解释与待确认问题。

校验结构、日志 ID 和案例 ID。无效引用触发最多一次修正，仍失败则不发布 LLM 内容，保留规则发现和证据。**引用有效不代表文字必然符合证据，尚未实现自然语言语义真实性验证。**

综合研判最多接收 60 条证据，每条原文最多 1000 字符，以及 10 个案例；原始证据完整保留。研判及修正纳入同一轮数、时间和累计 token 预算；在途请求仍可能越过软预算。

`--mode simulated` 的查询、检索、结构化输出与引用校验真实执行，但模型回复在本地确定性模拟，token 为 0，不访问外部服务。页面与导出报告均标明模拟来源。
