import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import openpyxl
import pandas as pd
import streamlit as st

from pdf_engine import canonical_scheme_key, parse_date_flexible, safe_float

# Executive FinTech Navy / Royal Blue Palette (aligned with app.py)
BRAND_PRIMARY = "#1E3A8A"
BRAND_DARK = "#0F172A"
BRAND_IVORY = "#F8FAFC"


def clean_security_name(name: Any) -> str:
    if name is None:
        return ""
    s = str(name).strip().lower().replace("/unifb06", "st")
    for pat, rep in [
        (r"\blimited\b", "ltd"),
        (r"\bcompany\b", "co"),
        (r"\bservices\b", "ser"),
        (r"\bfinancial\b", "fin"),
        (r"\bsecurities\b", "sec"),
        (r"\bconsumer\b", "cons"),
        (r"\belectricals?\b", "elec"),
        (r"\bgrowth\b", ""),
    ]:
        s = re.sub(pat, rep, s)
    return re.sub(r"[^a-z0-9%.]+", " ", s).strip()


def securities_match(a: str, b: str) -> bool:
    ca, cb = clean_security_name(a), clean_security_name(b)
    if not ca or not cb:
        return False
    if ca == cb or ca in cb or cb in ca:
        return True
    dt_a = re.findall(r"\d{2}-[a-z]{3}-\d{4}", str(a).lower())
    dt_b = re.findall(r"\d{2}-[a-z]{3}-\d{4}", str(b).lower())
    cpn_a, cpn_b = re.findall(r"\d+\.\d+%", str(a)), re.findall(r"\d+\.\d+%", str(b))
    if dt_a and dt_b and dt_a[0] == dt_b[0]:
        if cpn_a and cpn_b:
            return cpn_a[0] == cpn_b[0]
        if set(ca.split()) & set(cb.split()):
            return True
    ta = [w for w in ca.split() if w not in {"ltd", "co", "india", "the"}]
    tb = [w for w in cb.split() if w not in {"ltd", "co", "india", "the"}]
    return bool(ta and tb and ta[0] == tb[0] and len(set(ta) & set(tb)) >= min(2, len(ta), len(tb)))


def normalize_plan_label(plan_str: str, canon_key: str) -> str:
    if canon_key == "goldetf":
        return "Single / Growth"
    s = str(plan_str).strip().lower()
    side = "Direct" if "direct" in s else ("Regular" if "regular" in s else "Other")
    opt = (
        "Daily IDCW" if "daily" in s else
        "Weekly IDCW" if "weekly" in s else
        "Monthly IDCW" if "monthly" in s else
        "IDCW" if ("dividend" in s or "idcw" in s) else "Growth"
    )
    return f"{side} - {opt}"


def normalize_manager_name(name: str) -> str:
    s = re.sub(r"\(.*?\)", "", str(name)).strip()
    return re.sub(r"\s+", " ", s)


def normalize_aum_to_crore(val: float, col_name: str) -> float:
    cl = str(col_name).lower()
    if "lakh" in cl or "lac" in cl:
        return val / 100.0
    if "crore" in cl or re.search(r"\bcr\.?\b", cl):
        return val
    if any(k in cl for k in ["rs", "inr", "rupee", "amount"]):
        return val / 1e7 if abs(val) > 100000 else val
    return val / 1e7 if abs(val) > 100000 else val


def infer_fytd_label(target_dt: Optional[datetime]) -> str:
    if not target_dt:
        return "FY 26-27"
    fy_start = target_dt.year if target_dt.month >= 4 else target_dt.year - 1
    return f"FY {fy_start % 100:02d}-{(fy_start + 1) % 100:02d}"


def sheet_has_pct_number_format(fbytes: bytes, sname: str) -> bool:
    """Checks openpyxl cell number_format for '%' on .xlsx sheets so small % values (e.g. 0.17%) scale accurately."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(fbytes), read_only=True, data_only=True)
        try:
            if sname not in wb.sheetnames:
                return False
            ws = wb[sname]
            pct_cnt = 0
            num_cnt = 0
            for r_idx, row in enumerate(ws.iter_rows(max_row=80, max_col=20)):
                if r_idx == 0:
                    continue
                for cell in row:
                    if isinstance(cell.value, (int, float)):
                        num_cnt += 1
                        if cell.number_format and "%" in str(cell.number_format):
                            pct_cnt += 1
            return num_cnt > 0 and (pct_cnt / num_cnt) >= 0.4
        finally:
            wb.close()
    except Exception:
        return False


def detect_pct_scale(values: List[float], has_pct_fmt: bool = False) -> float:
    """Sheet-wide percentage scale detector (avoids per-cell <= 1.5 false-scaling bugs)."""
    if has_pct_fmt:
        return 100.0
    clean = [abs(v) for v in values if v is not None and not np.isnan(v)]
    if not clean:
        return 1.0
    # Decimal returns/weights (e.g. 0.0417, 0.2813) stay <= 1.05 across the entire block
    if max(clean) <= 1.05 and any(0.0 < v < 0.85 for v in clean):
        return 100.0
    return 1.0


def pick_target_and_prev_dates(dates_series: pd.Series, target_dt: Optional[datetime]) -> Tuple[Any, Any]:
    raw_vals = dates_series.dropna().unique().tolist()
    parsed: List[Tuple[datetime, Any]] = []
    for rv in raw_vals:
        if isinstance(rv, (datetime, pd.Timestamp)):
            parsed.append((pd.Timestamp(rv).to_pydatetime(), rv))
        else:
            dt = parse_date_flexible(str(rv))
            if dt:
                parsed.append((dt, rv))
    if not parsed:
        return (raw_vals[-1] if raw_vals else None, raw_vals[-2] if len(raw_vals) > 1 else None)
    parsed.sort(key=lambda x: x[0])
    if target_dt:
        same_ym = [p for p in parsed if (p[0].year, p[0].month) == (target_dt.year, target_dt.month)]
        if same_ym:
            c_dt, c_raw = same_ym[-1]
            earlier = [p for p in parsed if (p[0].year, p[0].month) < (c_dt.year, c_dt.month)]
            return c_raw, (earlier[-1][1] if earlier else None)
    return parsed[-1][1], (parsed[-2][1] if len(parsed) > 1 else None)


def expected_prc_from_type(type_text: str) -> Optional[str]:
    """Dynamically derives expected SEBI PRC Matrix code (A/B/C - I/II/III) from Type of Scheme text."""
    t = str(type_text).lower()
    if not t:
        return None
    ir_class = None
    if re.search(r"(?:relatively\s+)?low\s+interest\s+rate\s+risk", t):
        ir_class = "I"
    elif re.search(r"(?:relatively\s+)?moderate\s+interest\s+rate\s+risk", t):
        ir_class = "II"
    elif re.search(r"(?:relatively\s+)?high\s+interest\s+rate\s+risk", t):
        ir_class = "III"

    cr_class = None
    if re.search(r"(?:relatively\s+)?low\s+credit\s+risk", t):
        cr_class = "A"
    elif re.search(r"(?:relatively\s+)?moderate\s+credit\s+risk", t):
        cr_class = "B"
    elif re.search(r"(?:relatively\s+)?high\s+credit\s+risk", t):
        cr_class = "C"

    if cr_class and ir_class:
        return f"{cr_class}-{ir_class}"
    return None


@st.cache_data(show_spinner=False)
def parse_master_excels(excel_payloads: List[Tuple[str, bytes]], target_dt_iso: Optional[str]) -> Dict[str, Any]:
    target_dt = datetime.fromisoformat(target_dt_iso) if target_dt_iso else None
    fytd_key = infer_fytd_label(target_dt)
    m: Dict[str, Any] = {
        "detected_sources": [],
        "scheme_codes": {},
        "nav": {},
        "aum": {},
        "aaum": {},
        "ter_curr": {},
        "ter_prev": {},
        "riskometer_curr": {},
        "riskometer_prev": {},
        "portfolios_curr": {},
        "portfolios_prev": {},
        "mcap": {},
        "top10_holdings": {},
        "major_changes": {},
        "sectors": {},
        "asset_class": {},
        "quants": {},
        "fy_charts": {},
        "sip": {},
        "perf": {},
    }

    for fname, fbytes in excel_payloads:
        xls = pd.ExcelFile(io.BytesIO(fbytes))
        is_xlsx = fname.lower().endswith(".xlsx")

        for sname in xls.sheet_names:
            df = pd.read_excel(xls, sheet_name=sname)
            if df.empty and len(df.columns) == 0:
                continue
            cols_low = [str(c).strip().lower() for c in df.columns]
            sname_low = sname.strip().lower()
            has_scheme_col = any("scheme" in c for c in cols_low)
            matched_summary = False

            # --- 1) Summary / Multi-metric tables (independent checks so combined sheets extract all present metrics) ---
            if "plan" in cols_low and "nav" in cols_low and has_scheme_col:
                sc_c = next((c for c in df.columns if "scheme" in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "date" in str(c).lower() or "month" in str(c).lower()), None)
                pl_c = next((c for c in df.columns if str(c).strip().lower() == "plan"), None)
                nv_c = next((c for c in df.columns if str(c).strip().lower() == "nav"), None)
                if sc_c is not None and pl_c is not None and nv_c is not None:
                    sub = df[df[dt_c] == pick_target_and_prev_dates(df[dt_c], target_dt)[0]] if dt_c else df
                    for _, r in sub.iterrows():
                        ck, v = canonical_scheme_key(r[sc_c]), safe_float(r[nv_c])
                        if ck and v is not None:
                            m["nav"].setdefault(ck, {})[normalize_plan_label(str(r[pl_c]), ck)] = v
                    m["detected_sources"].append(f"{fname} -> {sname} (NAV)")
                    matched_summary = True

            if any("aum" in c and "aaum" not in c for c in cols_low) and has_scheme_col:
                sc_c = next((c for c in df.columns if "scheme" in str(c).lower()), None)
                au_c = next((c for c in df.columns if "aum" in str(c).lower() and "aaum" not in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "date" in str(c).lower() or "month" in str(c).lower()), None)
                if sc_c is not None and au_c is not None:
                    cd = pick_target_and_prev_dates(df[dt_c], target_dt)[0] if dt_c else None
                    sub = df[df[dt_c] == cd] if (dt_c and cd is not None) else df
                    for _, r in sub.iterrows():
                        ck, v = canonical_scheme_key(r[sc_c]), safe_float(r[au_c])
                        if ck and v is not None:
                            m["aum"][ck] = {
                                "val": normalize_aum_to_crore(v, str(au_c)),
                                "date": str(cd)[:10] if cd is not None else "",
                            }
                    m["detected_sources"].append(f"{fname} -> {sname} (AUM)")
                    matched_summary = True

            if any("aaum" in c for c in cols_low) and has_scheme_col:
                sc_c = next((c for c in df.columns if "scheme" in str(c).lower()), None)
                aa_c = next((c for c in df.columns if "aaum" in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "month" in str(c).lower() or "date" in str(c).lower()), None)
                if sc_c is not None and aa_c is not None:
                    cd = pick_target_and_prev_dates(df[dt_c], target_dt)[0] if dt_c else None
                    sub = df[df[dt_c] == cd] if (dt_c and cd is not None) else df
                    for _, r in sub.iterrows():
                        ck, v = canonical_scheme_key(r[sc_c]), safe_float(r[aa_c])
                        if ck and v is not None:
                            m["aaum"][ck] = {
                                "val": normalize_aum_to_crore(v, str(aa_c)),
                                "month": str(cd) if cd is not None else "",
                            }
                    m["detected_sources"].append(f"{fname} -> {sname} (AAUM)")
                    matched_summary = True

            if any("expense ratio" in c or re.search(r"\bter\b", c) for c in cols_low) and has_scheme_col:
                sc_c = next((c for c in df.columns if "scheme" in str(c).lower()), None)
                rg_c = next((c for c in df.columns if "regular" in str(c).lower()), None)
                dr_c = next((c for c in df.columns if "direct" in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "date" in str(c).lower() or "month" in str(c).lower()), None)
                if sc_c is not None and rg_c is not None and dr_c is not None:
                    pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                    raw_ter_vals = [
                        safe_float(x) for col_t in (rg_c, dr_c) for x in df[col_t].dropna() if safe_float(x) is not None
                    ]
                    ter_scale = 100.0 if (pct_fmt or (raw_ter_vals and max(abs(x) for x in raw_ter_vals) <= 0.25)) else 1.0
                    cd, pd_d = pick_target_and_prev_dates(df[dt_c], target_dt) if dt_c else (None, None)
                    for dv, bkt in [(cd, m["ter_curr"]), (pd_d, m["ter_prev"])]:
                        if dt_c and dv is None:
                            continue
                        for _, r in (df[df[dt_c] == dv] if dt_c else df).iterrows():
                            ck = canonical_scheme_key(r[sc_c])
                            if ck:
                                rv = safe_float(r[rg_c])
                                dv_val = safe_float(r[dr_c])
                                bkt[ck] = {
                                    "Regular": rv * ter_scale if rv is not None else None,
                                    "Direct": dv_val * ter_scale if dv_val is not None else None,
                                }
                    m["detected_sources"].append(f"{fname} -> {sname} (TER)")
                    matched_summary = True

            if any("riskometer" in c for c in cols_low) and has_scheme_col:
                sc_c = next((c for c in df.columns if "scheme" in str(c).lower()), None)
                sr_c = next((c for c in df.columns if "scheme" in str(c).lower() and "riskometer" in str(c).lower()), None)
                br_c = next((c for c in df.columns if "benchmark" in str(c).lower() and "riskometer" in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "month" in str(c).lower() or "date" in str(c).lower()), None)
                if sc_c is not None and sr_c is not None and br_c is not None:
                    cd, pd_d = pick_target_and_prev_dates(df[dt_c], target_dt) if dt_c else (None, None)
                    for dv, bkt in [(cd, m["riskometer_curr"]), (pd_d, m["riskometer_prev"])]:
                        if dt_c and dv is None:
                            continue
                        for _, r in (df[df[dt_c] == dv] if dt_c else df).iterrows():
                            ck = canonical_scheme_key(r[sc_c])
                            if ck:
                                bkt[ck] = {"Scheme": str(r[sr_c]).strip(), "Benchmark": str(r[br_c]).strip()}
                    m["detected_sources"].append(f"{fname} -> {sname} (Riskometer)")
                    matched_summary = True

            if matched_summary:
                continue

            # --- 2) Specialized Master Sheets ---
            if "security name" in cols_low and "isin_code" in cols_low:
                sc_c = next((c for c in df.columns if "scheme name" in str(c).lower()), None)
                cd_c = next((c for c in df.columns if "scheme code" in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "date" in str(c).lower()), None)
                if sc_c is None:
                    continue
                if cd_c:
                    for _, r in df[[cd_c, sc_c]].dropna().drop_duplicates().iterrows():
                        ck = canonical_scheme_key(r[sc_c])
                        if ck:
                            m["scheme_codes"][ck] = str(r[cd_c]).strip()
                cd, pd_d = pick_target_and_prev_dates(df[dt_c], target_dt) if dt_c else (None, None)
                for sc_nm, grp in (df[df[dt_c] == cd] if (dt_c and cd is not None) else df).groupby(sc_c):
                    ck = canonical_scheme_key(sc_nm)
                    if ck:
                        m["portfolios_curr"][ck] = grp.copy()
                if dt_c and pd_d is not None:
                    for sc_nm, grp in df[df[dt_c] == pd_d].groupby(sc_c):
                        ck = canonical_scheme_key(sc_nm)
                        if ck:
                            m["portfolios_prev"][ck] = grp.copy()
                m["detected_sources"].append(f"{fname} -> {sname} (Full Portfolios)")

            elif "mcap" in cols_low or ("large cap" in [str(x).strip().lower() for x in df.iloc[:, 0].dropna()]):
                lcol = df.columns[0]
                pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                for col in df.columns[1:]:
                    ck = canonical_scheme_key(col)
                    if not ck:
                        continue
                    raw_pairs: List[Tuple[str, float]] = []
                    for _, r in df.iterrows():
                        lbl = str(r[lcol]).strip() if pd.notna(r[lcol]) else ""
                        if not lbl or "total" in lbl.lower():
                            continue
                        v = safe_float(r[col])
                        if v is not None:
                            raw_pairs.append((lbl, v))
                    if raw_pairs:
                        vals_only = [v for _, v in raw_pairs]
                        scale = 100.0 if (pct_fmt or sum(abs(x) for x in vals_only) <= 1.05) else 1.0
                        m["mcap"][ck] = {lbl: v * scale for lbl, v in raw_pairs}
                m["detected_sources"].append(f"{fname} -> {sname} (Market Cap)")

            elif "issuer name" in cols_low and any("added" in c for c in cols_low):
                ck = canonical_scheme_key(sname)
                if ck:
                    ic = next((c for c in df.columns if "issuer name" in str(c).lower()), None)
                    ac = next((c for c in df.columns if "added" in str(c).lower()), None)
                    dc = next((c for c in df.columns if "deleted" in str(c).lower() or "reduced" in str(c).lower()), None)
                    wc_idx = next(
                        (i for i, c in enumerate(df.columns) if "wt" in str(c).lower() or "change" in str(c).lower()),
                        None,
                    )
                    pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                    if ic is not None and (df.columns.get_loc(ic) + 1) < len(df.columns):
                        pc = df.columns[df.columns.get_loc(ic) + 1]
                        rp = [safe_float(x) for x in df[pc].dropna() if safe_float(x) is not None]
                        sc1 = detect_pct_scale(rp, pct_fmt)
                        m["top10_holdings"][ck] = [
                            {"security": str(r[ic]).strip(), "pct": safe_float(r[pc]) * sc1}
                            for _, r in df.iterrows()
                            if pd.notna(r[ic]) and str(r[ic]).strip() and safe_float(r[pc]) is not None
                        ]
                    if ac is not None and dc is not None and wc_idx is not None:
                        wc = df.columns[wc_idx]
                        act_c = df.columns[wc_idx + 1] if (wc_idx + 1) < len(df.columns) else None
                        rw = [safe_float(x) for x in df[wc].dropna() if safe_float(x) is not None]
                        sc2 = detect_pct_scale(rw, pct_fmt)
                        chgs = []
                        for _, r in df.iterrows():
                            wv = safe_float(r[wc])
                            act_str = str(r[act_c]).strip() if (act_c is not None and pd.notna(r[act_c])) else ""
                            if wv is not None:
                                if pd.notna(r[ac]) and str(r[ac]).strip():
                                    chgs.append({"type": "Added", "security": str(r[ac]).strip(), "pct": wv * sc2, "action": act_str})
                                elif pd.notna(r[dc]) and str(r[dc]).strip():
                                    chgs.append({"type": "Deleted / Reduced", "security": str(r[dc]).strip(), "pct": wv * sc2, "action": act_str})
                        m["major_changes"][ck] = chgs
                m["detected_sources"].append(f"{fname} -> {sname} (Top 10 & Changes)")

            elif any("top 10 sector" in c or "asset class" in c for c in cols_low):
                ck = canonical_scheme_key(sname)
                if ck:
                    pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                    if any("top 10 sector" in c for c in cols_low):
                        si = next(i for i, c in enumerate(cols_low) if "top 10 sector" in c)
                        if si + 1 < len(df.columns):
                            sc_l, sp_l = df.columns[si], df.columns[si + 1]
                            rsp = [safe_float(x) for x in df[sp_l].dropna() if safe_float(x) is not None]
                            scs = 100.0 if (pct_fmt or (rsp and sum(abs(x) for x in rsp) <= 1.05)) else 1.0
                            m["sectors"][ck] = [
                                {"sector": str(r[sc_l]).strip(), "pct": safe_float(r[sp_l]) * scs}
                                for _, r in df.iterrows()
                                if pd.notna(r[sc_l]) and str(r[sc_l]).strip() and safe_float(r[sp_l]) is not None
                            ]
                    if any("asset class" in c for c in cols_low):
                        ai = next(i for i, c in enumerate(cols_low) if "asset class" in c)
                        if ai + 1 < len(df.columns):
                            ac_l, ap_l = df.columns[ai], df.columns[ai + 1]
                            rap = [safe_float(x) for x in df[ap_l].dropna() if safe_float(x) is not None]
                            sca = 100.0 if (pct_fmt or (rap and sum(abs(x) for x in rap) <= 1.05)) else 1.0
                            m["asset_class"][ck] = {
                                str(r[ac_l]).strip(): safe_float(r[ap_l]) * sca
                                for _, r in df.iterrows()
                                if pd.notna(r[ac_l]) and str(r[ac_l]).strip() and safe_float(r[ap_l]) is not None
                            }
                m["detected_sources"].append(f"{fname} -> {sname} (Sectors & Asset Class)")

            elif any(
                k in c
                for c in cols_low
                for k in ["portfolio turnover", "equity turnover", "gross exposure", "information ratio", "tracking error", "tracking difference"]
            ):
                for _, r in df.iterrows():
                    ck = canonical_scheme_key(r.iloc[0])
                    if not ck:
                        continue
                    q_bkt = m["quants"].setdefault(ck, {})
                    for col in df.columns[1:]:
                        cl = str(col).strip().lower()
                        v = safe_float(r[col])
                        if v is None:
                            continue
                        if "gross" in cl and "turnover" in cl:
                            q_bkt["Gross Exposure Turnover"] = v
                        elif "equity" in cl and "turnover" in cl:
                            q_bkt["Equity Turnover"] = v
                        elif "turnover" in cl:
                            q_bkt["Portfolio Turnover"] = v
                        elif "information ratio" in cl and "direct" in cl:
                            q_bkt["Information Ratio - Direct"] = v
                        elif "information ratio" in cl:
                            q_bkt["Information Ratio - Regular"] = v
                        elif "tracking error" in cl:
                            q_bkt["Tracking Error (%)"] = v * 100.0 if 0 < abs(v) < 0.25 else v
                        elif "tracking difference" in cl:
                            q_bkt["Tracking Difference (%)"] = v * 100.0 if 0 < abs(v) < 0.25 else v
                m["detected_sources"].append(f"{fname} -> {sname} (Quants Turnover / Ratios)")

            elif df.shape[1] >= 3 and df.astype(str).apply(lambda s: s.str.contains("Modified Duration", case=False)).any().any():
                mi = next(
                    i for i in range(df.shape[1]) if df.iloc[:, i].astype(str).str.contains("Modified Duration", case=False).any()
                )
                pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                for ci in range(mi + 1, df.shape[1]):
                    ck = canonical_scheme_key(df.columns[ci])
                    if not ck:
                        continue
                    for _, r in df.iterrows():
                        ml, v = str(r.iloc[mi]).strip().lower(), safe_float(r.iloc[ci])
                        if v is None:
                            continue
                        if "modified duration" in ml:
                            m["quants"].setdefault(ck, {})["Modified Duration (Years)"] = v
                        elif "macaulay duration" in ml:
                            m["quants"].setdefault(ck, {})["Macaulay Duration (Years)"] = v
                        elif "average maturity" in ml:
                            m["quants"].setdefault(ck, {})["Average Maturity (Years)"] = v
                        elif "yield to maturity" in ml or "portfolio yield" in ml:
                            m["quants"].setdefault(ck, {})["Yield to Maturity (%)"] = (
                                v * 100.0 if (pct_fmt or 0 < abs(v) < 0.50) else v
                            )
                m["detected_sources"].append(f"{fname} -> {sname} (Quants Fixed Income)")

            elif any("financial year" in c for c in cols_low) or df.iloc[:, 0].astype(str).str.contains(r"FY\s*\d{2}-\d{2}|FYTD", na=False, regex=True).any():
                pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                # Compute sheet-wide scale ONCE (prevents per-cell <= 1.5 bug on 0.17%, 1.36%, -1.34%, -1.31%)
                all_fy_nums: List[float] = []
                for _, r in df.iterrows():
                    c0 = str(r.iloc[0]).strip() if pd.notna(r.iloc[0]) else ""
                    if re.match(r"^FY\s*\d{2}-\d{2}$", c0, re.IGNORECASE) or c0.upper() == "FYTD":
                        for j in range(1, min(4, len(r))):
                            vj = safe_float(r.iloc[j])
                            if vj is not None:
                                all_fy_nums.append(vj)
                fy_scale = detect_pct_scale(all_fy_nums, pct_fmt)

                curr_ck = None
                for _, r in df.iterrows():
                    c0 = str(r.iloc[0]).strip() if pd.notna(r.iloc[0]) else ""
                    if c0.lower().startswith("the wealth company"):
                        curr_ck = canonical_scheme_key(c0)
                    elif curr_ck and (re.match(r"^FY\s*\d{2}-\d{2}$", c0, re.IGNORECASE) or c0.upper() == "FYTD"):
                        fyk = fytd_key if c0.upper() == "FYTD" else re.sub(r"\s+", " ", c0.upper()).strip()
                        vals = [safe_float(r.iloc[j]) for j in range(1, min(4, len(r)))]
                        if any(v is not None for v in vals):
                            sc_v = [v * fy_scale if v is not None else None for v in vals]
                            m["fy_charts"].setdefault(curr_ck, {})[fyk] = (
                                {"Regular": sc_v[0], "Direct": None, "Benchmark": sc_v[1] if len(sc_v) > 1 else None}
                                if curr_ck == "goldetf"
                                else {
                                    "Regular": sc_v[0],
                                    "Direct": sc_v[1] if len(sc_v) > 1 else None,
                                    "Benchmark": sc_v[2] if len(sc_v) > 2 else None,
                                }
                            )
                m["detected_sources"].append(f"{fname} -> {sname} (FY Charts)")

            elif "sip" in sname_low or df.iloc[:, 0].astype(str).str.contains("Total Amount Invested", na=False).any():
                is_dir = "dir" in sname_low or "direct" in str(df.columns[0]).lower()
                full_sip = pd.concat([pd.DataFrame([list(df.columns)], columns=df.columns), df], ignore_index=True)
                curr_ck = None
                curr_p = "Direct" if is_dir else "Regular"
                col_idx = {"SI": 1, "5Y": None, "3Y": None, "1Y": 7}
                for _, r in full_sip.iterrows():
                    c0 = str(r.iloc[0]).strip() if pd.notna(r.iloc[0]) else ""
                    if c0.lower().startswith("the wealth company"):
                        curr_ck = canonical_scheme_key(c0)
                        curr_p = "Direct" if "direct" in c0.lower() else ("Regular" if "regular" in c0.lower() else curr_p)
                        continue
                    r_up = [str(x).strip().upper() if pd.notna(x) else "" for x in r]
                    if "SI" in r_up:
                        col_idx["SI"] = r_up.index("SI")
                        col_idx["1Y"] = next((i for i, t in enumerate(r_up) if t in {"1", "1.0", "1.000000", "1Y", "1 YEAR"}), col_idx["1Y"])
                        col_idx["3Y"] = next((i for i, t in enumerate(r_up) if t in {"3", "3.0", "3.000000", "3Y", "3 YEARS"}), col_idx["3Y"])
                        col_idx["5Y"] = next((i for i, t in enumerate(r_up) if t in {"5", "5.0", "5.000000", "5Y", "5 YEARS"}), col_idx["5Y"])
                        continue
                    if not curr_ck:
                        continue
                    sd = m["sip"].setdefault(curr_ck, {})
                    cl = c0.lower()
                    for pk, ci in col_idx.items():
                        if ci is None or ci >= len(r):
                            continue
                        val_p = safe_float(r.iloc[ci])
                        if val_p is None:
                            continue
                        if "total amount invested" in cl:
                            sd[f"Invested_{pk}"] = val_p
                        elif "mkt value" in cl or "market value" in cl:
                            sd[f"{curr_p[:3]}_MV_{pk}"] = val_p
                        elif cl.startswith("returns (annualised)"):
                            sd[f"{curr_p[:3]}_Ret_{pk}"] = val_p
                        elif "first tier benchmark" in cl:
                            sd[f"BM_{pk}"] = val_p
                        elif "additional benchmark" in cl:
                            sd[f"AddBM_{pk}"] = val_p
                m["detected_sources"].append(f"{fname} -> {sname} (SIP XIRR)")

            elif (
                "performance" in sname_low
                or "returns" in sname_low
                or (any("since inception" in c for c in cols_low) and has_scheme_col)
            ):
                # Optional Scheme Performance / Returns Excel reconciliation
                sc_c = next((c for c in df.columns if "scheme" in str(c).lower()), df.columns[0])
                pl_c = next((c for c in df.columns if "plan" in str(c).lower() or "series" in str(c).lower()), None)
                pct_fmt = sheet_has_pct_number_format(fbytes, sname) if is_xlsx else False
                period_cols = {}
                for col in df.columns:
                    cl = str(col).strip().lower()
                    if "since inception" in cl or cl == "si":
                        period_cols["Since Inception"] = col
                    elif re.search(r"\b1\s*(?:y|yr|year)", cl):
                        period_cols["1 Year"] = col
                    elif re.search(r"\b3\s*(?:y|yr|year)", cl):
                        period_cols["3 Year"] = col
                    elif re.search(r"\b5\s*(?:y|yr|year)", cl):
                        period_cols["5 Year"] = col
                if period_cols:
                    all_p_vals = [
                        safe_float(r[col])
                        for _, r in df.iterrows()
                        for col in period_cols.values()
                        if safe_float(r[col]) is not None
                    ]
                    p_scale = detect_pct_scale(all_p_vals, pct_fmt)
                    for _, r in df.iterrows():
                        raw_sc = str(r[sc_c]) if pd.notna(r[sc_c]) else ""
                        ck = canonical_scheme_key(raw_sc)
                        if not ck:
                            continue
                        p_str = str(r[pl_c]).lower() if (pl_c is not None and pd.notna(r[pl_c])) else raw_sc.lower()
                        series_k = (
                            "Benchmark"
                            if "benchmark" in p_str
                            else ("Direct" if "direct" in p_str else "Regular")
                        )
                        for p_lbl, col in period_cols.items():
                            v = safe_float(r[col])
                            if v is not None:
                                m["perf"].setdefault(ck, {}).setdefault(p_lbl, {})[series_k] = v * p_scale
                    m["detected_sources"].append(f"{fname} -> {sname} (Scheme Performance)")
    return m


def eval_num_match(ev: Optional[float], pv: Optional[float], tol: float, dec: int = 2) -> Tuple[str, Optional[float]]:
    if ev is None and pv is None:
        return "NA", None
    if ev is None:
        return "PENDING (EXCEL N/A)", None
    if pv is None:
        return "NOT IN PDF", None
    diff = round(float(pv) - float(ev), dec)
    if abs(diff) < 1e-6:
        diff = 0.0
    return ("PASS" if abs(round(float(ev), dec) - round(float(pv), dec)) <= tol + 1e-9 else "MISMATCH"), diff


def build_credit_rating_from_portfolio(df_port: Optional[pd.DataFrame]) -> Dict[str, float]:
    """Aggregates actual Credit Rating % to NAV from Full Portfolio when a Rating column exists."""
    if df_port is None or df_port.empty:
        return {}
    rat_col = next((c for c in df_port.columns if "rating" in str(c).lower()), None)
    nav_col = next((c for c in df_port.columns if "% to nav" in str(c).lower()), None)
    if rat_col is None or nav_col is None:
        return {}
    buckets: Dict[str, float] = {}
    for _, r in df_port.iterrows():
        wt = safe_float(r[nav_col])
        if wt is None:
            continue
        r_raw = str(r[rat_col]).strip().upper() if pd.notna(r[rat_col]) else ""
        a_code = str(r.get("Asset Type Code", "")).strip().upper()
        if "A1+" in r_raw:
            bkt = "A1+"
        elif "SOV" in r_raw or a_code in {"GSE", "TBL"}:
            bkt = "SOVEREIGN"
        elif "AAA" in r_raw:
            bkt = "AAA & Equivalent"
        elif a_code in {"AIF"} or "ALTERNATIVE INVESTMENT" in str(r.get("Asset Type", "")).upper():
            bkt = "Alternative Investment Fund Units"
        elif a_code in {"TRP", "NCA", "CAS"} or not r_raw or r_raw in {"NAN", "-", "NA"}:
            bkt = "Cash & Cash Equivalent"
        else:
            bkt = r_raw
        buckets[bkt] = buckets.get(bkt, 0.0) + wt
    return buckets


def build_all_audits(
    pdf_data: Dict[str, Any], master: Dict[str, Any], pct_tol: float, nav_tol: float
) -> Dict[str, pd.DataFrame]:
    schemes, order = pdf_data["schemes"], pdf_data["scheme_order"]
    for ck in order:
        if ck in master["scheme_codes"]:
            schemes[ck]["scheme_code"] = master["scheme_codes"][ck]

    # Pre-compute actual scheme count per fund manager across the entire factsheet
    actual_manager_counts: Dict[str, int] = {}
    for ck in order:
        seen_in_scheme = set()
        for fm in schemes[ck].get("fund_managers", []):
            norm_nm = normalize_manager_name(fm["name"])
            if norm_nm and norm_nm not in seen_in_scheme:
                seen_in_scheme.add(norm_nm)
                actual_manager_counts[norm_nm] = actual_manager_counts.get(norm_nm, 0) + 1

    nav_rows: List[Dict[str, Any]] = []
    aum_rows: List[Dict[str, Any]] = []
    perf_rows: List[Dict[str, Any]] = []
    fy_rows: List[Dict[str, Any]] = []
    sip_rows: List[Dict[str, Any]] = []
    quant_rows: List[Dict[str, Any]] = []
    deep_rows: List[Dict[str, Any]] = []
    changes_rows: List[Dict[str, Any]] = []
    internal_rows: List[Dict[str, Any]] = []

    for ck in order:
        sc = schemes[ck]
        code, fname, cat = sc["scheme_code"], sc["fund_name"], sc["category"]

        # 1) NAV (respecting 3-decimal ETF precision while flagging formatting discrepancy in Internal QA)
        ex_navs = master["nav"].get(ck, {})
        p_navs = {normalize_plan_label(k, ck): (k, v) for k, v in sc["navs"].items()}
        for pn in dict.fromkeys(list(p_navs.keys()) + list(ex_navs.keys())):
            po, pv = p_navs.get(pn, (pn, None))
            ev = ex_navs.get(pn)
            p_dec = sc.get("nav_decimals", {}).get(po, 4)
            eff_dec = 3 if (ck == "goldetf" and p_dec == 3) else 4
            eff_tol = max(nav_tol, 0.0005) if eff_dec == 3 else nav_tol
            st_n, df_n = eval_num_match(ev, pv, eff_tol, eff_dec)
            nav_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": cat,
                    "Plan / Option": po,
                    "Excel NAV": f"{ev:.4f}" if ev is not None else "—",
                    "PDF NAV": f"{pv:.{p_dec}f}" if pv is not None else "—",
                    "Diff": f"{df_n:+.4f}" if df_n is not None else "—",
                    "Status": st_n,
                }
            )
            if pv is not None and p_dec < 4:
                internal_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": "PDF Formatting",
                        "Check Point": f"NAV Decimal Precision ({po})",
                        "Expected / Rule": "4 decimal places",
                        "PDF Value": f"{pv:.{p_dec}f} ({p_dec} decimals)",
                        "Status": "WARNING",
                    }
                )

        # 2) AUM & AAUM
        for lbl, ev, pv, dt_s in [
            ("Closing AUM (₹ Cr)", master["aum"].get(ck, {}).get("val"), sc["aum_cr"], sc["aum_date"]),
            ("Monthly AAUM (₹ Cr)", master["aaum"].get(ck, {}).get("val"), sc["aaum_cr"], sc["aaum_date"]),
        ]:
            st_a, df_a = eval_num_match(ev, pv, pct_tol, 2)
            aum_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Metric": lbl,
                    "PDF Date": dt_s or "—",
                    "Excel Value": f"{ev:.2f}" if ev is not None else "—",
                    "PDF Value": f"{pv:.2f}" if pv is not None else "—",
                    "Diff": f"{df_a:+.2f}" if df_a is not None else "—",
                    "Status": st_a,
                }
            )

        ac_sum = round(sum(sc["asset_class"].values()), 2) if sc["asset_class"] else None
        aum_rows.append(
            {
                "Scheme Code": code,
                "Fund Name": fname,
                "Metric": "PDF Asset Class Chart Sum (%)",
                "PDF Date": sc["aum_date"] or "—",
                "Excel Value": "100.00%",
                "PDF Value": f"{ac_sum:.2f}%" if ac_sum is not None else "—",
                "Diff": f"{(ac_sum - 100.0):+.2f}%" if ac_sum is not None else "—",
                "Status": "PASS" if (ac_sum is not None and abs(ac_sum - 100.0) <= max(0.05, pct_tol)) else "MISMATCH",
            }
        )

        # 3) Returns, FY Charts & SIP
        age_m = sc["age_months"] or 0.0
        exp_m = (
            "<6M (No Returns Table)"
            if age_m < 6.0
            else ("Simple Annualised Returns" if age_m < 12.0 else "Compounded Annualised Returns")
        )
        ex_perf = master.get("perf", {}).get(ck, {})
        if age_m < 6.0:
            perf_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Age": f"{age_m:.1f}M",
                    "Period / Rule": "SEBI <6M Rule",
                    "Plan": "All",
                    "Expected": "Omitted",
                    "PDF Published": sc["returns_heading"] or "Omitted (<6M)",
                    "Status": "PASS" if not sc["returns_heading"] else "MISMATCH",
                }
            )
        else:
            perf_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Age": f"{age_m:.1f}M",
                    "Period / Rule": "Heading Check",
                    "Plan": "Header",
                    "Expected": exp_m,
                    "PDF Published": sc["returns_heading"] or "MISSING",
                    "Status": "PASS" if sc["returns_heading"] == exp_m else "MISMATCH",
                }
            )
            for plbl, pvals in sc["returns_table"].items():
                if plbl in {"3 Year", "5 Year"} and pvals.get("Regular") == "NA":
                    continue
                if plbl == "1 Year" and age_m < 12.0:
                    perf_rows.append(
                        {
                            "Scheme Code": code,
                            "Fund Name": fname,
                            "Age": f"{age_m:.1f}M",
                            "Period / Rule": "1 Year (<1Y Rule)",
                            "Plan": "All",
                            "Expected": "NA",
                            "PDF Published": pvals.get("Regular", "—"),
                            "Status": "PASS" if pvals.get("Regular") == "NA" else "MISMATCH",
                        }
                    )
                else:
                    for pk in (["Regular", "Benchmark"] if ck == "goldetf" else ["Regular", "Direct", "Benchmark"]):
                        pv_raw = pvals.get(pk, "—")
                        pv_num = safe_float(pv_raw)
                        ev_num = ex_perf.get(plbl, {}).get(pk)
                        if ev_num is not None:
                            stp_r, _ = eval_num_match(ev_num, pv_num, pct_tol, 2)
                            exp_disp = f"{ev_num:.2f}%"
                        else:
                            stp_r = "PENDING (EXCEL N/A)"
                            exp_disp = "Pending Perf Sheet"
                        perf_rows.append(
                            {
                                "Scheme Code": code,
                                "Fund Name": fname,
                                "Age": f"{age_m:.1f}M",
                                "Period / Rule": plbl,
                                "Plan": pk,
                                "Expected": exp_disp,
                                "PDF Published": f"{pv_raw}%" if pv_raw not in {"—", "NA", "-"} else pv_raw,
                                "Status": stp_r,
                            }
                        )

        # Dynamic Financial Years reconciliation
        ex_fy, pdf_fy = master["fy_charts"].get(ck, {}), sc["fy_chart"]
        all_fys = sorted(set(ex_fy.keys()) | set(pdf_fy.keys()))
        if age_m < 6.0 and not pdf_fy:
            fy_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Financial Year": "FY Chart (<6M)",
                    "Series": "All",
                    "Excel (%)": "Omitted",
                    "PDF Chart (%)": "Omitted",
                    "Diff (%)": "—",
                    "Status": "PASS",
                }
            )
        else:
            for fyk in all_fys:
                for sr in (["Regular", "Benchmark"] if ck == "goldetf" else ["Regular", "Direct", "Benchmark"]):
                    ev, pv = ex_fy.get(fyk, {}).get(sr), pdf_fy.get(fyk, {}).get(sr)
                    st_f, df_f = eval_num_match(ev, pv, pct_tol, 2)
                    fy_rows.append(
                        {
                            "Scheme Code": code,
                            "Fund Name": fname,
                            "Financial Year": fyk,
                            "Series": sr,
                            "Excel (%)": f"{ev:.2f}%" if ev is not None else "—",
                            "PDF Chart (%)": f"{pv:.2f}%" if pv is not None else "—",
                            "Diff (%)": f"{df_f:+.2f}%" if df_f is not None else "—",
                            "Status": st_f,
                        }
                    )

        # SIP XIRR Table (all 4 horizons + MV Date vs Data-as-on Date consistency check)
        ex_sip, pdf_sip = master["sip"].get(ck, {}), sc["sip_table"]
        if ck in {"goldetf", "goldetffof"}:
            sip_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "SIP Metric": "Gold ETF / FoF No-SIP Rule",
                    "Excel Value": "No SIP Table",
                    "PDF Value": "Omitted" if not pdf_sip else "PRESENT",
                    "Diff": "—",
                    "Status": "PASS" if not pdf_sip else "MISMATCH",
                }
            )
        elif age_m < 12.0 and not ex_sip:
            sip_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "SIP Metric": "<1Y No-SIP Rule",
                    "Excel Value": "No SIP Table",
                    "PDF Value": "Omitted" if not pdf_sip else "PRESENT",
                    "Diff": "—",
                    "Status": "PASS" if not pdf_sip else "MISMATCH",
                }
            )
        elif ex_sip or pdf_sip:
            active_horizons = ["SI", "1Y"]
            if age_m >= 36.0 or any(ex_sip.get(f"{p}_3Y") is not None for p in ["Invested", "Reg_Ret", "Dir_Ret"]):
                active_horizons.append("3Y")
            if age_m >= 60.0 or any(ex_sip.get(f"{p}_5Y") is not None for p in ["Invested", "Reg_Ret", "Dir_Ret"]):
                active_horizons.append("5Y")

            for pk in active_horizons:
                for ls_base, ks_base, ts, ds in [
                    ("Invested", "Invested", 1.0, 0),
                    ("Regular MV", "Reg_MV", 1.5, 0),
                    ("Regular XIRR", "Reg_Ret", pct_tol, 2),
                    ("Direct MV", "Dir_MV", 1.5, 0),
                    ("Direct XIRR", "Dir_Ret", pct_tol, 2),
                    ("Benchmark", "BM", pct_tol, 2),
                    ("Addl. Benchmark", "AddBM", pct_tol, 2),
                ]:
                    unit = "(₹)" if ds == 0 else "(%)"
                    ks = f"{ks_base}_{pk}"
                    ev, pv = ex_sip.get(ks), pdf_sip.get(ks)
                    st_s, df_s = eval_num_match(ev, pv, ts, ds)
                    sip_rows.append(
                        {
                            "Scheme Code": code,
                            "Fund Name": fname,
                            "SIP Metric": f"{ls_base} - {pk} {unit}",
                            "Excel Value": f"{ev:,.{ds}f}" if ev is not None else "—",
                            "PDF Value": f"{pv:,.{ds}f}" if pv is not None else "—",
                            "Diff": f"{df_s:+,.{ds}f}" if df_s is not None else "—",
                            "Status": st_s,
                        }
                    )

            # Verify 3Y / 5Y are NA when scheme age < 36M / < 60M
            if pdf_sip:
                for horizon, min_m in [("3Y", 36.0), ("5Y", 60.0)]:
                    if age_m < min_m:
                        non_na = [
                            rk
                            for rk, rdict in pdf_sip.get("rows", {}).items()
                            if str(rdict.get(horizon, "NA")).upper() not in {"NA", "N.A.", "-", ""}
                        ]
                        internal_rows.append(
                            {
                                "Scheme Code": code,
                                "Fund Name": fname,
                                "Category": "SEBI SIP Rule",
                                "Check Point": f"SIP {horizon} Column (<{int(min_m // 12)}Y Age)",
                                "Expected / Rule": "All rows = NA",
                                "PDF Value": "All NA" if not non_na else f"Unexpected values in: {', '.join(non_na)}",
                                "Status": "PASS" if not non_na else "MISMATCH",
                            }
                        )

                # SIP Market Value Row Date vs. Footnote "Data as on" Date consistency
                mv_dt_s = pdf_sip.get("mv_date_str", "")
                dao_s = pdf_sip.get("data_as_on", "")
                if mv_dt_s and dao_s:
                    d1, d2 = parse_date_flexible(mv_dt_s), parse_date_flexible(dao_s)
                    dt_match = (d1 == d2) if (d1 and d2) else (mv_dt_s.lower() == dao_s.lower())
                    internal_rows.append(
                        {
                            "Scheme Code": code,
                            "Fund Name": fname,
                            "Category": "Date Consistency",
                            "Check Point": "SIP Table MV Date vs. Footnote 'Data as on'",
                            "Expected / Rule": f"Both dates match ({dao_s})",
                            "PDF Value": f"Row: {mv_dt_s} | Footnote: {dao_s}",
                            "Status": "PASS" if dt_match else "MISMATCH",
                        }
                    )

        # 4) TER, Quants, Riskometer, PRC, Credit Quality
        tc_ex, tp_ex, p2_tc = master["ter_curr"].get(ck, {}), master["ter_prev"].get(ck, {}), sc["ter_change"]
        for pt, p1v, p1r in [
            ("Regular", sc["ter_regular"], sc["ter_regular_raw"]),
            ("Direct", sc["ter_direct"], sc["ter_direct_raw"]),
        ]:
            evc, evp = tc_ex.get(pt), tp_ex.get(pt)
            p2pr, p2cr = p2_tc.get(f"{pt}_Prev", ""), p2_tc.get(f"{pt}_Curr", "")
            if ck == "goldetf" and pt == "Regular":
                quant_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": cat,
                        "Metric": "TER - Regular (P1 & P2)",
                        "Excel / Rule": "'-' (ETF)",
                        "PDF Value": f"P1: {p1r} | P2: {p2pr}->{p2cr}",
                        "Diff": "—",
                        "Status": "PASS" if p1r == "-" and p2cr == "-" else "MISMATCH",
                    }
                )
            else:
                st1, df1 = eval_num_match(evc, p1v, pct_tol, 2)
                quant_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": cat,
                        "Metric": f"TER - {pt} (Page 1)",
                        "Excel / Rule": f"{evc:.2f}%" if evc is not None else "—",
                        "PDF Value": f"{p1v:.2f}%" if p1v is not None else "—",
                        "Diff": f"{df1:+.2f}%" if df1 is not None else "—",
                        "Status": st1,
                    }
                )
                p2_prev_f = safe_float(p2pr)
                p2_curr_f = safe_float(p2cr)
                stp, dfp = eval_num_match(evp, p2_prev_f, pct_tol, 2)
                sync_ok = p1v is not None and p2_curr_f is not None and abs(p1v - p2_curr_f) <= 1e-6
                quant_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": cat,
                        "Metric": f"TER Change - {pt} (Page 2)",
                        "Excel / Rule": f"Prev {evp:.2f}% | Curr {evc:.2f}%" if (evp is not None and evc is not None) else "—",
                        "PDF Value": f"Prev {p2pr} | Curr {p2cr}",
                        "Diff": f"{dfp:+.2f}%" if dfp is not None else "—",
                        "Status": (
                            "PASS"
                            if (stp == "PASS" and sync_ok)
                            else ("PENDING (EXCEL N/A)" if (evp is None and sync_ok) else "MISMATCH")
                        ),
                    }
                )
                # TER MoM spike sanity alert (> 100 bps change)
                if p2_prev_f is not None and p2_curr_f is not None and abs(p2_curr_f - p2_prev_f) > 1.00:
                    internal_rows.append(
                        {
                            "Scheme Code": code,
                            "Fund Name": fname,
                            "Category": "Sanity Alert",
                            "Check Point": f"TER MoM Spike ({pt})",
                            "Expected / Rule": "Review if |MoM Change| > 1.00%",
                            "PDF Value": f"{p2_prev_f:.2f}% -> {p2_curr_f:.2f}% ({p2_curr_f - p2_prev_f:+.2f}%)",
                            "Status": "WARNING",
                        }
                    )

        ex_q, pdf_q = master["quants"].get(ck, {}), sc["quants"]
        for mk in ["Modified Duration (Years)", "Macaulay Duration (Years)", "Average Maturity (Years)", "Yield to Maturity (%)"]:
            if mk in ex_q or mk in pdf_q:
                ev, pv = ex_q.get(mk), safe_float(pdf_q.get(mk))
                stq, dfq = eval_num_match(ev, pv, pct_tol, 2)
                quant_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": cat,
                        "Metric": mk,
                        "Excel / Rule": f"{ev:.2f}" if ev is not None else "—",
                        "PDF Value": f"{pv:.2f}" if pv is not None else "—",
                        "Diff": f"{dfq:+.2f}" if dfq is not None else "—",
                        "Status": stq,
                    }
                )

        # Fixed-Income Mathematical Identity: Modified Duration <= Macaulay Duration <= Average Maturity
        mod_d = safe_float(pdf_q.get("Modified Duration (Years)"))
        mac_d = safe_float(pdf_q.get("Macaulay Duration (Years)"))
        avg_m = safe_float(pdf_q.get("Average Maturity (Years)"))
        if mod_d is not None and mac_d is not None and avg_m is not None:
            dur_ok = (mod_d <= mac_d + 0.02) and (mac_d <= avg_m + 0.02)
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "Math Sanity",
                    "Check Point": "Fixed Income Identity (Mod Dur <= Mac Dur <= Avg Maturity)",
                    "Expected / Rule": "Mod <= Mac <= Avg Maturity",
                    "PDF Value": f"Mod: {mod_d:.2f} | Mac: {mac_d:.2f} | Avg Mat: {avg_m:.2f} yrs",
                    "Status": "PASS" if dur_ok else "MISMATCH",
                }
            )

        if "Portfolio Turnover" in ex_q or "Equity Turnover" in ex_q or "Gross Exposure Turnover" in ex_q or "Equity Turnover" in pdf_q or "Gross Exposure Turnover" in pdf_q:
            t_key = "Gross Exposure Turnover" if ck == "arbitrage" else "Equity Turnover"
            ev_to = ex_q.get(t_key, ex_q.get("Portfolio Turnover"))
            pv_to = safe_float(pdf_q.get(t_key))
            stt, dft = eval_num_match(ev_to, pv_to, pct_tol, 2)
            quant_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": cat,
                    "Metric": t_key,
                    "Excel / Rule": f"{ev_to:.2f}" if ev_to is not None else "—",
                    "PDF Value": pdf_q.get(t_key, "—"),
                    "Diff": f"{dft:+.2f}" if dft is not None else "—",
                    "Status": stt,
                }
            )
            if ck == "arbitrage" and "Equity Turnover" in pdf_q:
                ev_eq_to = ex_q.get("Equity Turnover")
                pv_eq_to = safe_float(pdf_q.get("Equity Turnover"))
                st_eq, df_eq = eval_num_match(ev_eq_to, pv_eq_to, pct_tol, 4)
                quant_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": cat,
                        "Metric": "Equity Turnover (Arbitrage)",
                        "Excel / Rule": f"{ev_eq_to:.4f}" if ev_eq_to is not None else "Pending Split",
                        "PDF Value": pdf_q["Equity Turnover"],
                        "Diff": f"{df_eq:+.4f}" if df_eq is not None else "—",
                        "Status": st_eq if ev_eq_to is not None else "PENDING (EXCEL N/A)",
                    }
                )

        for xq in ["Information Ratio - Regular", "Information Ratio - Direct", "Tracking Error (%)", "Tracking Difference (%)"]:
            if xq in pdf_q or xq in ex_q:
                evx, pvx = ex_q.get(xq), safe_float(pdf_q.get(xq))
                stx, dfx = eval_num_match(evx, pvx, pct_tol, 2)
                quant_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": cat,
                        "Metric": xq,
                        "Excel / Rule": f"{evx:.2f}" if evx is not None else "—",
                        "PDF Value": pdf_q.get(xq, "—"),
                        "Diff": f"{dfx:+.2f}" if dfx is not None else "—",
                        "Status": stx,
                    }
                )

        # Page 2 Description/Inference vs Page 1 published quantitative measures check
        for desc_nm in sc.get("page2_quant_descriptions", []):
            dl = desc_nm.lower()
            if "portfolio turnover" in dl and ("Equity Turnover" not in pdf_q and "Gross Exposure Turnover" not in pdf_q):
                internal_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": "Disclosure Sync",
                        "Check Point": "Page 2 Inference vs. Page 1 Quants",
                        "Expected / Rule": "Page 2 descriptions match Page 1 metrics",
                        "PDF Value": f"Page 2 describes '{desc_nm}', but omitted on Page 1",
                        "Status": "WARNING",
                    }
                )

        # Riskometers
        ex_rk, p2_rk = master["riskometer_curr"].get(ck, {}), sc["riskometer_change"]
        for rkl, p1r, p2k, exk in [
            ("Scheme Riskometer", sc["scheme_riskometer"], "Scheme_Curr", "Scheme"),
            ("Benchmark Riskometer", sc["benchmark_riskometer"], "Benchmark_Curr", "Benchmark"),
        ]:
            p2v, exv = p2_rk.get(p2k, ""), ex_rk.get(exk, "")
            p_ok = bool(p1r and p2v and p1r.lower() == p2v.lower())
            e_ok = True if not exv else (p1r.lower() == exv.lower())
            quant_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": cat,
                    "Metric": rkl,
                    "Excel / Rule": exv or f"P2 Sync ({p2v})",
                    "PDF Value": f"P1: {p1r} | P2: {p2v}",
                    "Diff": "—",
                    "Status": "PASS" if (p_ok and e_ok) else "MISMATCH",
                }
            )

        # Dynamic PRC Matrix Check for Debt schemes
        if cat == "Debt" or sc["prc_matrix"]:
            exp_prc = expected_prc_from_type(sc["type_of_scheme"]) or "B-I"
            prc_ok = sc["prc_matrix"] == exp_prc
            quant_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": cat,
                    "Metric": "PRC Matrix (Debt)",
                    "Excel / Rule": f"{exp_prc} (from Type of Scheme)",
                    "PDF Value": sc["prc_matrix"] or "MISSING",
                    "Diff": "—",
                    "Status": "PASS" if prc_ok else "MISMATCH",
                }
            )
        if sc["credit_quality_change"]:
            cqs = " | ".join(sc["credit_quality_change"])
            quant_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": cat,
                    "Metric": "Changes in Credit Quality",
                    "Excel / Rule": "Nil Nil Nil",
                    "PDF Value": cqs,
                    "Diff": "—",
                    "Status": "PASS" if "nil" in cqs.lower() else "WARNING",
                }
            )

        # 5) Deep Portfolio (Asset Class, Market Cap, Credit Rating, Sector, Top 10)
        df_port = master["portfolios_curr"].get(ck)
        ex_ac, pdf_ac = dict(master["asset_class"].get(ck, {})), sc["asset_class"]
        mapped_ac: Dict[str, float] = {}
        if ck == "multiasset" and df_port is not None:
            mfu = df_port[df_port["Asset Type Code"].astype(str).str.strip() == "MFU"]
            for ka, va in ex_ac.items():
                kl = ka.lower()
                if "mutual fund" in kl:
                    mapped_ac["Gold"] = mfu[mfu["Security Name"].astype(str).str.contains("Gold", case=False, na=False)]["% to NAV"].sum()
                    mapped_ac["Silver"] = mfu[mfu["Security Name"].astype(str).str.contains("Silver", case=False, na=False)]["% to NAV"].sum()
                    mapped_ac["Mutual Fund Units"] = mfu[~mfu["Security Name"].astype(str).str.contains("Gold|Silver", case=False, na=False)]["% to NAV"].sum()
                elif "reit" in kl:
                    mapped_ac["Real Estate Investment Trusts"] = va
                elif "treps" in kl or "cash" in kl:
                    mapped_ac["Cash & Cash Equivalent"] = va
                else:
                    mapped_ac[ka] = va
        else:
            for ka, va in ex_ac.items():
                kl = ka.lower()
                if ck == "goldetffof" and "mutual fund" in kl:
                    mapped_ac["Commodities Gold"] = va
                elif ck == "arbitrage" and "equity" in kl:
                    mapped_ac["Equity (Hedged)"] = va
                elif cat != "Debt" and ("treps" in kl or "cash" in kl):
                    mapped_ac["Cash & Cash Equivalent"] = va
                else:
                    mapped_ac[ka] = va

        for ak in dict.fromkeys(list(pdf_ac.keys()) + list(mapped_ac.keys())):
            ev, pv = mapped_ac.get(ak), pdf_ac.get(ak)
            sta, dfa = eval_num_match(ev, pv, pct_tol, 2)
            deep_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Section": "Asset Class",
                    "Item / Security": ak,
                    "Excel (%)": round(ev, 2) if ev is not None else None,
                    "PDF (%)": round(pv, 2) if pv is not None else None,
                    "Diff (%)": round(dfa, 2) if dfa is not None else None,
                    "Status": sta,
                }
            )

        for ex_l, pd_l in [
            ("Large Cap", "Large Cap"),
            ("Mid Cap", "Mid Cap"),
            ("Small Cap", "Small Cap"),
            ("Cash & Others", "Cash, Cash Equivalents And Others"),
        ]:
            ev, pv = master["mcap"].get(ck, {}).get(ex_l), sc["market_cap"].get(pd_l)
            if ev is not None or pv is not None:
                stm, dfm = eval_num_match(ev, pv, pct_tol, 2)
                deep_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Section": "Market Capitalization",
                        "Item / Security": pd_l,
                        "Excel (%)": round(ev, 2) if ev is not None else None,
                        "PDF (%)": round(pv, 2) if pv is not None else None,
                        "Diff (%)": round(dfm, 2) if dfm is not None else None,
                        "Status": stm,
                    }
                )

        # Hybrid Market Cap 'Cash & Others' == (100% - Equity Pillar) math check
        if cat == "Hybrid" and sc["market_cap"] and pdf_ac:
            eq_val = pdf_ac.get("Equity Shares", pdf_ac.get("Equity (Hedged)"))
            mc_cash = sc["market_cap"].get("Cash, Cash Equivalents And Others")
            if eq_val is not None and mc_cash is not None:
                exp_non_eq = round(100.0 - eq_val, 2)
                ok_hc = abs(mc_cash - exp_non_eq) <= max(0.05, pct_tol)
                internal_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": "Math Sanity",
                        "Check Point": "Hybrid Market Cap 'Cash & Others' vs. Non-Equity Asset Class",
                        "Expected / Rule": f"{exp_non_eq:.2f}% (100% - Equity {eq_val:.2f}%)",
                        "PDF Value": f"{mc_cash:.2f}%",
                        "Status": "PASS" if ok_hc else "MISMATCH",
                    }
                )

        # Credit Rating (prefer actual portfolio Rating column; fallback to Asset Class proxy)
        if sc["credit_rating"]:
            ex_cr = build_credit_rating_from_portfolio(df_port)
            if not ex_cr and ex_ac:
                ex_cr = {
                    "A1+": ex_ac.get("Certificate of Deposits", 0.0) + ex_ac.get("Commercial Papers", 0.0),
                    "SOVEREIGN": ex_ac.get("Govt Securities / SDL / Treasury Bills", 0.0),
                    "AAA & Equivalent": ex_ac.get("Non Convertible Debentures", 0.0),
                    "Alternative Investment Fund Units": ex_ac.get("Alternative Investment Fund Units", 0.0),
                    "Cash & Cash Equivalent": ex_ac.get("Treps/Reverse Repo/Net Current Assets/Cash/Cash Equivalent", 0.0),
                }
            for crl, pvc in sc["credit_rating"].items():
                evc = ex_cr.get(crl) if ex_cr else None
                stc, dfc = eval_num_match(evc, pvc, pct_tol, 2)
                deep_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Section": "Credit Rating",
                        "Item / Security": crl,
                        "Excel (%)": round(evc, 2) if evc is not None else None,
                        "PDF (%)": round(pvc, 2),
                        "Diff (%)": round(dfc, 2) if dfc is not None else None,
                        "Status": stc,
                    }
                )

        ex_secs, pdf_secs = list(master["sectors"].get(ck, [])), sc["sectors"]
        if ex_secs or pdf_secs:
            eq_tot = mapped_ac.get("Equity Shares", mapped_ac.get("Equity (Hedged)"))
            ex_full = (
                ex_secs + [{"sector": "Other Sectors", "pct": max(0.0, eq_tot - sum(x["pct"] for x in ex_secs))}]
                if (ex_secs and eq_tot is not None)
                else ex_secs
            )
            used_s = set()
            for es in ex_full:
                mi = next(
                    (i for i, ps in enumerate(pdf_secs) if i not in used_s and ps["sector"].lower() == es["sector"].lower()),
                    None,
                )
                pvs = pdf_secs[mi]["pct"] if mi is not None else None
                if mi is not None:
                    used_s.add(mi)
                sts, dfs = eval_num_match(es["pct"], pvs, pct_tol, 2)
                deep_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Section": "Sector Allocation",
                        "Item / Security": es["sector"],
                        "Excel (%)": round(es["pct"], 2),
                        "PDF (%)": round(pvs, 2) if pvs is not None else None,
                        "Diff (%)": round(dfs, 2) if dfs is not None else None,
                        "Status": sts,
                    }
                )
            for i, ps in enumerate(pdf_secs):
                if i not in used_s:
                    deep_rows.append(
                        {
                            "Scheme Code": code,
                            "Fund Name": fname,
                            "Section": "Sector Allocation",
                            "Item / Security": ps["sector"],
                            "Excel (%)": None,
                            "PDF (%)": round(ps["pct"], 2),
                            "Diff (%)": None,
                            "Status": "PENDING (EXCEL N/A)" if not ex_secs else "MISMATCH",
                        }
                    )

        ex_t10 = list(master["top10_holdings"].get(ck, []))
        if ck == "goldetf" and df_port is not None:
            ex_t10 = [
                {"security": str(pr["Security Name"]).strip(), "pct": float(pr["% to NAV"])}
                for _, pr in df_port.iterrows()
                if str(pr.get("Asset Type Code", "")).strip() in {"COM", "EQU"}
            ]
            ex_t10.append(
                {
                    "security": "Cash & Cash Equivalent",
                    "pct": float(df_port[df_port["Asset Type Code"].astype(str).str.strip().isin(["TRP", "NCA"])]["% to NAV"].sum()),
                }
            )
        elif ck == "goldetffof" and ex_t10 and len(sc["top_10_holdings"]) == 2 and "Cash & Cash Equivalent" in mapped_ac:
            ex_t10.append({"security": "Cash & Cash Equivalent", "pct": mapped_ac["Cash & Cash Equivalent"]})

        used_h = set()
        for eh in ex_t10:
            mi = next(
                (i for i, ph in enumerate(sc["top_10_holdings"]) if i not in used_h and securities_match(eh["security"], ph["security"])),
                None,
            )
            pp = sc["top_10_holdings"][mi]["pct"] if mi is not None else None
            if mi is not None:
                used_h.add(mi)
            sth, dfh = eval_num_match(eh["pct"], pp, pct_tol, 2)
            deep_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Section": "Top 10 Holdings",
                    "Item / Security": eh["security"],
                    "Excel (%)": round(eh["pct"], 2),
                    "PDF (%)": round(pp, 2) if pp is not None else None,
                    "Diff (%)": round(dfh, 2) if dfh is not None else None,
                    "Status": sth,
                }
            )
        for i, ph in enumerate(sc["top_10_holdings"]):
            if i not in used_h:
                deep_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Section": "Top 10 Holdings",
                        "Item / Security": ph["security"],
                        "Excel (%)": None,
                        "PDF (%)": round(ph["pct"], 2),
                        "Diff (%)": None,
                        "Status": "PENDING (EXCEL N/A)" if not ex_t10 else "MISMATCH",
                    }
                )

        # 6) Major Changes (3-Column Side-by-Side Format)
        ex_chg = list(master["major_changes"].get(ck, []))
        if ck == "goldetf" and ck in master["portfolios_curr"] and ck in master["portfolios_prev"]:
            dc, dp = master["portfolios_curr"][ck], master["portfolios_prev"][ck]
            ex_chg = []
            for pur_pat, pur_lbl in [("GOLD 999", "Gold 999 Fineness"), ("GOLD 995", "Gold 995 Fineness")]:
                dl = (
                    dc[dc["Security Name"].astype(str).str.contains(pur_pat, case=False, na=False)]["% to NAV"].sum()
                    - dp[dp["Security Name"].astype(str).str.contains(pur_pat, case=False, na=False)]["% to NAV"].sum()
                )
                if abs(dl) > 0.001:
                    ex_chg.append(
                        {
                            "type": "Added" if dl > 0 else "Deleted / Reduced",
                            "security": pur_lbl,
                            "pct": abs(dl),
                            "action": "POSITION INCREASED" if dl > 0 else "POSITION REDUCED",
                        }
                    )
            ex_chg.sort(key=lambda x: -x["pct"])

        used_c = set()
        for ec in ex_chg:
            mc = next(
                (
                    i
                    for i, pc in enumerate(sc["major_changes"])
                    if i not in used_c and pc["type"] == ec["type"] and securities_match(ec["security"], pc["security"])
                ),
                None,
            )
            pp = sc["major_changes"][mc]["pct"] if mc is not None else None
            if mc is not None:
                used_c.add(mc)
            stc, dfc = eval_num_match(ec["pct"], pp, pct_tol, 2)
            changes_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Name of Securities Added": ec["security"] if ec["type"] == "Added" else "",
                    "Name of Securities Deleted / Reduced": ec["security"] if ec["type"] != "Added" else "",
                    "Excel Change (%)": f"{ec['pct']:.2f}",
                    "PDF Change (%)": f"{pp:.2f}" if pp is not None else "—",
                    "Diff (%)": f"{dfc:+.2f}" if dfc is not None else "—",
                    "Action Type": ec.get("action", "") or ("NEW ADDITION" if ec["type"] == "Added" else "REDUCED / EXIT"),
                    "Status": stc,
                }
            )
        for i, pc in enumerate(sc["major_changes"]):
            if i not in used_c:
                changes_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Name of Securities Added": pc["security"] if pc["type"] == "Added" else "",
                        "Name of Securities Deleted / Reduced": pc["security"] if pc["type"] != "Added" else "",
                        "Excel Change (%)": "—",
                        "PDF Change (%)": f"{pc['pct']:.2f}",
                        "Diff (%)": "—",
                        "Action Type": "PENDING EXCEL" if not ex_chg else "NOT IN EXCEL",
                        "Status": "PENDING (EXCEL N/A)" if not ex_chg else "MISMATCH",
                    }
                )

        # 7) SEBI Category Mandates (All Scheme Categories)
        mc_d = sc["market_cap"]
        if ck == "multicap" and mc_d:
            l_v, m_v, s_v = mc_d.get("Large Cap", 0.0), mc_d.get("Mid Cap", 0.0), mc_d.get("Small Cap", 0.0)
            ok = l_v >= 25.0 and m_v >= 25.0 and s_v >= 25.0
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Multi Cap >=25% Each (Large / Mid / Small)",
                    "Expected / Rule": "L >= 25%, M >= 25%, S >= 25%",
                    "PDF Value": f"L: {l_v:.2f}% | M: {m_v:.2f}% | S: {s_v:.2f}%",
                    "Status": "PASS" if ok else "FAIL",
                }
            )
        elif ck == "smallcap" and mc_d:
            s_v = mc_d.get("Small Cap", 0.0)
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Small Cap >=65% in Small Cap Stocks",
                    "Expected / Rule": "Small Cap >= 65.00%",
                    "PDF Value": f"{s_v:.2f}%",
                    "Status": "PASS" if s_v >= 65.0 else "FAIL",
                }
            )
        elif ck == "midcap" and mc_d:
            m_v = mc_d.get("Mid Cap", 0.0)
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Mid Cap >=65% in Mid Cap Stocks",
                    "Expected / Rule": "Mid Cap >= 65.00%",
                    "PDF Value": f"{m_v:.2f}%",
                    "Status": "PASS" if m_v >= 65.0 else "FAIL",
                }
            )
        elif ck == "largemidcap" and mc_d:
            l_v, m_v = mc_d.get("Large Cap", 0.0), mc_d.get("Mid Cap", 0.0)
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Large & Mid Cap >=35% Large & >=35% Mid",
                    "Expected / Rule": "L >= 35.00%, M >= 35.00%",
                    "PDF Value": f"L: {l_v:.2f}% | M: {m_v:.2f}%",
                    "Status": "PASS" if (l_v >= 35.0 and m_v >= 35.0) else "FAIL",
                }
            )
        elif ck == "arbitrage" and pdf_ac:
            eq_h = pdf_ac.get("Equity (Hedged)", pdf_ac.get("Equity Shares", 0.0))
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Arbitrage >=65% Equity & Equity-Related",
                    "Expected / Rule": "Equity >= 65.00%",
                    "PDF Value": f"{eq_h:.2f}%",
                    "Status": "PASS" if eq_h >= 65.0 else "FAIL",
                }
            )
        elif ck == "multiasset" and pdf_ac:
            eq_p = pdf_ac.get("Equity Shares", 0.0)
            debt_p = (
                pdf_ac.get("Non Convertible Debentures", 0.0)
                + pdf_ac.get("Commercial Papers", 0.0)
                + pdf_ac.get("Certificate of Deposits", 0.0)
                + pdf_ac.get("Govt Securities / SDL / Treasury Bills", 0.0)
            )
            comm_p = pdf_ac.get("Gold", 0.0) + pdf_ac.get("Silver", 0.0) + pdf_ac.get("Commodities Gold", 0.0)
            pillars_ok = sum(1 for v in (eq_p, debt_p, comm_p) if v >= 10.0) >= 3
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Multi Asset >=10% in At Least 3 Asset Classes",
                    "Expected / Rule": "Equity >= 10%, Debt >= 10%, Commodity >= 10%",
                    "PDF Value": f"Eq: {eq_p:.2f}% | Debt: {debt_p:.2f}% | Gold+Silver: {comm_p:.2f}%",
                    "Status": "PASS" if pillars_ok else "FAIL",
                }
            )
        elif ck == "liquid" and avg_m is not None:
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Liquid Fund Maturity <= 91 Days (0.25 yrs)",
                    "Expected / Rule": "Average Maturity <= 0.25 yrs",
                    "PDF Value": f"{avg_m:.2f} yrs (~{avg_m * 365:.0f} days)",
                    "Status": "PASS" if avg_m <= 0.25 else "FAIL",
                }
            )
        elif ck in {"goldetf", "goldetffof"} and pdf_ac:
            gold_p = pdf_ac.get("Gold", pdf_ac.get("Commodities Gold", 0.0))
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "SEBI Mandate",
                    "Check Point": "Gold ETF / FoF >=95% in Gold / Underlying ETF",
                    "Expected / Rule": "Gold >= 95.00%",
                    "PDF Value": f"{gold_p:.2f}%",
                    "Status": "PASS" if gold_p >= 95.0 else "FAIL",
                }
            )

        # 8) Cross-Scheme Fund Manager Footnote Count Verification
        for fn_mgr, fn_cnt in sc.get("footnote_manager_counts", {}).items():
            norm_m = normalize_manager_name(fn_mgr)
            act_cnt = actual_manager_counts.get(norm_m)
            if act_cnt is not None:
                internal_rows.append(
                    {
                        "Scheme Code": code,
                        "Fund Name": fname,
                        "Category": "Cross-Scheme Audit",
                        "Check Point": f"Fund Manager Scheme Count ({norm_m})",
                        "Expected / Rule": f"{act_cnt} schemes (counted across factsheet)",
                        "PDF Value": f"{fn_cnt} schemes (Page 1 footnote)",
                        "Status": "PASS" if act_cnt == fn_cnt else "MISMATCH",
                    }
                )

        # 9) Commodity TRI boilerplate & PDF Hygiene Flags
        if ck in {"goldetf", "goldetffof"} and "total return variant" in sc.get("returns_footnote", "").lower():
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "Disclosure Sync",
                    "Check Point": "Benchmark Footnote Boilerplate",
                    "Expected / Rule": "Domestic Price of Gold (not TRI Index)",
                    "PDF Value": "Footnote states 'Total Return variant of the Index'",
                    "Status": "WARNING",
                }
            )
        for h_flag in dict.fromkeys(sc.get("hygiene_flags", [])):
            internal_rows.append(
                {
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Category": "PDF Hygiene",
                    "Check Point": "Text / Spelling / Encoding Check",
                    "Expected / Rule": "Clean spelling & encoding",
                    "PDF Value": h_flag,
                    "Status": "WARNING",
                }
            )

    return {
        "nav_df": pd.DataFrame(nav_rows),
        "aum_df": pd.DataFrame(aum_rows),
        "perf_df": pd.DataFrame(perf_rows),
        "fy_df": pd.DataFrame(fy_rows),
        "sip_df": pd.DataFrame(sip_rows),
        "quant_df": pd.DataFrame(quant_rows),
        "deep_df": pd.DataFrame(deep_rows),
        "changes_df": pd.DataFrame(changes_rows),
        "internal_df": pd.DataFrame(internal_rows),
    }


def _try_parse_excel_number(val: Any, col_name: str) -> Tuple[Optional[float], Optional[str]]:
    """Parses formatted numeric strings so Excel export stores true numbers instead of text strings."""
    if isinstance(val, (int, float, np.integer, np.floating)):
        if pd.isna(val):
            return None, None
        return float(val), "0.00"
    if not isinstance(val, str):
        return None, None
    s = val.strip()
    if not s or s in {"—", "-", "NA", "N/A", "Omitted", "PRESENT"}:
        return None, None
    if re.fullmatch(r"[+-]?\d[\d,]*\.\d{4}", s):
        return float(s.replace(",", "")), "0.0000"
    if re.fullmatch(r"[+-]?\d[\d,]*\.\d{3}", s) and "nav" in col_name.lower():
        return float(s.replace(",", "")), "0.000"
    if re.fullmatch(r"[+-]?\d[\d,]*\.\d{2}%", s):
        return float(s.replace(",", "").replace("%", "")) / 100.0, "0.00%"
    if re.fullmatch(r"[+-]?\d[\d,]*\.\d{2}", s):
        return float(s.replace(",", "")), "0.00"
    if re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+", s):
        return float(s.replace(",", "")), "#,##0"
    return None, None


def build_excel_export(audits: Dict[str, pd.DataFrame], report_month: str) -> bytes:
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="xlsxwriter") as writer:
        wb = writer.book
        hdr_f = wb.add_format({"bold": True, "bg_color": BRAND_PRIMARY, "font_color": "#FFFFFF", "border": 1, "align": "center"})
        cel_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY})
        num_2_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY, "num_format": "0.00"})
        num_3_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY, "num_format": "0.000"})
        num_4_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY, "num_format": "0.0000"})
        num_pct_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY, "num_format": "0.00%"})
        num_int_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY, "num_format": "#,##0"})
        pas_f = wb.add_format({"bold": True, "border": 1, "bg_color": "#DCFCE7", "font_color": "#166534", "align": "center"})
        fai_f = wb.add_format({"bold": True, "border": 1, "bg_color": "#FEE2E2", "font_color": "#991B1B", "align": "center"})
        pen_f = wb.add_format({"bold": True, "border": 1, "bg_color": "#FEF3C7", "font_color": "#92400E", "align": "center"})
        ttl_f = wb.add_format({"bold": True, "font_size": 12, "bg_color": BRAND_DARK, "font_color": "#FFFFFF"})

        fmt_map = {
            "0.00": num_2_f,
            "0.000": num_3_f,
            "0.0000": num_4_f,
            "0.00%": num_pct_f,
            "#,##0": num_int_f,
        }

        for sname, df_e in [
            ("1_NAV_Audit", audits.get("nav_df")),
            ("2_AUM_AAUM_Audit", audits.get("aum_df")),
            ("3_Returns_Table", audits.get("perf_df")),
            ("4_FY_Bar_Charts", audits.get("fy_df")),
            ("5_SIP_XIRR_Audit", audits.get("sip_df")),
            ("6_TER_Quants_Risk", audits.get("quant_df")),
            ("7_Deep_Portfolio_All", audits.get("deep_df")),
            ("8_Major_Changes", audits.get("changes_df")),
            ("9_SEBI_&_Internal_QA", audits.get("internal_df")),
        ]:
            if df_e is None or df_e.empty:
                continue
            dfc = df_e.fillna("—")
            dfc.to_excel(writer, sheet_name=sname, index=False, startrow=1)
            ws = writer.sheets[sname]
            ws.merge_range(
                0, 0, 0, max(1, len(dfc.columns) - 1), f"The Wealth Company MF — {sname} ({report_month})", ttl_f
            )
            st_idx = list(dfc.columns).index("Status") if "Status" in dfc.columns else -1
            for ci, cn in enumerate(dfc.columns):
                ws.write(1, ci, cn, hdr_f)
                ws.set_column(ci, ci, min(max(len(str(cn)), int(dfc[cn].astype(str).map(len).max())) + 4, 48))
            for ri in range(len(dfc)):
                for ci, cn in enumerate(dfc.columns):
                    v = dfc.iloc[ri, ci]
                    if ci == st_idx:
                        sv = str(v).upper()
                        ws.write(
                            ri + 2,
                            ci,
                            v,
                            pas_f
                            if sv in {"PASS", "MATCH"}
                            else (fai_f if any(k in sv for k in ["MISMATCH", "FAIL", "NOT IN PDF"]) else pen_f),
                        )
                    else:
                        num_val, num_fmt_k = _try_parse_excel_number(v, str(cn))
                        if num_val is not None and num_fmt_k in fmt_map:
                            ws.write_number(ri + 2, ci, num_val, fmt_map[num_fmt_k])
                        else:
                            ws.write(ri + 2, ci, v, cel_f)
    return out.getvalue()
