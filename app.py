"""
app.py – ExpenseAuditor Agentic AI Streamlit UI
3 tabs: Submit & Audit | HITL Review Queue | AI SQL Analyst
Run: streamlit run app.py
"""
from __future__ import annotations

import json
from datetime import date
import streamlit as st

import config

st.set_page_config(
    page_title="ExpenseAuditor AI",
    page_icon="🤖",
    layout="wide",
)

# ── Sidebar ───────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🤖 ExpenseAuditor AI")
    st.caption("Agentic Compliance · Oracle 11g · Gemini")
    st.markdown("---")
    st.markdown("**Agent Mode:** ReAct Loop (Reason→Act→Observe)")
    try:
        import db as _db_mod
        st.markdown(f"**DB:** `{_db_mod.get_oracle_mode_label()}`")
        if config.DEMO_FALLBACK:
            st.caption("Demo fallback: Enabled")
    except Exception:
        st.markdown(f"**DB Mode:** `{config.DB_MODE}`")
    st.markdown(f"**Model:** `{config.GEMINI_MODEL}`")
    st.markdown("**Tools:** 5 Oracle-backed tools")
    st.markdown("---")
    st.markdown("**Budget Categories**")
    try:
        from db import get_all_categories, call_sp_evaluate_budget
        demo_shown = False
        for cat in get_all_categories():
            info = call_sp_evaluate_budget(cat)
            if info.get("demo_fallback") and not demo_shown:
                st.info("Cloud DB paused — showing demo budget thresholds.")
                demo_shown = True
            pct  = info.get("pct_used", 0)
            status = info.get("status","OK")
            icon = "🔴" if status=="EXCEEDED" else ("🟡" if status=="WARNING" else "🟢")
            st.markdown(f"{icon} **{cat}** — {pct}% used")
    except Exception as e:
        st.warning(f"DB not connected: {e}")


# ═══════════════════════════════════════════════════════════
# Shared display helper
# ═══════════════════════════════════════════════════════════
def display_audit_result(result: dict) -> None:
    """Render parsed expense, agent trace, and AuditVerdict."""
    parsed  = result.get("parsed", {})
    verdict = result.get("verdict") or {}
    trace   = result.get("trace", {})
    exp_id  = result.get("expense_id")

    # Parsed fields
    st.subheader(f"Expense #{exp_id} — Parsed Details")
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Vendor",   parsed.get("vendor",   "—"))
    c2.metric("Amount",   f"${parsed.get('amount', 0):,.2f}")
    c3.metric("Category", parsed.get("category", "—"))
    c4.metric("Date",     parsed.get("expense_date", "—"))

    # Agent reasoning trace
    steps = trace.get("steps", [])
    if steps:
        st.subheader(f"🔍 Agent Reasoning Trace — {len(steps)} steps")
        for step in steps:
            with st.expander(
                f"Step {step.get('step_number')}: `{step.get('tool_called')}`"
            ):
                st.markdown(f"**Input:** `{step.get('input_summary','')}`")
                st.markdown("**Oracle Observation:**")
                try:
                    st.json(json.loads(step.get("observation", "{}")))
                except Exception:
                    st.text(step.get("observation", ""))
                st.markdown(f"**Reasoning:** {step.get('reasoning','')}")

    # Verdict badge
    st.subheader("📋 Final AuditVerdict")
    status = verdict.get("status", "UNKNOWN")
    risk   = verdict.get("risk_score", 0)

    if status == "APPROVED":
        st.success(f"✅  **APPROVED** — Risk Score: {risk}/100")
    elif status == "FLAGGED":
        st.warning(f"⚠️  **FLAGGED** — Risk Score: {risk}/100")
    else:
        st.error(f"🔴  **NEEDS HUMAN REVIEW** — Risk Score: {risk}/100")

    col_a, col_b = st.columns(2)
    with col_a:
        st.markdown(f"**Budget Status:** `{verdict.get('budget_status','—')}`")
        dup = verdict.get("duplicate_found", False)
        st.markdown(f"**Duplicate Found:** {'Yes ⚠️' if dup else 'No ✅'}")
        vrf = verdict.get("vendor_risk_flag", False)
        st.markdown(f"**Vendor Risk Flag:** {'Yes ⚠️' if vrf else 'No ✅'}")
    with col_b:
        rules = verdict.get("violated_rules", [])
        if rules:
            st.markdown("**Violated Rules:**")
            for r in rules:
                st.markdown(f"  - {r}")

    with st.expander("📝 Agent Reasoning"):
        st.write(verdict.get("reasoning", "—"))
    st.info(f"**Recommended Action:** {verdict.get('recommended_action','—')}")

    render_run_metrics(result.get("metrics") or trace.get("metrics"))


def render_run_metrics(metrics: dict | None) -> None:
    """Render a compact Run Metrics expander with latency, tool calls, tokens & cost."""
    if not metrics:
        return
    with st.expander("📊 Run Metrics"):
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Latency",    f"{metrics.get('latency_ms', 0):,.0f} ms")
        m2.metric("Tool Calls", f"{metrics.get('tool_calls', 0)}")
        m3.metric(
            "Tokens (In / Out)",
            f"{metrics.get('input_tokens', 0):,} / {metrics.get('output_tokens', 0):,}",
        )
        m4.metric("Est. Cost", f"${metrics.get('estimated_cost_usd', 0):.6f}")
        st.caption(
            f"Model: `{metrics.get('model_used', '—')}` · "
            f"LLM calls: {metrics.get('llm_calls', 0)} · "
            f"Total tokens: {metrics.get('total_tokens', 0):,}"
        )


# ═══════════════════════════════════════════════════════════
# Tabs
# ═══════════════════════════════════════════════════════════
tab1, tab2, tab3 = st.tabs([
    "📄 Submit & Audit",
    "🔍 HITL Review Queue",
    "💬 AI SQL Analyst",
])

# ───────────────────────────────────────────────────────────
# TAB 1 — Submit & Audit Expense
# ───────────────────────────────────────────────────────────
with tab1:
    st.header("Submit Expense for AI Audit")
    st.caption(
        "The agent runs a ReAct loop: checks duplicates, budget limits, "
        "and vendor history before issuing a compliance verdict."
    )

    input_mode = st.radio(
        "Input method",
        ["📝 Text / SMS receipt", "📋 Manual Entry", "🖼️ Receipt Image / PDF"],
        horizontal=True,
    )

    if input_mode == "📝 Text / SMS receipt":
        raw_input = st.text_area(
            "Paste receipt text or SMS",
            height=160,
            placeholder=(
                "e.g.  Uber ride $42.50 on 2026-11-20\n"
                "      Amazon order – USB-C cables $18.99 on 2026-11-25"
            ),
        )
        if st.button("🤖 Run AI Audit", type="primary", disabled=not raw_input):
            with st.spinner("Agent reasoning… (ReAct loop)"):
                try:
                    from agent import process_expense_text
                    result = process_expense_text(raw_input)
                except Exception as exc:
                    st.error(f"Agent error: {exc}")
                    st.stop()
            display_audit_result(result)

    elif input_mode == "📋 Manual Entry":
        with st.form("manual_expense_form"):
            mc1, mc2 = st.columns(2)
            vendor   = mc1.text_input("Vendor", placeholder="e.g. Delta Airlines")
            amount   = mc2.number_input("Amount (USD)", min_value=0.01, step=1.0, value=25.0)
            category = mc1.selectbox(
                "Category",
                ["Travel", "Office Supplies", "Meals", "Software", "Other"],
            )
            exp_date = mc2.date_input("Expense Date", value=date.today())
            submitted = st.form_submit_button("🤖 Run AI Audit", type="primary")

        if submitted:
            if not vendor.strip():
                st.warning("Please enter a vendor name.")
            else:
                with st.spinner("Agent reasoning… (ReAct loop)"):
                    try:
                        from schemas import ExtractedExpense
                        from agent import process_manual_expense
                        expense = ExtractedExpense(
                            vendor=vendor.strip(),
                            amount=float(amount),
                            category=category,
                            expense_date=exp_date.isoformat(),
                        )
                        result = process_manual_expense(expense)
                    except Exception as exc:
                        st.error(f"Agent error: {exc}")
                        st.stop()
                display_audit_result(result)

    else:
        uploaded = st.file_uploader(
            "Upload receipt image or PDF", type=["jpg", "jpeg", "png", "pdf"]
        )
        if uploaded:
            if uploaded.type != "application/pdf":
                st.image(uploaded, caption="Receipt preview", width=360)
            else:
                st.info(f"PDF uploaded: **{uploaded.name}** ({uploaded.size:,} bytes)")
            if st.button("🤖 Run AI Audit", type="primary"):
                with st.spinner("Parsing document + running ReAct agent…"):
                    try:
                        from agent import process_expense_image
                        img_bytes = uploaded.read()
                        mime      = uploaded.type or "image/jpeg"
                        result    = process_expense_image(img_bytes, mime)
                    except Exception as exc:
                        st.error(f"Agent error: {exc}")
                        st.stop()
                display_audit_result(result)


# ───────────────────────────────────────────────────────────
# TAB 2 — Human-in-the-Loop Review Queue
# ───────────────────────────────────────────────────────────
with tab2:
    st.header("🔍 Human-in-the-Loop Review Queue")
    st.caption(
        "Expenses the AI agent flagged as NEEDS_HUMAN_REVIEW (risk ≥ 60). "
        "Approve or reject each one; decisions are written back to Oracle."
    )

    if st.button("🔄 Refresh Queue"):
        st.rerun()

    try:
        from db import get_pending_review_expenses, approve_or_reject_expense
        queue = get_pending_review_expenses()
    except Exception as exc:
        st.error(f"DB error: {exc}")
        queue = []

    if not queue:
        st.success("✅ Queue is clear — no expenses pending human review.")
    else:
        st.metric("Pending Reviews", len(queue))
        for exp in queue:
            with st.container():
                st.markdown("---")
                c1, c2, c3, c4, c5 = st.columns([3, 1, 1, 1, 2])
                c1.markdown(f"**#{exp.get('id')}** — {exp.get('vendor','—')}")
                c2.markdown(f"**${exp.get('amount', 0):,.2f}**")
                c3.markdown(exp.get("category", "—"))
                risk_val = exp.get("risk_score") or "—"
                c4.markdown(f"Risk: **{risk_val}**")

                with st.expander(f"Agent reasoning — Expense #{exp.get('id')}"):
                    st.write(exp.get("agent_reasoning", "No reasoning stored."))
                    st.caption(f"Date: {exp.get('expense_date','—')}")

                col_app, col_rej = c5.columns(2)
                if col_app.button("✅ Approve",
                                  key=f"approve_{exp.get('id')}"):
                    try:
                        approve_or_reject_expense(
                            exp.get("id"), "APPROVED", "Human reviewer approved."
                        )
                        st.success(f"Expense #{exp.get('id')} approved!")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

                if col_rej.button("❌ Reject",
                                  key=f"reject_{exp.get('id')}"):
                    try:
                        approve_or_reject_expense(
                            exp.get("id"), "REJECTED", "Human reviewer rejected."
                        )
                        st.error(f"Expense #{exp.get('id')} rejected.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))


# ───────────────────────────────────────────────────────────
# TAB 3 — AI SQL Audit Analyst
# ───────────────────────────────────────────────────────────
with tab3:
    st.header("💬 AI SQL Audit Analyst")
    st.caption(
        "Ask spending questions in plain English. The agent generates Oracle 11g SQL, "
        "self-corrects on errors (up to 3 retries), and shows you the data."
    )

    EXAMPLES = [
        "Which category is closest to exceeding its monthly budget?",
        "Show me all expenses flagged for review this month",
        "What is the total spend by category this month?",
        "Which vendor has the highest total spend?",
        "How many expenses were APPROVED vs FLAGGED?",
    ]

    st.markdown("**Example questions:**")
    cols = st.columns(len(EXAMPLES))
    for i, q in enumerate(EXAMPLES):
        if cols[i].button(q[:30] + "…", key=f"ex_{i}"):
            st.session_state["nl_q"] = q

    question = st.text_input(
        "Your question",
        value=st.session_state.get("nl_q", ""),
        placeholder="Which vendor has the most flagged expenses?",
    )

    if st.button("🔍 Ask AI Analyst", type="primary", disabled=not question):
        with st.spinner("Agent generating Oracle SQL…"):
            try:
                from agent import run_nl_analyst
                result = run_nl_analyst(question)
            except Exception as exc:
                st.error(f"Agent error: {exc}")
                st.stop()

        st.markdown("### 💬 Answer")
        st.markdown(result.get("answer", "—"))

        with st.expander(
            f"🔧 Generated Oracle SQL · {result.get('attempts', 0)} attempt(s)"
        ):
            history = result.get("sql_history", [])
            if history:
                for h in history:
                    badge = "✅ Success" if h.get("success") else "❌ Self-corrected"
                    st.markdown(f"**Attempt {h.get('attempt')}** — {badge}")
                    st.code(h.get("sql", ""), language="sql")
                    if h.get("error"):
                        st.caption(f"Oracle feedback: {h['error']}")
            else:
                st.code(result.get("sql_used", ""), language="sql")

        rows = result.get("rows", [])
        if rows:
            st.markdown("### 📊 Raw Data")
            try:
                import pandas as pd
                st.dataframe(pd.DataFrame(rows), use_container_width=True)
            except Exception:
                st.json(rows)

        if result.get("error"):
            st.warning(f"Note: {result['error']}")

        render_run_metrics(result.get("metrics"))
