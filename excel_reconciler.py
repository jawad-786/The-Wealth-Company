import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import streamlit as st

from pdf_engine import canonical_scheme_key, parse_date_flexible, safe_float

BRAND_PRIMARY = "#AA7C2C"
BRAND_DARK = "#6E4E16"
BRAND_IVORY = "#FDF9F3"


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


@st.cache_data(show_spinner=False)
def parse_master_excels(excel_payloads: List[Tuple[str, bytes]], target_dt_iso: Optional[str]) -> Dict[str, Any]:
    target_dt = datetime.fromisoformat(target_dt_iso) if target_dt_iso else None
    m: Dict[str, Any] = {
        "detected_sources": [], "scheme_codes": {}, "nav": {}, "aum": {}, "aaum": {},
        "ter_curr": {}, "ter_prev": {}, "riskometer_curr": {}, "riskometer_prev": {},
        "portfolios_curr": {}, "portfolios_prev": {}, "mcap": {}, "top10_holdings": {},
        "major_changes": {}, "sectors": {}, "asset_class": {}, "quants": {}, "fy_charts": {}, "sip": {},
    }

    for fname, fbytes in excel_payloads:
        xls = pd.ExcelFile(io.BytesIO(fbytes))
        for sname in xls.sheet_names:
            df = pd.read_excel(xls, sheet_name=sname)
            if df.empty and len(df.columns) == 0:
                continue
            cols_low = [str(c).strip().lower() for c in df.columns]
            sname_low = sname.strip().lower()

            if "plan" in cols_low and "nav" in cols_low and any("scheme" in c for c in cols_low):
                sc_c = next(c for c in df.columns if "scheme" in str(c).lower())
                dt_c = next((c for c in df.columns if "date" in str(c).lower() or "month" in str(c).lower()), None)
                pl_c = next(c for c in df.columns if str(c).strip().lower() == "plan")
                nv_c = next(c for c in df.columns if str(c).strip().lower() == "nav")
                sub = df[df[dt_c] == pick_target_and_prev_dates(df[dt_c], target_dt)[0]] if dt_c else df
                for _, r in sub.iterrows():
                    ck, v = canonical_scheme_key(r[sc_c]), safe_float(r[nv_c])
                    if ck and v is not None:
                        m["nav"].setdefault(ck, {})[normalize_plan_label(str(r[pl_c]), ck)] = v
                m["detected_sources"].append(f"{fname} -> {sname} (NAV)")

            elif any("aum" in c and "aaum" not in c for c in cols_low) and any("scheme" in c for c in cols_low):
                sc_c = next(c for c in df.columns if "scheme" in str(c).lower())
                au_c = next(c for c in df.columns if "aum" in str(c).lower() and "aaum" not in str(c).lower())
                dt_c = next((c for c in df.columns if "date" in str(c).lower() or "month" in str(c).lower()), None)
                cd = pick_target_and_prev_dates(df[dt_c], target_dt)[0] if dt_c else None
                sub = df[df[dt_c] == cd] if dt_c else df
                for _, r in sub.iterrows():
                    ck, v = canonical_scheme_key(r[sc_c]), safe_float(r[au_c])
                    if ck and v is not None:
                        m["aum"][ck] = {"val": v / 1e7 if v > 100000 else v, "date": str(cd)[:10] if cd else ""}
                m["detected_sources"].append(f"{fname} -> {sname} (AUM)")

            elif any("aaum" in c for c in cols_low) and any("scheme" in c for c in cols_low):
                sc_c = next(c for c in df.columns if "scheme" in str(c).lower())
                aa_c = next(c for c in df.columns if "aaum" in str(c).lower())
                dt_c = next((c for c in df.columns if "month" in str(c).lower() or "date" in str(c).lower()), None)
                cd = pick_target_and_prev_dates(df[dt_c], target_dt)[0] if dt_c else None
                sub = df[df[dt_c] == cd] if dt_c else df
                for _, r in sub.iterrows():
                    ck, v = canonical_scheme_key(r[sc_c]), safe_float(r[aa_c])
                    if ck and v is not None:
                        m["aaum"][ck] = {"val": v / 1e7 if v > 100000 else v, "month": str(cd) if cd else ""}
                m["detected_sources"].append(f"{fname} -> {sname} (AAUM)")

            elif any("expense ratio" in c for c in cols_low):
                sc_c = next(c for c in df.columns if "scheme" in str(c).lower())
                rg_c = next(c for c in df.columns if "regular" in str(c).lower())
                dr_c = next(c for c in df.columns if "direct" in str(c).lower())
                dt_c = next((c for c in df.columns if "date" in str(c).lower() or "month" in str(c).lower()), None)
                cd, pd_d = pick_target_and_prev_dates(df[dt_c], target_dt) if dt_c else (None, None)
                for dv, bkt in [(cd, m["ter_curr"]), (pd_d, m["ter_prev"])]:
                    if dt_c and dv is None:
                        continue
                    for _, r in (df[df[dt_c] == dv] if dt_c else df).iterrows():
                        ck = canonical_scheme_key(r[sc_c])
                        if ck:
                            bkt[ck] = {"Regular": safe_float(r[rg_c]), "Direct": safe_float(r[dr_c])}
                m["detected_sources"].append(f"{fname} -> {sname} (TER)")

            elif any("riskometer" in c for c in cols_low):
                sc_c = next(c for c in df.columns if "scheme" in str(c).lower())
                sr_c = next(c for c in df.columns if "scheme" in str(c).lower() and "riskometer" in str(c).lower())
                br_c = next(c for c in df.columns if "benchmark" in str(c).lower() and "riskometer" in str(c).lower())
                dt_c = next((c for c in df.columns if "month" in str(c).lower() or "date" in str(c).lower()), None)
                cd, pd_d = pick_target_and_prev_dates(df[dt_c], target_dt) if dt_c else (None, None)
                for dv, bkt in [(cd, m["riskometer_curr"]), (pd_d, m["riskometer_prev"])]:
                    if dt_c and dv is None:
                        continue
                    for _, r in (df[df[dt_c] == dv] if dt_c else df).iterrows():
                        ck = canonical_scheme_key(r[sc_c])
                        if ck:
                            bkt[ck] = {"Scheme": str(r[sr_c]).strip(), "Benchmark": str(r[br_c]).strip()}
                m["detected_sources"].append(f"{fname} -> {sname} (Riskometer)")

            elif "security name" in cols_low and "isin_code" in cols_low:
                sc_c = next(c for c in df.columns if "scheme name" in str(c).lower())
                cd_c = next((c for c in df.columns if "scheme code" in str(c).lower()), None)
                dt_c = next((c for c in df.columns if "date" in str(c).lower()), None)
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
                for col in df.columns[1:]:
                    ck = canonical_scheme_key(col)
                    if ck:
                        mc = {}
                        scale = 100.0 if df[col].dropna().abs().sum() <= 1.05 else 1.0
                        for _, r in df.iterrows():
                            v = safe_float(r[col])
                            if pd.notna(r[lcol]) and v is not None:
                                mc[str(r[lcol]).strip()] = v * scale
                        if mc:
                            m["mcap"][ck] = mc
                m["detected_sources"].append(f"{fname} -> {sname} (Market Cap)")

            elif "issuer name" in cols_low and any("added" in c for c in cols_low):
                ck = canonical_scheme_key(sname)
                if ck:
                    ic = next(c for c in df.columns if "issuer name" in str(c).lower())
                    pc = df.columns[df.columns.get_loc(ic) + 1]
                    ac = next(c for c in df.columns if "added" in str(c).lower())
                    dc = next(c for c in df.columns if "deleted" in str(c).lower() or "reduced" in str(c).lower())
                    wc_idx = next(i for i, c in enumerate(df.columns) if "wt" in str(c).lower() or "change" in str(c).lower())
                    wc = df.columns[wc_idx]
                    act_c = df.columns[wc_idx + 1] if (wc_idx + 1) < len(df.columns) else None

                    rp = [safe_float(x) for x in df[pc].dropna() if safe_float(x) is not None]
                    sc1 = 100.0 if (rp and max(abs(x) for x in rp) <= 1.05) else 1.0
                    m["top10_holdings"][ck] = [
                        {"security": str(r[ic]).strip(), "pct": safe_float(r[pc]) * sc1}
                        for _, r in df.iterrows() if pd.notna(r[ic]) and str(r[ic]).strip() and safe_float(r[pc]) is not None
                    ]

                    rw = [safe_float(x) for x in df[wc].dropna() if safe_float(x) is not None]
                    sc2 = 100.0 if (rw and max(abs(x) for x in rw) <= 1.05) else 1.0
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
                    if any("top 10 sector" in c for c in cols_low):
                        si = next(i for i, c in enumerate(cols_low) if "top 10 sector" in c)
                        sc_l, sp_l = df.columns[si], df.columns[si + 1]
                        rsp = [safe_float(x) for x in df[sp_l].dropna() if safe_float(x) is not None]
                        scs = 100.0 if (rsp and sum(abs(x) for x in rsp) <= 1.05) else 1.0
                        m["sectors"][ck] = [
                            {"sector": str(r[sc_l]).strip(), "pct": safe_float(r[sp_l]) * scs}
                            for _, r in df.iterrows() if pd.notna(r[sc_l]) and str(r[sc_l]).strip() and safe_float(r[sp_l]) is not None
                        ]
                    if any("asset class" in c for c in cols_low):
                        ai = next(i for i, c in enumerate(cols_low) if "asset class" in c)
                        ac_l, ap_l = df.columns[ai], df.columns[ai + 1]
                        rap = [safe_float(x) for x in df[ap_l].dropna() if safe_float(x) is not None]
                        sca = 100.0 if (rap and sum(abs(x) for x in rap) <= 1.05) else 1.0
                        m["asset_class"][ck] = {
                            str(r[ac_l]).strip(): safe_float(r[ap_l]) * sca
                            for _, r in df.iterrows() if pd.notna(r[ac_l]) and str(r[ac_l]).strip() and safe_float(r[ap_l]) is not None
                        }
                m["detected_sources"].append(f"{fname} -> {sname} (Sectors & Asset Class)")

            elif any("portfolio turnover" in c for c in cols_low):
                tc = next(c for c in df.columns if "turnover" in str(c).lower())
                for _, r in df.iterrows():
                    ck, v = canonical_scheme_key(r.iloc[0]), safe_float(r[tc])
                    if ck and v is not None:
                        m["quants"].setdefault(ck, {})["Portfolio Turnover"] = v
                m["detected_sources"].append(f"{fname} -> {sname} (Quants Turnover)")

            elif df.shape[1] >= 3 and df.astype(str).apply(lambda s: s.str.contains("Modified Duration", case=False)).any().any():
                mi = next(i for i in range(df.shape[1]) if df.iloc[:, i].astype(str).str.contains("Modified Duration", case=False).any())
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
                            m["quants"].setdefault(ck, {})["Yield to Maturity (%)"] = v * 100.0 if 0 < abs(v) < 1.0 else v
                m["detected_sources"].append(f"{fname} -> {sname} (Quants Fixed Income)")

            elif any("financial year" in c for c in cols_low) or df.iloc[:, 0].astype(str).str.contains("FY 25-26|FYTD", na=False).any():
                curr_ck = None
                for _, r in df.iterrows():
                    c0 = str(r.iloc[0]).strip() if pd.notna(r.iloc[0]) else ""
                    if c0.lower().startswith("the wealth company"):
                        curr_ck = canonical_scheme_key(c0)
                    elif curr_ck and (c0.startswith("FY ") or c0.upper() == "FYTD"):
                        fyk = "FY 26-27" if c0.upper() == "FYTD" else c0
                        vals = [safe_float(r.iloc[j]) for j in range(1, min(4, len(r)))]
                        if any(v is not None for v in vals):
                            sc_v = [v * 100.0 if (v is not None and abs(v) <= 1.5) else v for v in vals]
                            m["fy_charts"].setdefault(curr_ck, {})[fyk] = (
                                {"Regular": sc_v[0], "Direct": None, "Benchmark": sc_v[1] if len(sc_v) > 1 else None}
                                if curr_ck == "goldetf"
                                else {"Regular": sc_v[0], "Direct": sc_v[1] if len(sc_v) > 1 else None, "Benchmark": sc_v[2] if len(sc_v) > 2 else None}
                            )
                m["detected_sources"].append(f"{fname} -> {sname} (FY Charts)")

            elif "sip" in sname_low or df.iloc[:, 0].astype(str).str.contains("Total Amount Invested", na=False).any():
                is_dir = "dir" in sname_low or "direct" in str(df.columns[0]).lower()
                full_sip = pd.concat([pd.DataFrame([list(df.columns)], columns=df.columns), df], ignore_index=True)
                curr_ck, curr_p, si_i, y1_i = None, ("Direct" if is_dir else "Regular"), 1, 7
                for _, r in full_sip.iterrows():
                    c0 = str(r.iloc[0]).strip() if pd.notna(r.iloc[0]) else ""
                    if c0.lower().startswith("the wealth company"):
                        curr_ck = canonical_scheme_key(c0)
                        curr_p = "Direct" if "direct" in c0.lower() else ("Regular" if "regular" in c0.lower() else curr_p)
                        continue
                    r_up = [str(x).strip().upper() if pd.notna(x) else "" for x in r]
                    if "SI" in r_up:
                        si_i = r_up.index("SI")
                        y1_i = next((i for i, t in enumerate(r_up) if t in {"1", "1.0", "1.000000"}), y1_i)
                        continue
                    if not curr_ck:
                        continue
                    sd = m["sip"].setdefault(curr_ck, {})
                    v_si = safe_float(r.iloc[si_i]) if si_i < len(r) else None
                    v_1y = safe_float(r.iloc[y1_i]) if y1_i < len(r) else None
                    cl = c0.lower()
                    if "total amount invested" in cl:
                        sd["Invested_SI"], sd["Invested_1Y"] = v_si, v_1y
                    elif "mkt value" in cl or "market value" in cl:
                        sd[f"{curr_p[:3]}_MV_SI"], sd[f"{curr_p[:3]}_MV_1Y"] = v_si, v_1y
                    elif cl.startswith("returns (annualised)"):
                        sd[f"{curr_p[:3]}_Ret_SI"], sd[f"{curr_p[:3]}_Ret_1Y"] = v_si, v_1y
                    elif "first tier benchmark" in cl:
                        sd["BM_SI"], sd["BM_1Y"] = v_si, v_1y
                    elif "additional benchmark" in cl:
                        sd["AddBM_SI"], sd["AddBM_1Y"] = v_si, v_1y
                m["detected_sources"].append(f"{fname} -> {sname} (SIP XIRR)")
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


def build_all_audits(pdf_data: Dict[str, Any], master: Dict[str, Any], pct_tol: float, nav_tol: float) -> Dict[str, pd.DataFrame]:
    schemes, order = pdf_data["schemes"], pdf_data["scheme_order"]
    for ck in order:
        if ck in master["scheme_codes"]:
            schemes[ck]["scheme_code"] = master["scheme_codes"][ck]

    nav_rows, aum_rows, perf_rows, fy_rows, sip_rows, quant_rows, deep_rows, changes_rows = [], [], [], [], [], [], [], []

    for ck in order:
        sc = schemes[ck]
        code, fname, cat = sc["scheme_code"], sc["fund_name"], sc["category"]

        # 1) NAV
        ex_navs = master["nav"].get(ck, {})
        p_navs = {normalize_plan_label(k, ck): (k, v) for k, v in sc["navs"].items()}
        for pn in dict.fromkeys(list(p_navs.keys()) + list(ex_navs.keys())):
            po, pv = p_navs.get(pn, (pn, None))
            ev = ex_navs.get(pn)
            st_n, df_n = eval_num_match(ev, pv, nav_tol, 4)
            nav_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Plan / Option": po, "Excel NAV": f"{ev:.4f}" if ev is not None else "—", "PDF NAV": f"{pv:.4f}" if pv is not None else "—", "Diff": f"{df_n:+.4f}" if df_n is not None else "—", "Status": st_n})

        # 2) AUM & AAUM
        for lbl, ev, pv, dt_s in [
            ("Closing AUM (₹ Cr)", master["aum"].get(ck, {}).get("val"), sc["aum_cr"], sc["aum_date"]),
            ("Monthly AAUM (₹ Cr)", master["aaum"].get(ck, {}).get("val"), sc["aaum_cr"], sc["aaum_date"]),
        ]:
            st_a, df_a = eval_num_match(ev, pv, pct_tol, 2)
            aum_rows.append({"Scheme Code": code, "Fund Name": fname, "Metric": lbl, "PDF Date": dt_s or "—", "Excel Value": f"{ev:.2f}" if ev is not None else "—", "PDF Value": f"{pv:.2f}" if pv is not None else "—", "Diff": f"{df_a:+.2f}" if df_a is not None else "—", "Status": st_a})

        ac_sum = round(sum(sc["asset_class"].values()), 2) if sc["asset_class"] else None
        aum_rows.append({"Scheme Code": code, "Fund Name": fname, "Metric": "PDF Asset Class Chart Sum (%)", "PDF Date": sc["aum_date"] or "—", "Excel Value": "100.00%", "PDF Value": f"{ac_sum:.2f}%" if ac_sum is not None else "—", "Diff": f"{(ac_sum - 100.0):+.2f}%" if ac_sum is not None else "—", "Status": "PASS" if (ac_sum is not None and abs(ac_sum - 100.0) <= max(0.05, pct_tol)) else "MISMATCH"})

        # 3) Returns, FY Charts & SIP
        age_m = sc["age_months"] or 0.0
        exp_m = "<6M (No Returns Table)" if age_m < 6.0 else ("Simple Annualised Returns" if age_m < 12.0 else "Compounded Annualised Returns")
        if age_m < 6.0:
            perf_rows.append({"Scheme Code": code, "Fund Name": fname, "Age": f"{age_m:.1f}M", "Period / Rule": "SEBI <6M Rule", "Plan": "All", "Expected": "Omitted", "PDF Published": sc["returns_heading"] or "Omitted (<6M)", "Status": "PASS" if not sc["returns_heading"] else "MISMATCH"})
        else:
            perf_rows.append({"Scheme Code": code, "Fund Name": fname, "Age": f"{age_m:.1f}M", "Period / Rule": "Heading Check", "Plan": "Header", "Expected": exp_m, "PDF Published": sc["returns_heading"] or "MISSING", "Status": "PASS" if sc["returns_heading"] == exp_m else "MISMATCH"})
            for plbl, pvals in sc["returns_table"].items():
                if plbl in {"3 Year", "5 Year"} and pvals.get("Regular") == "NA":
                    continue
                if plbl == "1 Year" and age_m < 12.0:
                    perf_rows.append({"Scheme Code": code, "Fund Name": fname, "Age": f"{age_m:.1f}M", "Period / Rule": "1 Year (<1Y Rule)", "Plan": "All", "Expected": "NA", "PDF Published": pvals.get("Regular", "—"), "Status": "PASS" if pvals.get("Regular") == "NA" else "MISMATCH"})
                else:
                    for pk in (["Regular", "Benchmark"] if ck == "goldetf" else ["Regular", "Direct", "Benchmark"]):
                        pv = pvals.get(pk, "—")
                        perf_rows.append({"Scheme Code": code, "Fund Name": fname, "Age": f"{age_m:.1f}M", "Period / Rule": plbl, "Plan": pk, "Expected": "Pending Perf Sheet", "PDF Published": f"{pv}%", "Status": "PENDING (EXCEL N/A)"})

        ex_fy, pdf_fy = master["fy_charts"].get(ck, {}), sc["fy_chart"]
        if age_m < 6.0 and not pdf_fy:
            fy_rows.append({"Scheme Code": code, "Fund Name": fname, "Financial Year": "FY Chart (<6M)", "Series": "All", "Excel (%)": "Omitted", "PDF Chart (%)": "Omitted", "Diff (%)": "—", "Status": "PASS"})
        else:
            for fyk in ["FY 25-26", "FY 26-27"]:
                if fyk in ex_fy or fyk in pdf_fy:
                    for sr in (["Regular", "Benchmark"] if ck == "goldetf" else ["Regular", "Direct", "Benchmark"]):
                        ev, pv = ex_fy.get(fyk, {}).get(sr), pdf_fy.get(fyk, {}).get(sr)
                        st_f, df_f = eval_num_match(ev, pv, pct_tol, 2)
                        fy_rows.append({"Scheme Code": code, "Fund Name": fname, "Financial Year": fyk, "Series": sr, "Excel (%)": f"{ev:.2f}%" if ev is not None else "—", "PDF Chart (%)": f"{pv:.2f}%" if pv is not None else "—", "Diff (%)": f"{df_f:+.2f}%" if df_f is not None else "—", "Status": st_f})

        ex_sip, pdf_sip = master["sip"].get(ck, {}), sc["sip_table"]
        if ck in {"goldetf", "goldetffof"}:
            sip_rows.append({"Scheme Code": code, "Fund Name": fname, "SIP Metric": "Gold ETF / FoF No-SIP Rule", "Excel Value": "No SIP Table", "PDF Value": "Omitted" if not pdf_sip else "PRESENT", "Diff": "—", "Status": "PASS" if not pdf_sip else "MISMATCH"})
        elif age_m < 12.0 and not ex_sip:
            sip_rows.append({"Scheme Code": code, "Fund Name": fname, "SIP Metric": "<1Y No-SIP Rule", "Excel Value": "No SIP Table", "PDF Value": "Omitted" if not pdf_sip else "PRESENT", "Diff": "—", "Status": "PASS" if not pdf_sip else "MISMATCH"})
        elif ex_sip or pdf_sip:
            for ls, ks, ts, ds in [
                ("Invested - SI (₹)", "Invested_SI", 1.0, 0), ("Invested - 1Y (₹)", "Invested_1Y", 1.0, 0),
                ("Regular MV - SI (₹)", "Reg_MV_SI", 1.5, 0), ("Regular MV - 1Y (₹)", "Reg_MV_1Y", 1.5, 0),
                ("Regular XIRR - SI (%)", "Reg_Ret_SI", pct_tol, 2), ("Regular XIRR - 1Y (%)", "Reg_Ret_1Y", pct_tol, 2),
                ("Direct MV - SI (₹)", "Dir_MV_SI", 1.5, 0), ("Direct MV - 1Y (₹)", "Dir_MV_1Y", 1.5, 0),
                ("Direct XIRR - SI (%)", "Dir_Ret_SI", pct_tol, 2), ("Direct XIRR - 1Y (%)", "Dir_Ret_1Y", pct_tol, 2),
                ("Benchmark - SI (%)", "BM_SI", pct_tol, 2), ("Benchmark - 1Y (%)", "BM_1Y", pct_tol, 2),
                ("Addl. Benchmark - SI (%)", "AddBM_SI", pct_tol, 2), ("Addl. Benchmark - 1Y (%)", "AddBM_1Y", pct_tol, 2),
            ]:
                ev, pv = ex_sip.get(ks), pdf_sip.get(ks)
                st_s, df_s = eval_num_match(ev, pv, ts, ds)
                sip_rows.append({"Scheme Code": code, "Fund Name": fname, "SIP Metric": ls, "Excel Value": f"{ev:,.{ds}f}" if ev is not None else "—", "PDF Value": f"{pv:,.{ds}f}" if pv is not None else "—", "Diff": f"{df_s:+,.{ds}f}" if df_s is not None else "—", "Status": st_s})

        # 4) TER, Quants, Riskometer, PRC, Credit Quality
        tc_ex, tp_ex, p2_tc = master["ter_curr"].get(ck, {}), master["ter_prev"].get(ck, {}), sc["ter_change"]
        for pt, p1v, p1r in [("Regular", sc["ter_regular"], sc["ter_regular_raw"]), ("Direct", sc["ter_direct"], sc["ter_direct_raw"])]:
            evc, evp = tc_ex.get(pt), tp_ex.get(pt)
            p2pr, p2cr = p2_tc.get(f"{pt}_Prev", ""), p2_tc.get(f"{pt}_Curr", "")
            if ck == "goldetf" and pt == "Regular":
                quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": "TER - Regular (P1 & P2)", "Excel / Rule": "'-' (ETF)", "PDF Value": f"P1: {p1r} | P2: {p2pr}->{p2cr}", "Diff": "—", "Status": "PASS" if p1r == "-" and p2cr == "-" else "MISMATCH"})
            else:
                st1, df1 = eval_num_match(evc, p1v, pct_tol, 2)
                quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": f"TER - {pt} (Page 1)", "Excel / Rule": f"{evc:.2f}%" if evc is not None else "—", "PDF Value": f"{p1v:.2f}%" if p1v is not None else "—", "Diff": f"{df1:+.2f}%" if df1 is not None else "—", "Status": st1})
                stp, dfp = eval_num_match(evp, safe_float(p2pr), pct_tol, 2)
                sync_ok = p1v is not None and safe_float(p2cr) is not None and abs(p1v - safe_float(p2cr)) <= 1e-6
                quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": f"TER Change - {pt} (Page 2)", "Excel / Rule": f"Prev {evp:.2f}% | Curr {evc:.2f}%" if (evp is not None and evc is not None) else "—", "PDF Value": f"Prev {p2pr} | Curr {p2cr}", "Diff": f"{dfp:+.2f}%" if dfp is not None else "—", "Status": "PASS" if (stp == "PASS" and sync_ok) else ("PENDING (EXCEL N/A)" if (evp is None and sync_ok) else "MISMATCH")})

        ex_q, pdf_q = master["quants"].get(ck, {}), sc["quants"]
        for mk in ["Modified Duration (Years)", "Macaulay Duration (Years)", "Average Maturity (Years)", "Yield to Maturity (%)"]:
            if mk in ex_q or mk in pdf_q:
                ev, pv = ex_q.get(mk), safe_float(pdf_q.get(mk))
                stq, dfq = eval_num_match(ev, pv, pct_tol, 2)
                quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": mk, "Excel / Rule": f"{ev:.2f}" if ev is not None else "—", "PDF Value": f"{pv:.2f}" if pv is not None else "—", "Diff": f"{dfq:+.2f}" if dfq is not None else "—", "Status": stq})

        if "Portfolio Turnover" in ex_q or "Equity Turnover" in pdf_q or "Gross Exposure Turnover" in pdf_q:
            ev_to = ex_q.get("Portfolio Turnover")
            t_key = "Gross Exposure Turnover" if ck == "arbitrage" else "Equity Turnover"
            pv_to = safe_float(pdf_q.get(t_key))
            stt, dft = eval_num_match(ev_to, pv_to, pct_tol, 2)
            quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": t_key, "Excel / Rule": f"{ev_to:.2f}" if ev_to is not None else "—", "PDF Value": pdf_q.get(t_key, "—"), "Diff": f"{dft:+.2f}" if dft is not None else "—", "Status": stt})
            if ck == "arbitrage" and "Equity Turnover" in pdf_q:
                quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": "Equity Turnover (Arbitrage)", "Excel / Rule": "Pending Split", "PDF Value": pdf_q["Equity Turnover"], "Diff": "—", "Status": "PENDING (EXCEL N/A)"})

        for xq in ["Information Ratio - Regular", "Information Ratio - Direct", "Tracking Error (%)", "Tracking Difference (%)"]:
            if xq in pdf_q:
                evx, pvx = ex_q.get(xq), safe_float(pdf_q.get(xq))
                stx, dfx = eval_num_match(evx, pvx, pct_tol, 2)
                quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": xq, "Excel / Rule": f"{evx:.2f}" if evx is not None else "—", "PDF Value": pdf_q[xq], "Diff": f"{dfx:+.2f}" if dfx is not None else "—", "Status": stx})

        ex_rk, p2_rk = master["riskometer_curr"].get(ck, {}), sc["riskometer_change"]
        for rkl, p1r, p2k, exk in [("Scheme Riskometer", sc["scheme_riskometer"], "Scheme_Curr", "Scheme"), ("Benchmark Riskometer", sc["benchmark_riskometer"], "Benchmark_Curr", "Benchmark")]:
            p2v, exv = p2_rk.get(p2k, ""), ex_rk.get(exk, "")
            p_ok = bool(p1r and p2v and p1r.lower() == p2v.lower())
            e_ok = True if not exv else (p1r.lower() == exv.lower())
            quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": rkl, "Excel / Rule": exv or f"P2 Sync ({p2v})", "PDF Value": f"P1: {p1r} | P2: {p2v}", "Diff": "—", "Status": "PASS" if (p_ok and e_ok) else "MISMATCH"})

        if cat == "Debt" or sc["prc_matrix"]:
            prc_ok = sc["prc_matrix"] == "B-I" and "low interest rate risk" in sc["type_of_scheme"].lower()
            quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": "PRC Matrix (Liquid)", "Excel / Rule": "B-I", "PDF Value": sc["prc_matrix"] or "MISSING", "Diff": "—", "Status": "PASS" if prc_ok else "MISMATCH"})
        if sc["credit_quality_change"]:
            cqs = " | ".join(sc["credit_quality_change"])
            quant_rows.append({"Scheme Code": code, "Fund Name": fname, "Category": cat, "Metric": "Changes in Credit Quality", "Excel / Rule": "Nil Nil Nil", "PDF Value": cqs, "Diff": "—", "Status": "PASS" if "nil" in cqs.lower() else "WARNING"})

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
            deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Asset Class", "Item / Security": ak, "Excel (%)": round(ev, 2) if ev is not None else None, "PDF (%)": round(pv, 2) if pv is not None else None, "Diff (%)": round(dfa, 2) if dfa is not None else None, "Status": sta})

        for ex_l, pd_l in [("Large Cap", "Large Cap"), ("Mid Cap", "Mid Cap"), ("Small Cap", "Small Cap"), ("Cash & Others", "Cash, Cash Equivalents And Others")]:
            ev, pv = master["mcap"].get(ck, {}).get(ex_l), sc["market_cap"].get(pd_l)
            if ev is not None or pv is not None:
                stm, dfm = eval_num_match(ev, pv, pct_tol, 2)
                deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Market Capitalization", "Item / Security": pd_l, "Excel (%)": round(ev, 2) if ev is not None else None, "PDF (%)": round(pv, 2) if pv is not None else None, "Diff (%)": round(dfm, 2) if dfm is not None else None, "Status": stm})

        if sc["credit_rating"]:
            ex_cr = {
                "A1+": ex_ac.get("Certificate of Deposits", 0.0) + ex_ac.get("Commercial Papers", 0.0),
                "SOVEREIGN": ex_ac.get("Govt Securities / SDL / Treasury Bills", 0.0),
                "AAA & Equivalent": ex_ac.get("Non Convertible Debentures", 0.0),
                "Alternative Investment Fund Units": ex_ac.get("Alternative Investment Fund Units", 0.0),
                "Cash & Cash Equivalent": ex_ac.get("Treps/Reverse Repo/Net Current Assets/Cash/Cash Equivalent", 0.0),
            } if ex_ac else {}
            for crl, pvc in sc["credit_rating"].items():
                evc = ex_cr.get(crl) if ex_cr else None
                stc, dfc = eval_num_match(evc, pvc, pct_tol, 2)
                deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Credit Rating", "Item / Security": crl, "Excel (%)": round(evc, 2) if evc is not None else None, "PDF (%)": round(pvc, 2), "Diff (%)": round(dfc, 2) if dfc is not None else None, "Status": stc})

        ex_secs, pdf_secs = list(master["sectors"].get(ck, [])), sc["sectors"]
        if ex_secs or pdf_secs:
            eq_tot = mapped_ac.get("Equity Shares", mapped_ac.get("Equity (Hedged)"))
            ex_full = (ex_secs + [{"sector": "Other Sectors", "pct": max(0.0, eq_tot - sum(x["pct"] for x in ex_secs))}]) if (ex_secs and eq_tot is not None) else ex_secs
            used_s = set()
            for es in ex_full:
                mi = next((i for i, ps in enumerate(pdf_secs) if i not in used_s and ps["sector"].lower() == es["sector"].lower()), None)
                pvs = pdf_secs[mi]["pct"] if mi is not None else None
                if mi is not None:
                    used_s.add(mi)
                sts, dfs = eval_num_match(es["pct"], pvs, pct_tol, 2)
                deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Sector Allocation", "Item / Security": es["sector"], "Excel (%)": round(es["pct"], 2), "PDF (%)": round(pvs, 2) if pvs is not None else None, "Diff (%)": round(dfs, 2) if dfs is not None else None, "Status": sts})
            for i, ps in enumerate(pdf_secs):
                if i not in used_s:
                    deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Sector Allocation", "Item / Security": ps["sector"], "Excel (%)": None, "PDF (%)": round(ps["pct"], 2), "Diff (%)": None, "Status": "PENDING (EXCEL N/A)" if not ex_secs else "MISMATCH"})

        ex_t10 = list(master["top10_holdings"].get(ck, []))
        if ck == "goldetf" and df_port is not None:
            ex_t10 = [{"security": str(pr["Security Name"]).strip(), "pct": float(pr["% to NAV"])} for _, pr in df_port.iterrows() if str(pr.get("Asset Type Code", "")).strip() in {"COM", "EQU"}]
            ex_t10.append({"security": "Cash & Cash Equivalent", "pct": float(df_port[df_port["Asset Type Code"].astype(str).str.strip().isin(["TRP", "NCA"])]["% to NAV"].sum())})
        elif ck == "goldetffof" and ex_t10 and len(sc["top_10_holdings"]) == 2 and "Cash & Cash Equivalent" in mapped_ac:
            ex_t10.append({"security": "Cash & Cash Equivalent", "pct": mapped_ac["Cash & Cash Equivalent"]})

        used_h = set()
        for eh in ex_t10:
            mi = next((i for i, ph in enumerate(sc["top_10_holdings"]) if i not in used_h and securities_match(eh["security"], ph["security"])), None)
            pp = sc["top_10_holdings"][mi]["pct"] if mi is not None else None
            if mi is not None:
                used_h.add(mi)
            sth, dfh = eval_num_match(eh["pct"], pp, pct_tol, 2)
            deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Top 10 Holdings", "Item / Security": eh["security"], "Excel (%)": round(eh["pct"], 2), "PDF (%)": round(pp, 2) if pp is not None else None, "Diff (%)": round(dfh, 2) if dfh is not None else None, "Status": sth})
        for i, ph in enumerate(sc["top_10_holdings"]):
            if i not in used_h:
                deep_rows.append({"Scheme Code": code, "Fund Name": fname, "Section": "Top 10 Holdings", "Item / Security": ph["security"], "Excel (%)": None, "PDF (%)": round(ph["pct"], 2), "Diff (%)": None, "Status": "PENDING (EXCEL N/A)" if not ex_t10 else "MISMATCH"})

        # 6) Major Changes (Exact 3-Column Side-by-Side Format: Added | Deleted/Reduced | % of NAV)
        ex_chg = list(master["major_changes"].get(ck, []))
        if ck == "goldetf" and ck in master["portfolios_curr"] and ck in master["portfolios_prev"]:
            dc, dp = master["portfolios_curr"][ck], master["portfolios_prev"][ck]
            ex_chg = []
            for pur in ["GOLD 999 Finnese", "GOLD 995 Finnese"]:
                dl = dc[dc["Security Name"].astype(str).str.contains(pur[:8], case=False, na=False)]["% to NAV"].sum() - dp[dp["Security Name"].astype(str).str.contains(pur[:8], case=False, na=False)]["% to NAV"].sum()
                if abs(dl) > 0.001:
                    ex_chg.append({"type": "Added" if dl > 0 else "Deleted / Reduced", "security": pur, "pct": abs(dl), "action": "POSITION INCREASED" if dl > 0 else "POSITION REDUCED"})
            ex_chg.sort(key=lambda x: -x["pct"])

        used_c = set()
        for ec in ex_chg:
            mc = next((i for i, pc in enumerate(sc["major_changes"]) if i not in used_c and pc["type"] == ec["type"] and securities_match(ec["security"], pc["security"])), None)
            pp = sc["major_changes"][mc]["pct"] if mc is not None else None
            if mc is not None:
                used_c.add(mc)
            stc, dfc = eval_num_match(ec["pct"], pp, pct_tol, 2)
            changes_rows.append({
                "Scheme Code": code,
                "Fund Name": fname,
                "Name of Securities Added": ec["security"] if ec["type"] == "Added" else "",
                "Name of Securities Deleted / Reduced": ec["security"] if ec["type"] != "Added" else "",
                "Excel Change (%)": f"{ec['pct']:.2f}",
                "PDF Change (%)": f"{pp:.2f}" if pp is not None else "—",
                "Diff (%)": f"{dfc:+.2f}" if dfc is not None else "—",
                "Action Type": ec.get("action", "") or ("NEW ADDITION" if ec["type"] == "Added" else "REDUCED / EXIT"),
                "Status": stc,
            })
        for i, pc in enumerate(sc["major_changes"]):
            if i not in used_c:
                changes_rows.append({
                    "Scheme Code": code,
                    "Fund Name": fname,
                    "Name of Securities Added": pc["security"] if pc["type"] == "Added" else "",
                    "Name of Securities Deleted / Reduced": pc["security"] if pc["type"] != "Added" else "",
                    "Excel Change (%)": "—",
                    "PDF Change (%)": f"{pc['pct']:.2f}",
                    "Diff (%)": "—",
                    "Action Type": "PENDING EXCEL" if not ex_chg else "NOT IN EXCEL",
                    "Status": "PENDING (EXCEL N/A)" if not ex_chg else "MISMATCH",
                })

    return {
        "nav_df": pd.DataFrame(nav_rows), "aum_df": pd.DataFrame(aum_rows), "perf_df": pd.DataFrame(perf_rows),
        "fy_df": pd.DataFrame(fy_rows), "sip_df": pd.DataFrame(sip_rows), "quant_df": pd.DataFrame(quant_rows),
        "deep_df": pd.DataFrame(deep_rows), "changes_df": pd.DataFrame(changes_rows),
    }


def build_excel_export(audits: Dict[str, pd.DataFrame], report_month: str) -> bytes:
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="xlsxwriter") as writer:
        wb = writer.book
        hdr_f = wb.add_format({"bold": True, "bg_color": BRAND_PRIMARY, "font_color": "#FFFFFF", "border": 1, "align": "center"})
        cel_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY})
        num_f = wb.add_format({"border": 1, "bg_color": BRAND_IVORY, "num_format": "0.00"})
        pas_f = wb.add_format({"bold": True, "border": 1, "bg_color": "#E8F5E9", "font_color": "#1B5E20", "align": "center"})
        fai_f = wb.add_format({"bold": True, "border": 1, "bg_color": "#FFEBEE", "font_color": "#B71C1C", "align": "center"})
        pen_f = wb.add_format({"bold": True, "border": 1, "bg_color": "#FFF8E1", "font_color": "#E65100", "align": "center"})
        ttl_f = wb.add_format({"bold": True, "font_size": 12, "bg_color": BRAND_DARK, "font_color": "#FFFFFF"})

        for sname, df_e in [
            ("1_NAV_Audit", audits["nav_df"]), ("2_AUM_AAUM_Audit", audits["aum_df"]),
            ("3_Returns_Table", audits["perf_df"]), ("4_FY_Bar_Charts", audits["fy_df"]),
            ("5_SIP_XIRR_Audit", audits["sip_df"]), ("6_TER_Quants_Risk", audits["quant_df"]),
            ("7_Deep_Portfolio_All", audits["deep_df"]), ("8_Major_Changes", audits.get("changes_df")),
        ]:
            if df_e is None or df_e.empty:
                continue
            dfc = df_e.fillna("—")
            dfc.to_excel(writer, sheet_name=sname, index=False, startrow=1)
            ws = writer.sheets[sname]
            ws.merge_range(0, 0, 0, max(1, len(dfc.columns) - 1), f"The Wealth Company MF — {sname} ({report_month})", ttl_f)
            st_idx = list(dfc.columns).index("Status") if "Status" in dfc.columns else -1
            for ci, cn in enumerate(dfc.columns):
                ws.write(1, ci, cn, hdr_f)
                ws.set_column(ci, ci, min(max(len(str(cn)), int(dfc[cn].astype(str).map(len).max())) + 4, 44))
            for ri in range(len(dfc)):
                for ci in range(len(dfc.columns)):
                    v = dfc.iloc[ri, ci]
                    if ci == st_idx:
                        sv = str(v).upper()
                        ws.write(ri + 2, ci, v, pas_f if sv in {"PASS", "MATCH"} else (fai_f if "MISMATCH" in sv or "NOT IN PDF" in sv else pen_f))
                    elif isinstance(v, (int, float, np.floating)):
                        ws.write_number(ri + 2, ci, float(v), num_f)
                    else:
                        ws.write(ri + 2, ci, v, cel_f)
    return out.getvalue()
