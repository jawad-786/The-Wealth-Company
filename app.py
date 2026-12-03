import re
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd
import streamlit as st

from excel_reconciler import (
    build_all_audits,
    build_excel_export,
    parse_master_excels,
)
from pdf_engine import canonical_scheme_key, parse_factsheet_pdf

# Clean Executive FinTech Palette (Deep Navy, Royal Blue & Crisp Slate)
NAVY_DARK = "#0F172A"
NAVY_MID = "#1E3A8A"
BLUE_ACCENT = "#2563EB"
SLATE_BG = "#F1F5F9"
CARD_WHITE = "#FFFFFF"
BORDER_LIGHT = "#CBD5E1"
TEXT_MAIN = "#0F172A"
TEXT_MUTED = "#475569"

st.set_page_config(
    page_title="The Wealth Company | Factsheet Audit Engine",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown(
    f"""
    <style>
        /* Top bar & main app background */
        header[data-testid="stHeader"] {{
            background-color: {SLATE_BG} !important;
        }}
        .stApp {{
            background-color: {SLATE_BG} !important;
            color: {TEXT_MAIN} !important;
        }}
        .block-container {{
            padding-top: 2rem !important;
            padding-bottom: 2.5rem !important;
        }}

        /* General readable text without overriding custom white-text components */
        .stApp p, .stApp label, .stApp li, .stMarkdown {{
            color: {TEXT_MAIN};
        }}

        /* Clean White Sidebar + Fully Readable File Uploader Pills */
        section[data-testid="stSidebar"] {{
            background-color: {CARD_WHITE} !important;
            border-right: 1px solid {BORDER_LIGHT} !important;
        }}
        section[data-testid="stSidebar"] h1,
        section[data-testid="stSidebar"] h2,
        section[data-testid="stSidebar"] h3,
        section[data-testid="stSidebar"] label,
        section[data-testid="stSidebar"] p,
        section[data-testid="stSidebar"] span {{
            color: {TEXT_MAIN} !important;
        }}
        section[data-testid="stSidebar"] hr {{
            border-color: #E2E8F0 !important;
            margin: 0.8rem 0 !important;
        }}

        /* Uploader Dropzone */
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] {{
            background-color: #F8FAFC !important;
            border: 1.5px dashed #94A3B8 !important;
            border-radius: 10px !important;
            padding: 10px 12px !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] span,
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] small,
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] div {{
            color: {TEXT_MUTED} !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button {{
            background-color: {BLUE_ACCENT} !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 6px !important;
            font-weight: 600 !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderDropzone"] button span {{
            color: #FFFFFF !important;
        }}

        /* Uploaded File Item Pill (Fixes unreadable dark box in Dark Mode) */
        section[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] {{
            background-color: #EFF6FF !important;
            border: 1px solid #BFDBFE !important;
            border-radius: 8px !important;
            padding: 6px 10px !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] div,
        section[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] span,
        section[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] small {{
            color: {NAVY_DARK} !important;
            font-weight: 600 !important;
        }}
        section[data-testid="stSidebar"] [data-testid="stFileUploaderFile"] svg {{
            fill: {BLUE_ACCENT} !important;
            color: {BLUE_ACCENT} !important;
        }}

        /* Inputs, Dropdowns & Action Buttons */
        section[data-testid="stSidebar"] input,
        div[data-baseweb="select"] > div {{
            background-color: {CARD_WHITE} !important;
            color: {TEXT_MAIN} !important;
            border: 1px solid {BORDER_LIGHT} !important;
            border-radius: 8px !important;
        }}
        div[data-baseweb="select"] span,
        div[data-baseweb="select"] div,
        ul[data-baseweb="menu"] li {{
            color: {TEXT_MAIN} !important;
        }}
        .stButton > button {{
            background-color: {CARD_WHITE} !important;
            color: {NAVY_MID} !important;
            border: 1px solid #93C5FD !important;
            border-radius: 8px !important;
            font-weight: 700 !important;
        }}
        .stDownloadButton > button {{
            background: linear-gradient(135deg, {BLUE_ACCENT}, {NAVY_MID}) !important;
            color: #FFFFFF !important;
            border: none !important;
            border-radius: 8px !important;
            font-weight: 700 !important;
            padding: 0.65rem 1.2rem !important;
        }}
        .stDownloadButton > button p, .stDownloadButton > button span {{
            color: #FFFFFF !important;
        }}

        /* Sidebar Upload Status Card */
        .upload-tracker {{
            background: #EFF6FF;
            border: 1px solid #93C5FD;
            border-left: 4px solid {BLUE_ACCENT};
            border-radius: 8px;
            padding: 10px 12px;
            margin-bottom: 12px;
            font-size: 0.84rem;
            color: {NAVY_DARK} !important;
        }}

        /* Executive Hero Banner (High-Contrast White on Deep Navy) */
        .stApp .twc-hero {{
            background: linear-gradient(135deg, {NAVY_DARK} 0%, {NAVY_MID} 100%) !important;
            padding: 22px 28px;
            border-radius: 14px;
            box-shadow: 0 8px 20px rgba(15, 23, 42, 0.12);
            margin-bottom: 18px;
            border: 1px solid #1E40AF;
        }}
        .stApp .twc-hero h1 {{
            margin: 0 !important;
            font-size: 1.65rem !important;
            font-weight: 800 !important;
            color: #FFFFFF !important;
            letter-spacing: -0.01em;
        }}
        .stApp .twc-hero p {{
            margin: 6px 0 0 0 !important;
            font-size: 0.93rem !important;
            color: #DBEAFE !important;
            font-weight: 500;
        }}

        /* Crisp White KPI Cards */
        .kpi-strip {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(185px, 1fr));
            gap: 14px;
            margin-bottom: 18px;
        }}
        .kpi-card {{
            background: {CARD_WHITE};
            border: 1px solid #E2E8F0;
            border-top: 4px solid {BLUE_ACCENT};
            border-radius: 12px;
            padding: 14px 16px;
            box-shadow: 0 2px 8px rgba(15, 23, 42, 0.05);
        }}
        .kpi-label {{
            font-size: 0.72rem;
            text-transform: uppercase;
            letter-spacing: 0.04em;
            color: #64748B !important;
            font-weight: 700;
        }}
        .kpi-val {{
            font-size: 1.25rem;
            font-weight: 800;
            color: {NAVY_DARK} !important;
            margin-top: 4px;
        }}
        .kpi-sub {{
            font-size: 0.75rem;
            color: #64748B !important;
            margin-top: 3px;
        }}

        /* Status Summary Pills */
        .pill-row {{
            display: flex;
            flex-wrap: wrap;
            gap: 10px;
            margin: 8px 0 14px 0;
        }}
        .metric-pill {{
            padding: 6px 14px;
            border-radius: 999px;
            font-size: 0.83rem;
            font-weight: 700;
        }}
        .pill-total {{ background: #E2E8F0; color: {NAVY_DARK} !important; }}
        .pill-pass  {{ background: #DCFCE7; color: #166534 !important; border: 1px solid #86EFAC; }}
        .pill-fail  {{ background: #FEE2E2; color: #991B1B !important; border: 1px solid #FCA5A5; }}
        .pill-pend  {{ background: #FEF3C7; color: #92400E !important; border: 1px solid #FDE68A; }}

        /* Scheme Summary Card & Section Header */
        .scheme-banner {{
            background: {CARD_WHITE};
            border: 1px solid #CBD5E1;
            border-left: 5px solid {BLUE_ACCENT};
            border-radius: 12px;
            padding: 16px 20px;
            margin-bottom: 16px;
            box-shadow: 0 2px 6px rgba(15, 23, 42, 0.04);
        }}
        .section-bar {{
            background: #EFF6FF;
            color: {NAVY_MID} !important;
            border: 1px solid #BFDBFE;
            border-left: 5px solid {BLUE_ACCENT};
            padding: 9px 15px;
            border-radius: 8px;
            font-weight: 700;
            font-size: 0.95rem;
            margin: 12px 0 10px 0;
        }}

        /* Clean Modern Tabs (Zero Horizontal Cut-off) */
        div[data-baseweb="tab-list"] {{
            gap: 8px;
            background-color: #E2E8F0;
            padding: 6px;
            border-radius: 10px;
            flex-wrap: wrap !important;
        }}
        div[data-baseweb="tab-highlight"] {{
            display: none !important;
        }}
        button[data-baseweb="tab"] {{
            background-color: {CARD_WHITE} !important;
            border-radius: 8px !important;
            padding: 8px 14px !important;
            font-weight: 700 !important;
            font-size: 0.86rem !important;
            color: #334155 !important;
            border: 1px solid #CBD5E1 !important;
        }}
        button[data-baseweb="tab"] p,
        button[data-baseweb="tab"] span {{
            color: #334155 !important;
            font-weight: 700 !important;
        }}
        button[data-baseweb="tab"][aria-selected="true"] {{
            background: {BLUE_ACCENT} !important;
            color: #FFFFFF !important;
            border-color: {NAVY_MID} !important;
            box-shadow: 0 2px 6px rgba(37, 99, 235, 0.28);
        }}
        button[data-baseweb="tab"][aria-selected="true"] p,
        button[data-baseweb="tab"][aria-selected="true"] span {{
            color: #FFFFFF !important;
        }}

        /* Force Light Crisp Dataframes (Glide Data Grid Canvas Variables) */
        [data-testid="stDataFrame"] {{
            --gdg-bg-cell: #FFFFFF !important;
            --gdg-bg-cell-medium: #F8FAFC !important;
            --gdg-bg-header: #E2E8F0 !important;
            --gdg-bg-header-has-focus: #CBD5E1 !important;
            --gdg-bg-header-hovered: #CBD5E1 !important;
            --gdg-text-dark: #0F172A !important;
            --gdg-text-medium: #334155 !important;
            --gdg-text-light: #64748B !important;
            --gdg-text-header: #0F172A !important;
            --gdg-border-color: #E2E8F0 !important;
            --gdg-horizontal-border-color: #E2E8F0 !important;
            border: 1px solid #CBD5E1 !important;
            border-radius: 10px !important;
            overflow: hidden !important;
            background-color: #FFFFFF !important;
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
            <span class="metric-pill pill-total">📊 Total Rows: {total}</span>
            <span class="metric-pill pill-pass">✅ Passed: {passed}</span>
            <span class="metric-pill pill-fail">❌ Mismatches: {failed}</span>
            <span class="metric-pill pill-pend">⏳ Pending / NA: {pending}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )


def safe_2dec(val):
    if val is None or pd.isna(val):
        return "—"
    if isinstance(val, (int, float, np.integer, np.floating)):
        v = 0.0 if abs(float(val)) < 1e-9 else float(val)
        return f"{v:.2f}"
    return str(val)


def style_audit_df(df: pd.DataFrame):
    """Applies explicit light-mode zebra cell colors so tables stay 100% crisp even in Dark Mode browsers."""
    if df is None or df.empty:
        empty_df = pd.DataFrame({"Status Info": ["No rows to display for the current filter."]})
        return empty_df.style.map(lambda _: "background-color: #FFFFFF; color: #475569;")

    df_clean = df.reset_index(drop=True)

    def style_rows(row):
        row_joined = " ".join(str(x) for x in row.values)
        if "📌 TOTAL" in row_joined:
            return ["background-color: #DBEAFE; color: #1E3A8A; font-weight: 800;"] * len(row)
        bg = "#FFFFFF" if (row.name % 2 == 0) else "#F8FAFC"
        return [f"background-color: {bg}; color: #0F172A;"] * len(row)

    def highlight_status(val):
        s = str(val).upper()
        if s in {"PASS", "MATCH"}:
            return "background-color: #DCFCE7; color: #166534; font-weight: 700;"
        if any(k in s for k in ["MISMATCH", "FAIL", "NOT IN PDF"]):
            return "background-color: #FEE2E2; color: #991B1B; font-weight: 700;"
        if any(k in s for k in ["PENDING", "WARNING", "NA"]):
            return "background-color: #FEF3C7; color: #92400E; font-weight: 700;"
        return "background-color: #FFFFFF; color: #0F172A;"

    styler = df_clean.style.apply(style_rows, axis=1)
    if "Status" in df_clean.columns:
        styler = styler.map(highlight_status, subset=["Status"])
    num_fmt = {col: safe_2dec for col in ["Excel (%)", "PDF (%)", "Diff (%)", "% to NAV"] if col in df_clean.columns}
    if num_fmt:
        styler = styler.format(num_fmt)
    return styler


def append_top_level_total_row(df_sub: pd.DataFrame, code: str, fname: str, sec: str, tol: float) -> pd.DataFrame:
    if df_sub is None or df_sub.empty or "Excel (%)" not in df_sub.columns:
        return df_sub
    ex_sum = df_sub["Excel (%)"].dropna().sum() if df_sub["Excel (%)"].notna().any() else None
    pd_sum = df_sub["PDF (%)"].dropna().sum() if df_sub["PDF (%)"].notna().any() else None
    pd_ok = pd_sum is not None and abs(pd_sum - 100.0) <= max(0.06, tol)
    ex_ok = True if ex_sum is None else abs(ex_sum - 100.0) <= max(0.06, tol)
    st_tot = "PASS" if (pd_ok and ex_ok) else "MISMATCH"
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
            <h1>📊 The Wealth Company Mutual Fund — Factsheet Audit Engine</h1>
            <p>100% Section-Scoped Monthly PDF vs. Master Excel Reconciliation  •  Dynamic New-Fund Auto-Discovery</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.sidebar:
        st.markdown("### 📂 Monthly Audit Inputs")
        status_placeholder = st.empty()

        pdf_file = st.file_uploader("1️⃣ Published Factsheet PDF", type=["pdf"], key="up_pdf")

        st.markdown("---")
        st.markdown("### 📊 Master Excel Uploaders")

        xl_nav_aum_ter = st.file_uploader("2️⃣ NAV, AUM, AAUM & TER Master", type=["xlsx", "xls"], key="up_nav_aum_ter")
        xl_top10_chg = st.file_uploader("3️⃣ Top 10 Holdings & Portfolio Changes", type=["xlsx", "xls"], key="up_top10_chg")
        xl_sectors_ac = st.file_uploader("4️⃣ Top 10 Sectors & Asset Class", type=["xlsx", "xls"], key="up_sectors_ac")
        xl_mcap = st.file_uploader("5️⃣ Market Capitalization (mCAP) Data", type=["xlsx", "xls"], key="up_mcap")
        xl_quants = st.file_uploader("6️⃣ Quants Master (Duration, YTM, Turnover)", type=["xlsx", "xls"], key="up_quants")
        xl_fy_charts = st.file_uploader("7️⃣ Financial Year (FY) Charts", type=["xlsx", "xls"], key="up_fy")
        xl_sip = st.file_uploader("8️⃣ SIP Performance (XIRR) Format", type=["xlsx", "xls"], key="up_sip")
        xl_extra = st.file_uploader("➕ Performance / Extra / Addendum Excel (Optional)", type=["xlsx", "xls"], accept_multiple_files=True, key="up_extra")

        single_slots = [
            ("NAV/AUM/TER", xl_nav_aum_ter), ("Top 10 & Changes", xl_top10_chg),
            ("Sectors & Asset Class", xl_sectors_ac), ("mCAP Data", xl_mcap),
            ("Quants Master", xl_quants), ("FY Charts", xl_fy_charts), ("SIP Format", xl_sip),
        ]
        uploaded_cnt = sum(1 for _, f in single_slots if f is not None)
        pdf_badge = "✅ PDF Ready" if pdf_file else "⏳ PDF Pending"
        status_placeholder.markdown(
            f'<div class="upload-tracker"><b>Status:</b> {pdf_badge}<br><b>Excel Loaded:</b> {uploaded_cnt} / 7 Core Files</div>',
            unsafe_allow_html=True,
        )

        st.markdown("---")
        st.markdown("### ⚙️ Tolerance Settings")
        pct_tol = st.slider("Percentage / Cr / Ratio Tolerance (±%)", 0.00, 0.10, 0.02, 0.01, format="%.2f%%")
        nav_tol = st.select_slider("4-Decimal NAV Tolerance (±)", options=[0.0000, 0.0001, 0.0002, 0.0005, 0.0010], value=0.0001)
        st.markdown("---")
        excluded_input = st.text_input("🚫 Exclude Schemes (comma-separated)", value="")

    excel_payloads: List[Tuple[str, bytes]] = []
    for _, f_obj in single_slots:
        if f_obj is not None:
            excel_payloads.append((f_obj.name, f_obj.getvalue()))
    for ef in (xl_extra or []):
        excel_payloads.append((ef.name, ef.getvalue()))

    if not pdf_file:
        st.info(
            "👈 **Getting Started:** Upload the **1️⃣ Published Factsheet PDF** and your monthly Master Excel files (**2️⃣–8️⃣**) in the left sidebar to begin automated reconciliation and SEBI QA checks."
        )
        return

    with st.spinner("🔍 Scanning Factsheet PDF (2-Page Spreads, Charts, Page-2 Changes & SIP)..."):
        pdf_data = parse_factsheet_pdf(pdf_file.getvalue())

    excluded_keys = {canonical_scheme_key(tok) for tok in excluded_input.split(",") if tok.strip()}
    if excluded_keys:
        pdf_data["scheme_order"] = [k for k in pdf_data["scheme_order"] if k not in excluded_keys]
        pdf_data["schemes"] = {k: v for k, v in pdf_data["schemes"].items() if k not in excluded_keys}

    schemes, order = pdf_data["schemes"], pdf_data["scheme_order"]
    if not order:
        st.error("⚠️ No 'The Wealth Company' scheme pages were detected in the uploaded PDF.")
        return

    target_iso = pdf_data["report_dt"].isoformat() if pdf_data["report_dt"] else None

    with st.spinner("📊 Mapping Master Excel Sheets & Running Reconciliation..."):
        master = parse_master_excels(excel_payloads, target_iso)
        audits: Dict[str, pd.DataFrame] = build_all_audits(pdf_data, master, pct_tol=pct_tol, nav_tol=nav_tol)

    all_dfs = [
        audits["nav_df"], audits["aum_df"], audits["perf_df"], audits["fy_df"], audits["sip_df"],
        audits["quant_df"], audits["deep_df"], audits.get("changes_df", pd.DataFrame()),
        audits.get("internal_df", pd.DataFrame()),
    ]
    valid_dfs = [d for d in all_dfs if d is not None and not d.empty and "Status" in d.columns]
    total_checks = sum(len(d) for d in valid_dfs)
    total_pass = sum(int(d["Status"].astype(str).str.upper().isin(["PASS", "MATCH"]).sum()) for d in valid_dfs)
    total_fail = sum(int(d["Status"].astype(str).str.upper().str.contains("MISMATCH|FAIL|NOT IN PDF").sum()) for d in valid_dfs)
    total_warn = sum(int(d["Status"].astype(str).str.upper().str.contains("WARNING").sum()) for d in valid_dfs)

    st.markdown(
        f"""
        <div class="kpi-strip">
            <div class="kpi-card">
                <div class="kpi-label">Reporting Period</div>
                <div class="kpi-val">{pdf_data['report_month_str']}</div>
                <div class="kpi-sub">{pdf_data['total_pages']} PDF Pages Scanned</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Active Schemes</div>
                <div class="kpi-val">{len(order)} Schemes</div>
                <div class="kpi-sub">Auto-Discovered 2-Page Spreads</div>
            </div>
            <div class="kpi-card">
                <div class="kpi-label">Excel Workbooks</div>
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
                <div class="kpi-val" style="color: {'#166534' if total_fail == 0 else '#DC2626'} !important;">
                    {total_pass} Pass / {total_fail} Fail
                </div>
                <div class="kpi-sub">{total_checks} Points • {total_warn} Warnings</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tabs = st.tabs([
        "📈 1. NAV Audit",
        "💰 2. AUM & Charts",
        "📑 3. Scheme Deep Audit",
        "🚀 4. Returns, FY & SIP",
        "⏱️ 5. TER, Quants & Risk",
        "🛡️ 6. SEBI & Internal QA",
        "📥 7. Export Excel",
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
            if st.button("⬅️ Previous", use_container_width=True):
                st.session_state.sel_scheme_idx = (st.session_state.sel_scheme_idx - 1) % len(order)
        with nc3:
            if st.button("Next ➡️", use_container_width=True):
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
                <div style="display:flex; justify-content:space-between; flex-wrap:wrap; gap:8px; align-items:center;">
                    <div>
                        <span style="color:{NAVY_DARK}; font-size:1.12rem; font-weight:800;">{sc_sel['scheme_code']} — {sc_sel['fund_name']}</span>
                        &nbsp;<span style="background:{BLUE_ACCENT}; color:#FFFFFF !important; padding:3px 10px; border-radius:999px; font-size:0.76rem; font-weight:700;">{sc_sel['category']}</span>
                    </div>
                    <div style="font-weight:700; color:{NAVY_MID}; font-size:0.86rem;">
                        📄 Pages: {pg_str} &nbsp;|&nbsp; 📅 Allotment: {sc_sel['allotment_date'] or '—'} ({sc_sel['age_months'] or 0:.1f}M)
                    </div>
                </div>
                <div style="margin-top:10px; font-size:0.88rem; color:{TEXT_MAIN}; line-height:1.6;">
                    <b>AUM ({sc_sel['aum_date']}):</b> ₹ {sc_sel['aum_cr']} Cr &nbsp;•&nbsp;
                    <b>AAUM ({sc_sel['aaum_date']}):</b> ₹ {sc_sel['aaum_cr']} Cr &nbsp;•&nbsp;
                    <b>TER (Reg / Dir):</b> {sc_sel['ter_regular_raw'] or '—'} / {sc_sel['ter_direct_raw'] or '—'} &nbsp;•&nbsp;
                    <b>Riskometer:</b> {sc_sel['scheme_riskometer']} / {sc_sel['benchmark_riskometer']}
                </div>
                <div style="margin-top:4px; font-size:0.84rem; color:{TEXT_MUTED};">
                    <b>Fund Manager(s):</b> {fm_sum} &nbsp;•&nbsp; <b>Benchmark:</b> {sc_sel['benchmark'] or '—'}
                </div>
                <div style="margin-top:4px; font-size:0.83rem; color:{NAVY_MID}; font-weight:600;">
                    <b>Published NAVs:</b> {nav_prev or '—'}
                </div>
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
            "1️⃣ Asset Allocation",
            "2️⃣ Rating & Market Cap",
            "3️⃣ Sectors",
            "4️⃣ Corp Debt / MM",
            "5️⃣ Govt Securities",
            "6️⃣ Top 10 Holdings",
            "7️⃣ Portfolio Changes & Static",
        ])

        with sub_tabs[0]:
            ac_sub = sc_deep[sc_deep["Section"] == "Asset Class"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            ac_tot = append_top_level_total_row(ac_sub, sc_sel["scheme_code"], sc_sel["fund_name"], "Asset Class", pct_tol)
            render_metric_pills(ac_tot)
            st.dataframe(style_audit_df(ac_tot), use_container_width=True, hide_index=True)

            cash_ac = sc_sel["asset_class"].get("Cash & Cash Equivalent", sc_sel["asset_class"].get("Treps/Reverse Repo/Net Current Assets/Cash/Cash Equivalent"))
            eq_pillar = sc_sel["asset_class"].get("Equity Shares", sc_sel["asset_class"].get("Equity (Hedged)"))
            cash_mc = sc_sel["market_cap"].get("Cash, Cash Equivalents And Others")
            cash_cr = sc_sel["credit_rating"].get("Cash & Cash Equivalent")
            cash_crore = round((cash_ac / 100.0) * sc_sel["aum_cr"], 2) if (cash_ac is not None and sc_sel["aum_cr"]) else None
            mp = []
            if cash_ac is not None:
                mp.append({"Check Point": "Asset Class Cash / TREPS (%)", "Published": f"{cash_ac:.2f}%", "Implied ₹ Cr": f"₹ {cash_crore:.2f} Cr" if cash_crore is not None else "—", "Status": "PASS"})
            if cash_mc is not None:
                pure_eq = sc_sel["category"] == "Equity"
                if pure_eq:
                    mc_ok = cash_ac is not None and abs(cash_ac - cash_mc) <= pct_tol
                    mc_note = f"Matches Asset Class ({cash_ac:.2f}%)" if cash_ac is not None else "Asset Class Cash N/A"
                else:
                    exp_non_eq = round(100.0 - eq_pillar, 2) if eq_pillar is not None else None
                    mc_ok = exp_non_eq is not None and abs(cash_mc - exp_non_eq) <= max(0.05, pct_tol)
                    mc_note = (
                        f"Matches Non-Equity Pillar (100% - {eq_pillar:.2f}% = {exp_non_eq:.2f}%)"
                        if exp_non_eq is not None
                        else "Equity Pillar N/A"
                    )
                mp.append({"Check Point": "Market Cap 'Cash & Others' (%)", "Published": f"{cash_mc:.2f}%", "Implied ₹ Cr": mc_note, "Status": "PASS" if mc_ok else "MISMATCH"})
            if cash_cr is not None:
                mp.append({"Check Point": "Credit Rating 'Cash & Equivalent' (%)", "Published": f"{cash_cr:.2f}%", "Implied ₹ Cr": f"Matches Asset Class ({cash_ac:.2f}%)" if cash_ac is not None else "—", "Status": "PASS" if (cash_ac is not None and abs(cash_ac - cash_cr) <= pct_tol) else "MISMATCH"})
            if mp:
                st.markdown('<div class="section-bar">🔍 Multi-Point Cash / TREPS Consistency Check</div>', unsafe_allow_html=True)
                st.dataframe(style_audit_df(pd.DataFrame(mp)), use_container_width=True, hide_index=True)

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
                    st.success("✅ SEBI Multi Cap Mandate Verified (>=25% each in Large / Mid / Small Cap).") if ok_mc else st.error("❌ SEBI Multi Cap Mandate Breach (<25%)!")
                elif ck_sel == "smallcap":
                    sv = sc_sel["market_cap"].get("Small Cap", 0.0)
                    st.success(f"✅ SEBI Small Cap Mandate Verified ({sv:.2f}% >= 65%).") if sv >= 65.0 else st.error(f"❌ SEBI Small Cap Mandate Breach ({sv:.2f}% < 65%)!")
                elif ck_sel == "midcap":
                    mv = sc_sel["market_cap"].get("Mid Cap", 0.0)
                    st.success(f"✅ SEBI Mid Cap Mandate Verified ({mv:.2f}% >= 65%).") if mv >= 65.0 else st.error(f"❌ SEBI Mid Cap Mandate Breach ({mv:.2f}% < 65%)!")
                elif ck_sel == "largemidcap":
                    lv, mv = sc_sel["market_cap"].get("Large Cap", 0.0), sc_sel["market_cap"].get("Mid Cap", 0.0)
                    st.success(f"✅ SEBI Large & Mid Cap Mandate Verified (Large {lv:.2f}% & Mid {mv:.2f}% >= 35%).") if (lv >= 35.0 and mv >= 35.0) else st.error(f"❌ SEBI Large & Mid Cap Mandate Breach (Large {lv:.2f}%, Mid {mv:.2f}%)!")
            if cr_sub.empty and mc_sub.empty:
                st.info("ℹ️ Market Cap / Credit Rating chart is not applicable for this scheme category.")

        with sub_tabs[2]:
            sec_sub = sc_deep[sc_deep["Section"] == "Sector Allocation"].copy() if (not sc_deep.empty and "Section" in sc_deep.columns) else pd.DataFrame()
            if not sec_sub.empty:
                eq_p = sc_sel["asset_class"].get("Equity Shares", sc_sel["asset_class"].get("Equity (Hedged)"))
                es_sum = sec_sub["Excel (%)"].dropna().sum() if sec_sub["Excel (%)"].notna().any() else None
                ps_sum = sec_sub["PDF (%)"].dropna().sum() if sec_sub["PDF (%)"].notna().any() else None
                eq_lbl = f"{eq_p:.2f}%" if eq_p is not None else "N/A"
                sec_ok = (eq_p is not None and ps_sum is not None and abs(ps_sum - eq_p) <= max(0.08, pct_tol * 2))
                s_tot = pd.DataFrame([{
                    "Scheme Code": sc_sel["scheme_code"], "Fund Name": sc_sel["fund_name"], "Section": "Sector Allocation",
                    "Item / Security": f"📌 TOTAL (vs Equity Pillar {eq_lbl})",
                    "Excel (%)": round(es_sum, 2) if es_sum is not None else None,
                    "PDF (%)": round(ps_sum, 2) if ps_sum is not None else None,
                    "Diff (%)": round(ps_sum - (es_sum if es_sum is not None else (eq_p or 0.0)), 2) if ps_sum is not None else None,
                    "Status": "PASS" if sec_ok else ("PENDING (EXCEL N/A)" if eq_p is None else "MISMATCH"),
                }])
                sec_disp = pd.concat([sec_sub, s_tot], ignore_index=True)
                render_metric_pills(sec_disp)
                st.dataframe(style_audit_df(sec_disp), use_container_width=True, hide_index=True)
            else:
                st.info("ℹ️ Sector Allocation bar chart is not applicable for this scheme.")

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
                    st.markdown('<div class="section-bar">📋 Full Portfolio Corporate Debt / Money Market Instruments</div>', unsafe_allow_html=True)
                    st.dataframe(style_audit_df(crw[["Asset Type", "ISIN_code", "Security Name", "% to NAV", "Days to Maturity"]]), use_container_width=True, hide_index=True)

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
                    st.markdown('<div class="section-bar">🏛️ Full Portfolio Govt Securities & Treasury Bills</div>', unsafe_allow_html=True)
                    st.dataframe(style_audit_df(grw[["Asset Type", "ISIN_code", "Security Name", "% to NAV", "Days to Maturity"]]), use_container_width=True, hide_index=True)

        with sub_tabs[5]:
            if not t10_sub.empty:
                d_t10 = t10_sub.drop(columns=["Bucket"])
                render_metric_pills(d_t10)
                st.dataframe(style_audit_df(d_t10), use_container_width=True, hide_index=True)
            else:
                st.info("No Top 10 Holdings found.")

        with sub_tabs[6]:
            st.markdown('<div class="section-bar">🔄 Page 2 — Major Changes w.r.t. Previous Month (Added vs. Deleted / Reduced)</div>', unsafe_allow_html=True)
            all_chg = audits.get("changes_df", pd.DataFrame())
            chg_sub = (
                all_chg[all_chg["Scheme Code"] == sc_sel["scheme_code"]].drop(columns=["Scheme Code", "Fund Name"]).copy()
                if (not all_chg.empty and "Scheme Code" in all_chg.columns)
                else pd.DataFrame()
            )
            if not chg_sub.empty:
                render_metric_pills(chg_sub)
                st.dataframe(style_audit_df(chg_sub), use_container_width=True, hide_index=True)
            else:
                st.info("No Major Portfolio Changes found for this scheme.")

            st.markdown('<div class="section-bar">📜 Static / Addendum & Fund Manager Verification</div>', unsafe_allow_html=True)
            st_rows = [
                {"Field": "Type of Scheme", "PDF Value": sc_sel["type_of_scheme"] or "—"},
                {"Field": "Date of Allotment", "PDF Value": sc_sel["allotment_date"] or "—"},
                {"Field": "Benchmark Index", "PDF Value": sc_sel["benchmark"] or "—"},
                {"Field": "Fund Managers", "PDF Value": fm_sum},
                {"Field": "Footnote Scheme Counts", "PDF Value": ", ".join(f"{k}: {v} schemes" for k, v in sc_sel["footnote_manager_counts"].items()) or "N/A (<6M)"},
                {"Field": "Min Investment", "PDF Value": f"SIP: {sc_sel['min_sip'] or '—'} | Lumpsum: {sc_sel['min_lumpsum'] or '—'}"},
                {"Field": "Exit Load", "PDF Value": sc_sel["exit_load"] or "—"},
            ]
            if sc_sel["bse_code"] or sc_sel["nse_symbol"]:
                st_rows.append({"Field": "Exchange Codes", "PDF Value": f"BSE: {sc_sel['bse_code']} | NSE: {sc_sel['nse_symbol']}"})
            st.dataframe(style_audit_df(pd.DataFrame(st_rows)), use_container_width=True, hide_index=True)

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
        st.markdown(
            '<div class="section-bar">🛡️ SEBI Category Mandates, Mathematical Sanity, Cross-Scheme & PDF Hygiene QA</div>',
            unsafe_allow_html=True,
        )
        qa_df = audits.get("internal_df", pd.DataFrame())
        qa_flt = st.selectbox(
            "Filter QA Checks",
            [
                "All Checks",
                "Only Failures / Mismatches",
                "Only Warnings",
                "SEBI Mandates",
                "Math Sanity & Date Consistency",
                "Cross-Scheme Audit",
                "PDF Hygiene & Disclosure Sync",
            ],
            key="qa_flt",
        )
        disp_qa = qa_df.copy()
        if not disp_qa.empty and "Status" in disp_qa.columns and "Category" in disp_qa.columns:
            if qa_flt == "Only Failures / Mismatches":
                disp_qa = disp_qa[disp_qa["Status"].astype(str).str.contains("MISMATCH|FAIL")]
            elif qa_flt == "Only Warnings":
                disp_qa = disp_qa[disp_qa["Status"].astype(str).str.contains("WARNING")]
            elif qa_flt == "SEBI Mandates":
                disp_qa = disp_qa[disp_qa["Category"].astype(str).str.contains("SEBI")]
            elif qa_flt == "Math Sanity & Date Consistency":
                disp_qa = disp_qa[disp_qa["Category"].astype(str).str.contains("Math Sanity|Date Consistency")]
            elif qa_flt == "Cross-Scheme Audit":
                disp_qa = disp_qa[disp_qa["Category"].astype(str).str.contains("Cross-Scheme")]
            elif qa_flt == "PDF Hygiene & Disclosure Sync":
                disp_qa = disp_qa[disp_qa["Category"].astype(str).str.contains("Hygiene|Formatting|Disclosure|Sanity Alert")]
        render_metric_pills(disp_qa)
        st.dataframe(style_audit_df(disp_qa), use_container_width=True, hide_index=True)

    with tabs[6]:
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
