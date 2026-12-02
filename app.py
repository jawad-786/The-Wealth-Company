import re
from typing import Dict, List, Tuple

import pandas as pd
import streamlit as st

from excel_reconciler import (
    BRAND_DARK,
    BRAND_IVORY,
    BRAND_PRIMARY,
    build_all_audits,
    build_excel_export,
    parse_master_excels,
)
from pdf_engine import canonical_scheme_key, parse_factsheet_pdf

BRAND_CHAMPAGNE = "#F0E0C7"
BRAND_TAN = "#DBB372"

st.set_page_config(
    page_title="The Wealth Company | Factsheet Audit Engine",
    page_icon="🏛️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    f"""
    <style>
        .stApp, .stApp p, .stApp label, .stApp span, .stApp h1, .stApp h2, .stApp h3, .stApp h4 {{
            color: #2C1E08;
        }}
        .stApp {{ background-color: #FAF6F0 !important; }}
        section[data-testid="stSidebar"] {{
            background: linear-gradient(180deg, #FDF9F3 0%, #F4E8D1 100%) !important;
            border-right: 2px solid {BRAND_PRIMARY} !important;
        }}
        section[data-testid="stSidebar"] h1,
        section[data-testid="stSidebar"] h2,
        section[data-testid="stSidebar"] h3,
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] p,
        section[data-testid="stSidebar"] span {{
            color: #3D290A !important; font-weight: 600;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] {{
            background-color: #FFFFFF !important;
            border: 1.5px dashed {BRAND_PRIMARY} !important;
            border-radius: 9px !important; padding: 8px 10px !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] span,
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] small,
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] div {{
            color: #5A4118 !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button {{
            background: linear-gradient(135deg, {BRAND_PRIMARY}, {BRAND_DARK}) !important;
            color: #FFFFFF !important; border: none !important; border-radius: 6px !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button span {{
            color: #FFFFFF !important;
        }}
        section[data-testid="stSidebar"] input,
        div[data-baseweb="select"] > div {{
            background-color: #FFFFFF !important; color: #2C1E08 !important;
            border: 1px solid {BRAND_TAN} !important; border-radius: 7px !important;
        }}
        div[data-baseweb="select"] span, div[data-baseweb="select"] div {{
            color: #2C1E08 !important;
        }}
        .upload-tracker {{
            background: #FFFFFF; border: 1px solid {BRAND_PRIMARY};
            border-radius: 8px; padding: 8px 12px; margin-bottom: 12px;
            font-size: 0.82rem; color: #2C1E08;
        }}
        .twc-hero {{
            background: linear-gradient(135deg, {BRAND_PRIMARY} 0%, {BRAND_DARK} 100%);
            padding: 20px 28px; border-radius: 12px; color: #FFFFFF !important;
            box-shadow: 0 6px 18px rgba(110, 78, 22, 0.22);
            margin-bottom: 16px; border: 1px solid #C59B49;
        }}
        .twc-hero h1 {{ margin: 0; font-size: 1.72rem; font-weight: 800; color: #FFFFFF !important; }}
        .twc-hero p {{ margin: 5px 0 0 0; font-size: 0.94rem; color: #FDF9F3 !important; opacity: 0.95; }}
        .kpi-strip {{
            display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
            gap: 12px; margin-bottom: 16px;
        }}
        .kpi-card {{
            background: {BRAND_IVORY}; border: 1px solid {BRAND_TAN};
            border-left: 5px solid {BRAND_PRIMARY}; border-radius: 10px;
            padding: 12px 15px; box-shadow: 0 2px 6px rgba(170, 124, 44, 0.08);
        }}
        .kpi-label {{ font-size: 0.74rem; text-transform: uppercase; color: #6E4E16 !important; font-weight: 700; }}
        .kpi-val {{ font-size: 1.22rem; font-weight: 800; color: #2C1E08 !important; margin-top: 3px; }}
        .kpi-sub {{ font-size: 0.73rem; color: #7A6236 !important; margin-top: 2px; }}
        .pill-row {{ display: flex; flex-wrap: wrap; gap: 10px; margin: 8px 0 14px 0; }}
        .metric-pill {{ padding: 6px 14px; border-radius: 999px; font-size: 0.84rem; font-weight: 700; }}
        .pill-total {{ background: {BRAND_CHAMPAGNE}; color: {BRAND_DARK} !important; }}
        .pill-pass  {{ background: #E8F5E9; color: #1B5E20 !important; border: 1px solid #A5D6A7; }}
        .pill-fail  {{ background: #FFEBEE; color: #B71C1C !important; border: 1px solid #EF9A9A; }}
        .pill-pend  {{ background: #FFF8E1; color: #E65100 !important; border: 1px solid #FFE082; }}
        .scheme-banner {{
            background: {BRAND_IVORY}; border: 1.5px solid {BRAND_PRIMARY};
            border-radius: 10px; padding: 14px 20px; margin-bottom: 14px;
        }}
        .section-bar {{
            background: {BRAND_PRIMARY}; color: #FFFFFF !important; padding: 7px 14px;
            border-radius: 6px; font-weight: 700; font-size: 0.94rem; margin: 12px 0 8px 0;
        }}
        div[data-baseweb="tab-list"] {{
            gap: 6px; background-color: {BRAND_CHAMPAGNE}; padding: 6px; border-radius: 10px;
        }}
        button[data-baseweb="tab"] {{
            background-color: {BRAND_IVORY} !important; border-radius: 7px !important;
            padding: 8px 14px !important; font-weight: 700 !important;
            color: {BRAND_DARK} !important; border: 1px solid {BRAND_TAN} !important;
        }}
        button[data-baseweb="tab"][aria-selected="true"] {{
            background: linear-gradient(135deg, {BRAND_PRIMARY}, {BRAND_DARK}) !important;
            color: #FFFFFF !important; border-color: {BRAND_DARK} !important;
        }}
        button[data-baseweb="tab"][aria-selected="true"] p,
        button[data-baseweb="tab"][aria-selected="true"] span {{
            color: #FFFFFF !important;
        }}
    </style>
    """,
    unsafe_allow_html=True,
)


def render_metric_pills(df: pd.DataFrame, status_col: str = "Status") -> None:
    if df is None or df.empty or status_col not in df.columns:
        return
    total = len(df)
    su = df[status_col].astype(str).str.upper()
    passed = int(su.isin(["PASS", "MATCH"]).sum())
    failed = int(su.str.contains("MISMATCH|FAIL|NOT IN PDF").sum())
    pending = total - passed - failed
    st.markdown(
        f"""
        <div class="pill-row">
            <span class="metric-pill pill-total">📊 Total Audited Rows: {total}</span>
            <span class="metric-pill pill-pass">✅ Passed: {passed}</span>
            <span class="metric-pill pill-fail">❌ Mismatches: {failed}</span>
            <span class="metric-pill pill-pend">⏳ Pending / NA: {pending}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def style_audit_df(df: pd.DataFrame):
    if df is None or df.empty:
        return pd.DataFrame({"Info": ["No rows to display for the current selection."]})

    def highlight_status(val):
        s = str(val).upper()
        if s in {"PASS", "MATCH"}:
            return "background-color: #E8F5E9; color: #1B5E20; font-weight: 700;"
        if any(k in s for k in ["MISMATCH", "FAIL", "NOT IN PDF"]):
            return "background-color: #FFEBEE; color: #B71C1C; font-weight: 700;"
        if any(k in s for k in ["PENDING", "WARNING", "NA"]):
            return "background-color: #FFF8E1; color: #E65100; font-weight: 700;"
        return ""

    def highlight_total_row(row):
        if "📌 TOTAL" in " ".join(str(x) for x in row.values):
            return [f"background-color: {BRAND_CHAMPAGNE}; color: {BRAND_DARK}; font-weight: 800;"] * len(row)
        return [""] * len(row)

    styler = df.style.apply(highlight_total_row, axis=1)
    if "Status" in df.columns:
        styler = styler.map(highlight_status, subset=["Status"])
    return styler


def append_top_level_total_row(df_sub: pd.DataFrame, code: str, fname: str, sec: str, tol: float) -> pd.DataFrame:
    if df_sub is None or df_sub.empty or "Excel (%)" not in df_sub.columns:
        return df_sub
    ex_sum = df_sub["Excel (%)"].dropna().sum() if df_sub["Excel (%)"].notna().any() else None
    pd_sum = df_sub["PDF (%)"].dropna().sum() if df_sub["PDF (%)"].notna().any() else None
    st_tot = "PASS" if (pd_sum is not None and abs(pd_sum - 100.0) <= max(0.06, tol)) else "MISMATCH"
    tot_row = pd.DataFrame([{
        "Scheme Code": code, "Fund Name": fname, "Section": sec,
        "Item / Security": "📌 TOTAL (Top-Level Pillars)",
        "Excel (%)": round(ex_sum, 2) if ex_sum is not None else None,
        "PDF (%)": round(pd_sum, 2) if pd_sum is not None else None,
        "Diff (%)": round(pd_sum - (ex_sum if ex_sum is not None else 100.0), 2) if pd_sum is not None else None,
        "Status": st_tot,
    }])
    return pd.concat([df_sub, tot_row], ignore_index=True)


def classify_holding_bucket(sec_name: str, scheme_cat: str) -> str:
    s = str(sec_name).upper()
    if any(k in s for k in ["TREPS", "CASH", "NET CURRENT", "REVERSE REPO"]):
        return "Cash / MMI"
    if any(k in s for k in ["GOI", "SDL", "TREASURY BILL", "T-BILL", "SOVEREIGN", "G-SEC"]):
        return "Govt Securities"
    if any(k in s for k in ["NCD", " CP ", " CD ", "% "]) or re.search(r"\b(CP|CD|NCD)\b", s):
        return "Corporate Debt / Money Market"
    if any(k in s for k in ["GOLD", "SILVER", "LIQUID FUND", "ETF", "AIF", "REIT"]):
        return "ETF / MF / Commodity"
    return "Corporate Debt / Money Market" if scheme_cat == "Debt" else "Equity"


def main() -> None:
    st.markdown(
        """
        <div class="twc-hero">
            <h1>🏛️ The Wealth Company Mutual Fund — Factsheet Audit Engine</h1>
            <p>100% Section-Scoped Monthly PDF vs. Master Excel Reconciliation | Dynamic New-Fund Auto-Discovery</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.markdown("### 📂 Monthly Audit Inputs")
        status_placeholder = st.empty()

        pdf_file = st.file_uploader(
            "1️⃣ Published Factsheet PDF",
            type=["pdf"],
            key="up_pdf",
        )

        st.markdown("---")
        st.markdown("### 📊 Separate Master Excel Uploaders")

        xl_nav_aum_ter = st.file_uploader(
            "2️⃣ NAV, AUM, AAUM & TER Master",
            type=["xlsx", "xls"],
            key="up_nav_aum_ter",
            help="e.g. NAV_AUM_AAUM_TER.xlsx (nav, aum, aaum, expense ratio, riskometers, portfolios)",
        )
        xl_top10_chg = st.file_uploader(
            "3️⃣ Top 10 Holdings & Portfolio Changes",
            type=["xlsx", "xls"],
            key="up_top10_chg",
            help="e.g. The Wealth (top 10 & changes in portfolios)-OCT26.xlsx",
        )
        xl_sectors_ac = st.file_uploader(
            "4️⃣ Top 10 Sectors & Asset Class",
            type=["xlsx", "xls"],
            key="up_sectors_ac",
            help="e.g. The Wealth (top 10 sectors & asset class).xlsx",
        )
        xl_mcap = st.file_uploader(
            "5️⃣ Market Capitalization (mCAP) Data",
            type=["xlsx", "xls"],
            key="up_mcap",
            help="e.g. The Wealth (mCAP DATA)-OCT26.xlsx",
        )
        xl_quants = st.file_uploader(
            "6️⃣ Quants Master (Duration, YTM, Turnover)",
            type=["xlsx", "xls"],
            key="up_quants",
            help="e.g. Quants Master.xlsx",
        )
        xl_fy_charts = st.file_uploader(
            "7️⃣ Financial Year (FY) Charts",
            type=["xlsx", "xls"],
            key="up_fy",
            help="e.g. TWC FY Charts.xlsx",
        )
        xl_sip = st.file_uploader(
            "8️⃣ SIP Performance (XIRR) Format",
            type=["xlsx", "xls"],
            key="up_sip",
            help="e.g. Wealth Company SIP Factsheet Format Oct 2026.xlsx",
        )
        xl_extra = st.file_uploader(
            "➕ Extra / Addendum Excel (Optional)",
            type=["xlsx", "xls"],
            accept_multiple_files=True,
            key="up_extra",
            help="Upload any additional performance or static master sheets if needed.",
        )

        single_slots = [
            ("NAV/AUM/TER", xl_nav_aum_ter),
            ("Top 10 & Changes", xl_top10_chg),
            ("Sectors & Asset Class", xl_sectors_ac),
            ("mCAP Data", xl_mcap),
            ("Quants Master", xl_quants),
            ("FY Charts", xl_fy_charts),
            ("SIP Format", xl_sip),
        ]
        uploaded_cnt = sum(1 for _, f in single_slots if f is not None)
        pdf_badge = "✅ PDF Ready" if pdf_file else "⏳ PDF Pending"
        status_placeholder.markdown(
            f'<div class="upload-tracker"><b>Status:</b> {pdf_badge} &nbsp;|&nbsp; <b>Excel:</b> {uploaded_cnt}/7 Core Files</div>',
            unsafe_allow_html=True,
        )

        st.markdown("---")
        st.markdown("### ⚙️ Tolerance Thresholds")
        pct_tol = st.slider("Percentage / Cr / Ratio Tolerance (±%)", 0.00, 0.10, 0.02, 0.01, format="%.2f%%")
        nav_tol = st.select_slider("4-Decimal NAV Tolerance (±)", options=[0.0000, 0.0001, 0.0002, 0.0005, 0.0010], value=0.0001)
        st.markdown("---")
        excluded_input = st.text_input("🚫 Exclude Obsolete Schemes (comma-separated)", value="")

    # Collect all uploaded Excel files from individual slots
    excel_payloads: List[Tuple[str, bytes]] = []
    for _, f_obj in single_slots:
        if f_obj is not None:
            excel_payloads.append((f_obj.name, f_obj.getvalue()))
    for ef in (xl_extra or []):
        excel_payloads.append((ef.name, ef.getvalue()))

    if not pdf_file:
        st.info(
            "👈 **Getting Started:** Left sidebar mein **1️⃣ Published Factsheet PDF** aur niche ke **7 dedicated Master Excel uploaders (2️⃣–8️⃣)** mein apni monthly files upload karein. "
            "Har mahine file ka naam kuch bhi ho (`OCT26`, `NOV26`, etc.), engine khud unke andar ki sheets aur saari active schemes ko auto-detect kar lega."
        )
        return

    with st.spinner("🔍 Parsing Factsheet PDF (2-Page Spreads, Donuts, Sector Bars, Page-2 Changes & SIP)..."):
        pdf_data = parse_factsheet_pdf(pdf_file.getvalue())

    excluded_keys = {canonical_scheme_key(tok) for tok in excluded_input.split(",") if tok.strip()}
    if excluded_keys:
        pdf_data["scheme_order"] = [k for k in pdf_data["scheme_order"] if k not in excluded_keys]
        pdf_data["schemes"] = {k: v for k, v in pdf_data["schemes"].items() if k not in excluded_keys}

    schemes, order = pdf_data["schemes"], pdf_data["scheme_order"]
    if not order:
        st.error("⚠️ Uploaded PDF mein koi 'The Wealth Company' scheme page detect nahi hua. Kripya sahi Factsheet PDF upload karein.")
        return

    target_iso = pdf_data["report_dt"].isoformat() if pdf_data["report_dt"] else None

    with st.spinner("📊 Auto-Classifying Master Excel Sheets & Running 100% Reconciliation..."):
        master = parse_master_excels(excel_payloads, target_iso)
        audits: Dict[str, pd.DataFrame] = build_all_audits(pdf_data, master, pct_tol=pct_tol, nav_tol=nav_tol)

    all_dfs = [audits["nav_df"], audits["aum_df"], audits["fy_df"], audits["sip_df"], audits["quant_df"], audits["deep_df"]]
    valid_dfs = [d for d in all_dfs if d is not None and not d.empty and "Status" in d.columns]
    total_checks = sum(len(d) for d in valid_dfs)
    total_pass = sum(int(d["Status"].astype(str).str.upper().isin(["PASS", "MATCH"]).sum()) for d in valid_dfs)
    total_fail = sum(int(d["Status"].astype(str).str.upper().str.contains("MISMATCH|FAIL|NOT IN PDF").sum()) for d in valid_dfs)

    st.markdown(
        f"""
        <div class="kpi-strip">
            <div class="kpi-card">
                <div class="kpi-label">Reporting Period</div>
                <div class="kpi-val">{pdf_data['report_month_str']}</div>
                <div class="kpi-sub">{pdf_data['total_pages']} PDF Pages Scanned</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Active Schemes Audited</div>
                <div class="kpi-val">{len(order)} Schemes</div>
                <div class="kpi-sub">Auto-Discovered 2-Page Spreads</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Excel Workbooks Mapped</div>
                <div class="kpi-val">{len(excel_payloads)} Files / {len(master['detected_sources'])} Sheets</div>
                <div class="kpi-sub">7 Dedicated Upload Slots</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Active Tolerance</div>
                <div class="kpi-val">±{pct_tol:.2f}% | ±{nav_tol:.4f}</div>
                <div class="kpi-sub">Pct/Cr Slider & 4-Dec NAV</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Overall Audit Health</div>
                <div class="kpi-val" style="color: {'#1B5E20' if total_fail == 0 else '#B71C1C'} !important;">
                    {total_pass} Pass / {total_fail} Mismatch
                </div>
                <div class="kpi-sub">Across {total_checks} Verified Data Points</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tabs = st.tabs([
        "📈 1. NAV Master Audit",
        "💰 2. AUM & Chart Audit",
        "📑 3. Scheme-Wise Deep Audit",
        "🚀 4. Performance, FY & SIP Audit",
        "⏱️ 5. TER, Quants, Risk & PRC Audit",
        "📥 6. Export Audit Workbook",
    ])

    with tabs[0]:
        st.markdown('<div class="section-bar">📈 4-Decimal NAV Reconciliation (All Active Plans & Options)</div>', unsafe_allow_html=True)
        nav_df = audits["nav_df"]
        nav_filter = st.selectbox("Filter NAV Status", ["All Rows", "Only Mismatches", "Only Passed"], key="nav_flt")
        disp_nav = nav_df.copy()
        if not disp_nav.empty and "Status" in disp_nav.columns:
            if nav_filter == "Only Mismatches":
                disp_nav = disp_nav[disp_nav["Status"].astype(str).str.contains("MISMATCH|NOT IN PDF")]
            elif nav_filter == "Only Passed":
                disp_nav = disp_nav[disp_nav["Status"] == "PASS"]
        render_metric_pills(disp_nav)
        st.dataframe(style_audit_df(disp_nav), use_container_width=True, hide_index=True)

    with tabs[1]:
        st.markdown('<div class="section-bar">💰 Closing AUM, Monthly AAUM (with Exact Date) & Asset Class 100% Check</div>', unsafe_allow_html=True)
        render_metric_pills(audits["aum_df"])
        st.dataframe(style_audit_df(audits["aum_df"]), use_container_width=True, hide_index=True)

    with tabs[2]:
        if "sel_scheme_idx" not in st.session_state or st.session_state.sel_scheme_idx >= len(order):
            st.session_state.sel_scheme_idx = 0

        nc1, nc2, nc3 = st.columns([1, 4, 1])
        with nc1:
            if st.button("⬅️ Previous Scheme", use_container_width=True):
                st.session_state.sel_scheme_idx = (st.session_state.sel_scheme_idx - 1) % len(order)
        with nc3:
            if st.button("Next Scheme ➡️", use_container_width=True):
                st.session_state.sel_scheme_idx = (st.session_state.sel_scheme_idx + 1) % len(order)
        with nc2:
            labels = [f"{schemes[k]['scheme_code']} — {schemes[k]['fund_name']} ({schemes[k]['category']})" for k in order]
            chosen = st.selectbox(
                "Select Scheme", range(len(order)), index=st.session_state.sel_scheme_idx,
                format_func=lambda i: labels[i], label_visibility="collapsed",
            )
            if chosen is not None:
                st.session_state.sel_scheme_idx = chosen

        ck_sel = order[st.session_state.sel_scheme_idx]
        sc_sel = schemes[ck_sel]
        fm_sum = " | ".join(f"{m['name']} ({m['experience']}, Since {m['managing_since']})" for m in sc_sel["fund_managers"]) or "—"
        nav_prev = " | ".join(f"{k}: {v}" for k, v in list(sc_sel["navs"].items())[:4])
        pg_str = ", ".join(sc_sel["printed_pages"]) or ", ".join(map(str, sc_sel["pdf_pages"]))

        st.markdown(
            f"""
            <div class="scheme-banner">
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px;">
                    <div><b style="color:{BRAND_DARK}; font-size:1.1rem;">{sc_sel['scheme_code']} | {sc_sel['fund_name']}</b>
                    &nbsp;<span style="background:{BRAND_PRIMARY}; color:#fff !important; padding:2px 9px; border-radius:12px; font-size:0.78rem;">{sc_sel['category']}</span></div>
                    <div style="font-weight:700; color:{BRAND_DARK};">Printed Pages: {pg_str} | Allotment: {sc_sel['allotment_date']} ({sc_sel['age_months'] or 0:.1f}M)</div>
                </div>
                <div style="margin-top:8px; font-size:0.88rem; color:#2C1E08;">
                    <b>AUM ({sc_sel['aum_date']}):</b> ₹ {sc_sel['aum_cr']} Cr &nbsp;|&nbsp;
                    <b>AAUM ({sc_sel['aaum_date']}):</b> ₹ {sc_sel['aaum_cr']} Cr &nbsp;|&nbsp;
                    <b>TER (Reg / Dir):</b> {sc_sel['ter_regular_raw'] or '—'} / {sc_sel['ter_direct_raw'] or '—'} &nbsp;|&nbsp;
                    <b>Riskometer:</b> {sc_sel['scheme_riskometer']} / {sc_sel['benchmark_riskometer']}
                </div>
                <div style="margin-top:5px; font-size:0.84rem; color:#5A4118;">
                    <b>Fund Manager(s):</b> {fm_sum} &nbsp;|&nbsp; <b>Benchmark:</b> {sc_sel['benchmark']}
                </div>
                <div style="margin-top:4px; font-size:0.82rem; color:#6E4E16;"><b>NAVs:</b> {nav_prev}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        deep_all = audits["deep_df"]
        sc_deep = (
            deep_all[deep_all["Scheme Code"] == sc_sel["scheme_code"]].copy()
            if (not deep_all.empty and "Scheme Code" in deep_all.columns)
            else pd.DataFrame()
        )

        sub_tabs = st.tabs([
            "1️⃣ Asset Allocation & Cash",
            "2️⃣ Credit Rating / Market Cap",
            "3️⃣ Sectoral Allocation",
            "4️⃣ Corporate Debt / MM",
            "5️⃣ Govt Securities",
            "6️⃣ Equity / ETF Holdings",
            "7️⃣ Top 10 Changes & Static",
        ])

        with sub_tabs[0]:
            ac_sub = sc_deep[sc_deep["Section"] == "Asset Class"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            ac_tot = append_top_level_total_row(ac_sub, sc_sel["scheme_code"], sc_sel["fund_name"], "Asset Class", pct_tol)
            render_metric_pills(ac_tot)
            st.dataframe(style_audit_df(ac_tot), use_container_width=True, hide_index=True)

            cash_ac = sc_sel["asset_class"].get("Cash & Cash Equivalent", sc_sel["asset_class"].get("Treps/Reverse Repo/Net Current Assets/Cash/Cash Equivalent"))
            cash_mc = sc_sel["market_cap"].get("Cash, Cash Equivalents And Others")
            cash_cr = sc_sel["credit_rating"].get("Cash & Cash Equivalent")
            cash_crore = round((cash_ac / 100.0) * sc_sel["aum_cr"], 2) if (cash_ac is not None and sc_sel["aum_cr"]) else None
            mp = []
            if cash_ac is not None:
                mp.append({"Check Point": "Asset Class Cash / TREPS (%)", "Published": f"{cash_ac:.2f}%", "Implied ₹ Cr": f"₹ {cash_crore:.2f} Cr" if cash_crore is not None else "—", "Status": "PASS"})
            if cash_mc is not None:
                pure_eq = sc_sel["category"] == "Equity"
                mp.append({"Check Point": "Market Cap 'Cash & Others' (%)", "Published": f"{cash_mc:.2f}%", "Implied ₹ Cr": "Includes Debt/Gold (Hybrid)" if not pure_eq else f"Matches Asset Class ({cash_ac:.2f}%)", "Status": "PASS" if (not pure_eq or (cash_ac is not None and abs(cash_ac - cash_mc) <= pct_tol)) else "MISMATCH"})
            if cash_cr is not None:
                mp.append({"Check Point": "Credit Rating 'Cash & Equivalent' (%)", "Published": f"{cash_cr:.2f}%", "Implied ₹ Cr": f"Matches Asset Class ({cash_ac:.2f}%)", "Status": "PASS" if (cash_ac is not None and abs(cash_ac - cash_cr) <= pct_tol) else "MISMATCH"})
            if mp:
                st.markdown("**🔍 Multi-Point Cash / TREPS Consistency Check**")
                st.dataframe(pd.DataFrame(mp), use_container_width=True, hide_index=True)

        with sub_tabs[1]:
            cr_sub = sc_deep[sc_deep["Section"] == "Credit Rating"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            mc_sub = sc_deep[sc_deep["Section"] == "Market Capitalization"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            if not cr_sub.empty:
                cr_tot = append_top_level_total_row(cr_sub, sc_sel["scheme_code"], sc_sel["fund_name"], "Credit Rating", pct_tol)
                render_metric_pills(cr_tot)
                st.dataframe(style_audit_df(cr_tot), use_container_width=True, hide_index=True)
            if not mc_sub.empty:
                mc_tot = append_top_level_total_row(mc_sub, sc_sel["scheme_code"], sc_sel["fund_name"], "Market Capitalization", pct_tol)
                render_metric_pills(mc_tot)
                st.dataframe(style_audit_df(mc_tot), use_container_width=True, hide_index=True)
                if ck_sel == "multicap":
                    ok_mc = all(sc_sel["market_cap"].get(k, 0.0) >= 25.0 for k in ["Large Cap", "Mid Cap", "Small Cap"])
                    st.success("✅ SEBI Multi Cap 25% L/M/S Mandate Verified.") if ok_mc else st.error("❌ SEBI Multi Cap Mandate Breach (<25%)!")
            if cr_sub.empty and mc_sub.empty:
                st.info("ℹ️ Market Cap / Credit Rating chart is scheme category mein applicable nahi hai.")

        with sub_tabs[2]:
            sec_sub = sc_deep[sc_deep["Section"] == "Sector Allocation"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            if not sec_sub.empty:
                eq_p = sc_sel["asset_class"].get("Equity Shares", sc_sel["asset_class"].get("Equity (Hedged)", 100.0))
                es_sum, ps_sum = sec_sub["Excel (%)"].dropna().sum(), sec_sub["PDF (%)"].dropna().sum()
                s_tot = pd.DataFrame([{
                    "Scheme Code": sc_sel["scheme_code"], "Fund Name": sc_sel["fund_name"], "Section": "Sector Allocation",
                    "Item / Security": f"📌 TOTAL (vs Equity Pillar {eq_p:.2f}%)", "Excel (%)": round(es_sum, 2),
                    "PDF (%)": round(ps_sum, 2), "Diff (%)": round(ps_sum - es_sum, 2),
                    "Status": "PASS" if abs(ps_sum - eq_p) <= max(0.08, pct_tol * 2) else "MISMATCH",
                }])
                sec_disp = pd.concat([sec_sub, s_tot], ignore_index=True)
                render_metric_pills(sec_disp)
                st.dataframe(style_audit_df(sec_disp), use_container_width=True, hide_index=True)
            else:
                st.info("ℹ️ Sector Allocation bar chart is scheme mein applicable nahi hai.")

        t10_sub = sc_deep[sc_deep["Section"] == "Top 10 Holdings"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
        if not t10_sub.empty:
            t10_sub["Bucket"] = t10_sub["Item / Security"].apply(lambda x: classify_holding_bucket(x, sc_sel["category"]))
        raw_p = master["portfolios_curr"].get(ck_sel, pd.DataFrame())

        with sub_tabs[3]:
            c_sub = t10_sub[t10_sub["Bucket"] == "Corporate Debt / Money Market"].drop(columns=["Bucket"]) if not t10_sub.empty else pd.DataFrame()
            if not c_sub.empty:
                render_metric_pills(c_sub)
                st.dataframe(style_audit_df(c_sub), use_container_width=True, hide_index=True)
            else:
                st.info("No Corporate Debt / CD / CP in Published Top 10 Holdings.")
            if not raw_p.empty:
                crw = raw_p[raw_p["Asset Type Code"].astype(str).str.strip().isin(["NCD", "CD", "CP"])]
                if not crw.empty:
                    st.dataframe(crw[["Asset Type", "ISIN_code", "Security Name", "% to NAV", "Days to Maturity"]], use_container_width=True, hide_index=True)

        with sub_tabs[4]:
            g_sub = t10_sub[t10_sub["Bucket"] == "Govt Securities"].drop(columns=["Bucket"]) if not t10_sub.empty else pd.DataFrame()
            if not g_sub.empty:
                render_metric_pills(g_sub)
                st.dataframe(style_audit_df(g_sub), use_container_width=True, hide_index=True)
            else:
                st.info("No Govt Securities / SDL / T-Bills in Published Top 10 Holdings.")
            if not raw_p.empty:
                grw = raw_p[raw_p["Asset Type Code"].astype(str).str.strip().isin(["GSE", "TBL"])]
                if not grw.empty:
                    st.dataframe(grw[["Asset Type", "ISIN_code", "Security Name", "% to NAV", "Days to Maturity"]], use_container_width=True, hide_index=True)

        with sub_tabs[5]:
            if not t10_sub.empty:
                d_t10 = t10_sub.drop(columns=["Bucket"])
                render_metric_pills(d_t10)
                st.dataframe(style_audit_df(d_t10), use_container_width=True, hide_index=True)
            else:
                st.info("No Top 10 Holdings found.")

        with sub_tabs[6]:
            chg_sub = sc_deep[sc_deep["Section"].astype(str).str.startswith("Major Changes")].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            if not chg_sub.empty:
                render_metric_pills(chg_sub)
                st.dataframe(style_audit_df(chg_sub), use_container_width=True, hide_index=True)
            st.markdown("**📜 Static / Addendum & Fund Manager Verification**")
            st_rows = [
                {"Field": "Type of Scheme", "PDF Value": sc_sel["type_of_scheme"] or "—"},
                {"Field": "Date of Allotment", "PDF Value": sc_sel["allotment_date"] or "—"},
                {"Field": "Benchmark Index", "PDF Value": sc_sel["benchmark"] or "—"},
                {"Field": "Fund Managers", "PDF Value": fm_sum},
                {"Field": "Footnote Scheme Counts", "PDF Value": ", ".join(f"{k}: {v}" for k, v in sc_sel["footnote_manager_counts"].items()) or "N/A (<6M)"},
                {"Field": "Min Investment", "PDF Value": f"SIP: {sc_sel['min_sip']} | Lumpsum: {sc_sel['min_lumpsum']}"},
                {"Field": "Exit Load", "PDF Value": sc_sel["exit_load"] or "—"},
            ]
            if sc_sel["bse_code"] or sc_sel["nse_symbol"]:
                st_rows.append({"Field": "Exchange Codes", "PDF Value": f"BSE: {sc_sel['bse_code']} | NSE: {sc_sel['nse_symbol']}"})
            st.dataframe(pd.DataFrame(st_rows), use_container_width=True, hide_index=True)

    with tabs[3]:
        ps1, ps2, ps3 = st.tabs(["📊 FY Absolute Return Charts", "🗓️ SIP XIRR Table (Page 2)", "🚀 Scheme Returns Table"])
        with ps1:
            render_metric_pills(audits["fy_df"])
            st.dataframe(style_audit_df(audits["fy_df"]), use_container_width=True, hide_index=True)
        with ps2:
            render_metric_pills(audits["sip_df"])
            st.dataframe(style_audit_df(audits["sip_df"]), use_container_width=True, hide_index=True)
        with ps3:
            render_metric_pills(audits["perf_df"])
            st.dataframe(style_audit_df(audits["perf_df"]), use_container_width=True, hide_index=True)

    with tabs[4]:
        q_df = audits["quant_df"]
        q_flt = st.selectbox("Filter Metrics", ["All Rows", "Only Mismatches", "Only TER", "Only Quants / Duration / Turnover", "Only Riskometer & PRC"])
        dq = q_df.copy()
        if not dq.empty and "Status" in dq.columns and "Metric" in dq.columns:
            if q_flt == "Only Mismatches":
                dq = dq[dq["Status"].astype(str).str.contains("MISMATCH|NOT IN PDF")]
            elif q_flt == "Only TER":
                dq = dq[dq["Metric"].astype(str).str.contains("TER")]
            elif q_flt == "Only Quants / Duration / Turnover":
                dq = dq[dq["Metric"].astype(str).str.contains("Duration|Maturity|Yield|Turnover|Information|Tracking")]
            elif q_flt == "Only Riskometer & PRC":
                dq = dq[dq["Metric"].astype(str).str.contains("Riskometer|PRC|Credit Quality")]
        render_metric_pills(dq)
        st.dataframe(style_audit_df(dq), use_container_width=True, hide_index=True)

    with tabs[5]:
        st.markdown('<div class="section-bar">📥 Download Complete Multi-Sheet Audit Workbook (.xlsx)</div>', unsafe_allow_html=True)
        xlsx_bytes = build_excel_export(audits, pdf_data["report_month_str"])
        safe_m = re.sub(r"[^A-Za-z0-9]+", "_", pdf_data["report_month_str"])
        st.download_button(
            label=f"📥 Download Complete TWC Audit Report ({pdf_data['report_month_str']}).xlsx",
            data=xlsx_bytes,
            file_name=f"The_Wealth_Company_Factsheet_Audit_{safe_m}.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True,
        )
        with st.expander("🔎 View Auto-Detected Excel Sheets Log"):
            for src_log in master["detected_sources"]:
                st.write(f"✔️ `{src_log}`")


if __name__ == "__main__":
    main()
