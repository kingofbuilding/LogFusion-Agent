from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent import EventStore, InvestigationAgent
from src.agent.adapters import upstream_detector, upstream_retriever
from src.agent.planner import LLMPlanner
from src.agent.profiles import DEFAULT_PROFILE, PROFILES
from src.agent.judgment import LLMJudgment
from src.agent.demo import SimulatedJudgment
from src.agent.tools import InvestigationTools


def render_agent_workbench():
    st.title("LogFusion-Agent")
    st.subheader("证据驱动的安全日志调查智能体")
    st.caption("检查认证失败、后续成功登录与账户活动。可运行 SSH 演示，也可调查自己的认证日志。")
    source = st.radio("日志来源", ["合成 SSH 演示", "上传日志"], horizontal=True, key="agent_source")
    profile = DEFAULT_PROFILE
    if source == "合成 SSH 演示":
        path = ROOT / "data/demo/ssh_investigation.jsonl"
        data, name = path.read_bytes(), path.name
        st.info("演示日志全部为合成数据，IP 使用文档保留地址，包含同 IP 不同账号/主机的干扰事件。")
    else:
        profile_name = st.selectbox("日志类型", options=list(PROFILES),
                                    index=list(PROFILES).index(DEFAULT_PROFILE.name),
                                    format_func=lambda name: PROFILES[name].label,
                                    key="agent_log_profile")
        profile = PROFILES[profile_name]
        upload = st.file_uploader("上传 UTF-8 日志（最多 20 MiB / 100000 条）", type=["log", "txt", "jsonl", "json", "csv"], key="agent_upload")
        if upload is None:
            return
        data, name = upload.getvalue(), upload.name
    try:
        store = EventStore.from_bytes(data, name, profile=profile)
    except (ValueError, UnicodeError, KeyError) as exc:
        st.error(f"无法读取日志：{type(exc).__name__}。请检查格式、大小以及 message 字段。")
        return
    fingerprint = (name, profile.name, hashlib.sha256(data).hexdigest())
    if st.session_state.get("agent_input_hash") != fingerprint:
        st.session_state.pop("agent_result", None)
        st.session_state["agent_input_hash"] = fingerprint
    coverage = store.coverage()
    left, middle, right = st.columns(3)
    left.metric("输入日志", coverage["events"])
    middle.metric("带完整时间", coverage["timestamped_events"])
    right.metric("时间未知", coverage["missing_timestamps"])
    with st.expander("查看原始日志"):
        st.dataframe([e.to_dict() for e in store.events[:100]], use_container_width=True)
        st.caption("预览最多 100 条；调查工具查询完整输入。")
    with st.form("agent_investigation_form"):
        goal = st.text_area("调查目标", f"检查{profile.label}中是否有集中认证失败、后续成功登录和账户活动。",
                            max_chars=2000, key=f"agent_goal_{profile.name}")
        mode = st.selectbox("运行方式", ["完整链路演示（模拟 LLM，无需密钥）", "规则调查（不调用 LLM）", "LLM Agent（自主调查 + 综合研判）"])
        st.caption("LLM 模式会将调查目标及工具返回的部分日志发送到配置的模型服务；密钥只从本地环境读取。")
        col1, col2 = st.columns(2)
        with col1:
            detector = st.checkbox("接入原项目已训练检测模型", value=False)
        with col2:
            vector_rag = st.checkbox("使用原项目向量 RAG 索引", value=False)
        with st.expander("调查预算"):
            max_steps = st.slider("最大工具决策轮数", 4, 40, 16)
            max_seconds = st.slider("时间预算（秒）", 20, 300, 90)
            max_tokens = st.slider("Token 停止阈值", 2000, 60000, 24000, step=2000)
        submitted = st.form_submit_button("开始调查", type="primary")
    if submitted:
        st.session_state.pop("agent_result", None)
        try:
            planner = LLMPlanner.from_env(timeout=min(20, max_seconds)) if mode.startswith("LLM") else None
            reviewer = LLMJudgment(planner.client, planner.model, planner.request_options) if planner else (
                SimulatedJudgment() if mode.startswith("完整链路") else None)
            tools = InvestigationTools(store, detector=upstream_detector() if detector else None,
                                       retriever=upstream_retriever() if vector_rag else None)
            with st.status("正在调查日志…", expanded=True) as status:
                result = InvestigationAgent(store, planner=planner, tools=tools, max_steps=max_steps,
                                            max_seconds=max_seconds, max_tokens=max_tokens, reviewer=reviewer).run(
                    goal, on_step=lambda step: st.write(f"步骤 {step['step']} · {step['tool']} · {'失败' if step.get('error') else '完成'}"))
                status.update(label=f"调查状态：{result.status} · {result.stop_reason}",
                              state="complete" if result.status in ("completed", "completed_partial") else "error", expanded=False)
            st.session_state["agent_result"] = result
        except Exception as exc:
            st.error(f"调查未能启动：{type(exc).__name__}。请检查密钥、可选依赖及模型/索引是否已准备。")
    result = st.session_state.get("agent_result")
    if result is None:
        return
    st.divider()
    st.write(f"调查编号：{result.run_id} · 模式：{result.mode} · 耗时：{result.elapsed_seconds}s · Tokens：{result.tokens_used}")
    st.write("调查目标：", result.goal)
    if result.status == "completed_partial":
        st.info(f"部分完成：报告已生成，但调查未覆盖全部路径。停止原因：{result.stop_reason}")
    elif result.status != "completed":
        st.warning(f"调查未正常完成，以下为部分结果。停止原因：{result.stop_reason}")
    if getattr(result, "plan", None):
        with st.expander("调查计划与假设", expanded=True):
            for item in result.plan:
                st.write(f"[{item['id']}] {item['statement']} — 状态：{item['status']}")
    judgment_tab, findings_tab, timeline_tab, trace_tab = st.tabs(["综合研判", "规则发现", "证据时间线", "工具轨迹"])
    with judgment_tab:
        judgment = result.judgment
        if judgment.get("backend") == "simulated_llm":
            st.info("当前为模拟 LLM 的完整链路演示：未调用真实模型，不代表模型研判效果。")
        if judgment["status"] == "completed":
            content = judgment["content"]
            labels = {"suspicious": "存在可疑活动，建议核查", "needs_review": "需要人工复核", "insufficient_evidence": "证据不足"}
            st.subheader(labels[content["assessment"]])
            st.caption("引用检查已通过：仅验证输出结构及引用 ID，文字是否受证据支持仍需人工复核。")
            evidence = {e["event_id"]: e for e in result.evidence}
            cases = {c["case_id"]: c for c in result.case_references}
            for claim in content["claims"]:
                st.write(("观察：" if claim["kind"] == "observation" else "推断：") + claim["statement"])
                with st.expander("查看该判断的原始证据与参考案例"):
                    for eid in claim["evidence_ids"]:
                        event = evidence[eid]
                        st.caption(f"{eid} · {event['source']}:{event['line']}")
                        st.code(event["raw"], language="text")
                    for cid in claim["case_ids"]:
                        st.write("参考案例（不是事件事实）：", cid, cases[cid]["title"])
            st.subheader("建议（未自动执行）")
            for action in content["recommendations"]:
                st.write(action["action"])
                st.caption(action["rationale"])
                with st.expander("建议依据"):
                    for eid in action["evidence_ids"]:
                        st.caption(eid)
                        st.code(evidence[eid]["raw"], language="text")
                    for cid in action["case_ids"]:
                        st.write("参考案例：", cid, cases[cid]["title"])
            st.subheader("待确认事项")
            for uncertainty in content["uncertainties"]:
                st.write("• " + uncertainty)
        elif judgment["status"] == "not_requested":
            st.info("当前运行方式只生成规则发现；选择完整链路演示或 LLM Agent 可查看综合研判。")
        else:
            st.warning(f"综合研判未发布：{judgment['status']} · {judgment.get('reason', '')}。下方规则发现和原始证据仍可查看。")
    with findings_tab:
        for finding in result.findings:
            st.write(finding.statement)
            st.caption(finding.interpretation)
            st.code(", ".join(finding.evidence_ids) or "暂无足够证据")
        with st.expander("参考案例：仅作解释，不代表本次事件事实"):
            for case in result.case_references:
                st.write(case["case_id"], case["title"])
        with st.expander("不确定性与边界", expanded=True):
            for limitation in result.limitations:
                st.write("• " + limitation)
    with timeline_tab:
        for e in sorted(result.evidence, key=lambda e: (not bool(e["timestamp"]), e["timestamp"], e["line"])):
            with st.expander(f"{e['timestamp'] or '时间未知'} | {e['event_type']} | {e['event_id']}"):
                st.write("来源：", e["source"], "行/记录：", e["line"])
                st.code(e["raw"], language="text")
    with trace_tab:
        if getattr(result, "plan", None):
            st.caption("先有假设，再有动作：下面是每一步的理由与工具返回。")
        for t in result.trace:
            label = f"{t['step']}. {t['tool']}" + (f" · {t['rationale']}" if t.get("rationale") else "")
            with st.expander(label):
                st.json(t)
    col1, col2 = st.columns(2)
    col1.download_button("下载调查报告 Markdown", result.to_markdown(), f"{result.run_id}.md", mime="text/markdown")
    col2.download_button("下载完整证据与轨迹 JSON", json.dumps(result.to_dict(), ensure_ascii=False, indent=2),
                         f"{result.run_id}.json", mime="application/json")


def main():
    st.set_page_config(page_title="LogFusion-Agent", page_icon="🛡️", layout="wide")
    render_agent_workbench()


if __name__ == "__main__":
    main()
