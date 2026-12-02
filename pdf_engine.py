import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pypdf
import streamlit as st

KNOWN_SCHEME_CODES = {
    "flexicap": "WCFL",
    "ethical": "WCET",
    "smallcap": "WCSC",
    "largemidcap": "WCLM",
    "midcap": "WCMC",
    "multicap": "WCML",
    "arbitrage": "WCAR",
    "multiasset": "WCMA",
    "balanced": "WCBA",
    "liquid": "WCLQ",
    "goldetf": "WCGE",
    "goldetffof": "WCGF",
}


def canonical_scheme_key(name: Any) -> str:
    if name is None or (isinstance(name, float) and np.isnan(name)):
        return ""
    s = str(name).strip().lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.split(r"\s*-\s*(?:regular|direct)\b", s)[0]
    s = re.sub(r"^the\s+wealth\s+company\s+", "", s)
    s = re.sub(r"\bmutual\s+fund\b", "", s)
    s = s.replace("&", " and ")
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()

    if "gold" in s and ("fof" in s or "fund of fund" in s):
        return "goldetffof"
    if "gold" in s and "etf" in s:
        return "goldetf"
    if "large" in s and "mid" in s:
        return "largemidcap"
    if "multi" in s and "asset" in s:
        return "multiasset"
    if "multi" in s and "cap" in s:
        return "multicap"
    if "flexi" in s and "cap" in s:
        return "flexicap"
    if "small" in s and "cap" in s:
        return "smallcap"
    if "mid" in s and "cap" in s:
        return "midcap"
    if "balanced" in s:
        return "balanced"
    if "arbitrage" in s:
        return "arbitrage"
    if "ethical" in s:
        return "ethical"
    if "liquid" in s:
        return "liquid"

    s_clean = re.sub(r"\bfund\b", "", s).strip()
    return re.sub(r"\s+", "", s_clean)


def infer_scheme_category(canon_key: str, type_text: str, full_name: str) -> str:
    t = f"{canon_key} {type_text} {full_name}".lower()
    if "fof" in canon_key or "fund of fund" in t:
        return "FoF"
    if "etf" in canon_key or "replicating/tracking" in t:
        return "ETF"
    if "liquid" in canon_key or "overnight" in t or "money market scheme" in t or "interest rate risk" in t:
        return "Debt"
    if any(k in canon_key for k in ["arbitrage", "multiasset", "balanced"]) or "dynamic asset allocation" in t or "multi asset" in t:
        return "Hybrid"
    return "Equity"


def parse_date_flexible(text: str) -> Optional[datetime]:
    if not text:
        return None
    s = str(text).strip()
    s = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", s, flags=re.IGNORECASE)
    s = s.replace("‘", "'").replace("’", "'").replace("'", " ")
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in ("%d %B %Y", "%d %b %Y", "%d %b %y", "%B %Y", "%b %Y", "%b %y", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.year < 100:
                dt = dt.replace(year=2000 + dt.year)
            return dt
        except ValueError:
            continue
    return None


def safe_float(val: Any) -> Optional[float]:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    s = str(val).strip().replace(",", "").replace("%", "").replace("₹", "").replace("`", "").strip()
    if s in {"", "-", "--", "NA", "N.A", "N.A.", "N/A", "Nil", "NIL", "nan", "None"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def split_concatenated_decimals(token_str: str) -> List[float]:
    return [float(m) for m in re.findall(r"-?\d+\.\d{2}", str(token_str))]


def extract_page_coords(page: pypdf.PageObject) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []

    def visitor(text, cm, tm, fontDict, fontSize):
        if text and text.strip():
            clean_t = (
                text.replace("/uniFB06", "st")
                .replace("\uf097", "•")
                .replace("‘", "'")
                .replace("’", "'")
                .strip()
            )
            if clean_t:
                items.append({"x": float(tm[4]), "y": float(tm[5]), "text": clean_t})

    page.extract_text(visitor_text=visitor)
    return items


@st.cache_data(show_spinner=False)
def parse_factsheet_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    schemes: Dict[str, Dict[str, Any]] = {}
    scheme_order: List[str] = []
    report_dates_found: List[datetime] = []

    for p_idx, page in enumerate(reader.pages):
        raw_text = (
            (page.extract_text() or "")
            .replace("/uniFB06", "st")
            .replace("\uf097", "•")
            .replace("‘", "'")
            .replace("’", "'")
        )
        lines = [ln.strip() for ln in raw_text.split("\n") if ln.strip()]
        if len(lines) < 3:
            continue

        title_line = ""
        for ln in lines[:5]:
            if ln.startswith("The Wealth Company ") and any(w in ln for w in ["Fund", "ETF", "FOF"]):
                title_line = re.sub(r"\s*MUTUAL FUND\s*$", "", ln, flags=re.IGNORECASE).strip()
                break
        if not title_line:
            continue

        ckey = canonical_scheme_key(title_line)
        if not ckey:
            continue

        printed_page = next((ln for ln in lines[:8] if re.fullmatch(r"\d{2}", ln)), "")
        coords = extract_page_coords(page)
        title_line = ""
        # 1) Coordinate-first: Top banner area (y > 765) regardless of pypdf text stream order
        top_banner = sorted([it for it in coords if it["y"] > 765 and it["x"] < 420], key=lambda d: (-d["y"], d["x"]))
        for it in top_banner:
            t_cand = it["text"].strip()
            if re.match(r"^The Wealth Company\s+.+(?:Fund|ETF|FOF)", t_cand, re.IGNORECASE):
                title_line = re.sub(r"\s*MUTUAL FUND\s*$", "", t_cand, flags=re.IGNORECASE).strip()
                break
        # 2) Full-page regex fallback (never restricted to lines[:5])
        if not title_line:
            for ln in lines:
                if re.match(r"^The Wealth Company\s+.+(?:Fund|ETF|FOF)(?:\s+MUTUAL FUND)?$", ln, re.IGNORECASE):
                    if " - " not in ln and "Growth" not in ln and len(ln) < 65:
                        title_line = re.sub(r"\s*MUTUAL FUND\s*$", "", ln, flags=re.IGNORECASE).strip()
                        break
        if not title_line:
            continue

        ckey = canonical_scheme_key(title_line)
        if not ckey:
            continue

        printed_page = next((ln for ln in lines[:12] if re.fullmatch(r"\d{2}", ln)), "")
        is_page1 = ("Fund Details" in raw_text) or ("Date of Allotment" in raw_text)
        is_page2 = ("Major Changes w.r.t. previous month" in raw_text) or ("Changes in Expense Ratio" in raw_text)

        if ckey not in schemes:
            schemes[ckey] = {

                "canon_key": ckey,
                "scheme_code": KNOWN_SCHEME_CODES.get(ckey, ckey[:4].upper()),
                "fund_name": title_line,
                "category": "Equity",
                "pdf_pages": [],
                "printed_pages": [],
                "type_of_scheme": "",
                "allotment_date": "",
                "allotment_dt": None,
                "age_months": None,
                "benchmark": "",
                "navs": {},
                "aum_date": "",
                "aum_cr": None,
                "aaum_date": "",
                "aaum_cr": None,
                "fund_managers": [],
                "footnote_manager_counts": {},
                "exit_load": "",
                "min_sip": "",
                "min_lumpsum": "",
                "ter_regular": None,
                "ter_regular_raw": "",
                "ter_direct": None,
                "ter_direct_raw": "",
                "scheme_riskometer": "",
                "benchmark_riskometer": "",
                "returns_heading": "",
                "returns_table": {},
                "fy_chart": {},
                "top_10_holdings": [],
                "sectors": [],
                "market_cap": {},
                "asset_class": {},
                "credit_rating": {},
                "quants": {},
                "bse_code": "",
                "nse_symbol": "",
                "major_changes": [],
                "ter_change": {},
                "riskometer_change": {},
                "credit_quality_change": [],
                "sip_table": {},
                "prc_matrix": "",
            }
            scheme_order.append(ckey)

        sc = schemes[ckey]
        sc["pdf_pages"].append(p_idx + 1)
        if printed_page:
            sc["printed_pages"].append(printed_page)

        if is_page1:
            m_type = re.search(
                r"Type of Scheme:\s*(.+?)(?=Product labeling:|0\d|\n\d{2}\n|MUTUAL FUND)",
                raw_text,
                re.DOTALL,
            )
            if m_type:
                sc["type_of_scheme"] = re.sub(r"\s+", " ", m_type.group(1)).strip()
            sc["category"] = infer_scheme_category(ckey, sc["type_of_scheme"], sc["fund_name"])

            m_allot = re.search(r"Date of Allotment:\s*([^\n]+)", raw_text)
            if m_allot:
                sc["allotment_date"] = m_allot.group(1).strip()
                sc["allotment_dt"] = parse_date_flexible(sc["allotment_date"])

            m_bm = re.search(r"Benchmark\s*Index\s*:\s*(.+?)(?=\nNAV\b)", raw_text, re.DOTALL)
            if m_bm:
                sc["benchmark"] = re.sub(r"\s+", " ", m_bm.group(1)).strip()

            m_nav_blk = re.search(r"\bNAV\b\s*(.+?)(?=AUM as on)", raw_text, re.DOTALL)
            if m_nav_blk:
                nav_lines = [x.strip() for x in m_nav_blk.group(1).split("\n") if x.strip()]
                pending_val: Optional[float] = None
                for nln in nav_lines:
                    m_inline = re.match(r"^(.+?)\s+(\d+\.\d{3,4})$", nln)
                    if m_inline:
                        sc["navs"][m_inline.group(1).strip()] = float(m_inline.group(2))
                        pending_val = None
                    elif re.fullmatch(r"\d+\.\d{3,4}", nln):
                        pending_val = float(nln)
                    elif pending_val is not None:
                        sc["navs"][nln] = pending_val
                        pending_val = None

            m_aum = re.search(
                r"(?<!A)AUM as on\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s*'?\s*\d{2,4})\s*[`₹]?\s*(\d[\d,]*\.\d{2})\s*Crore",
                raw_text,
            )
            if m_aum:
                sc["aum_date"] = re.sub(r"\s+", " ", m_aum.group(1)).strip()
                sc["aum_cr"] = float(m_aum.group(2).replace(",", ""))
                dt_r = parse_date_flexible(sc["aum_date"])
                if dt_r:
                    report_dates_found.append(dt_r)

            m_aaum = re.search(
                r"AAUM as on\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s*'?\s*\d{2,4})\s*[`₹]?\s*(\d[\d,]*\.\d{2})\s*Crore",
                raw_text,
            )
            if m_aaum:
                sc["aaum_date"] = re.sub(r"\s+", " ", m_aaum.group(1)).strip()
                sc["aaum_cr"] = float(m_aaum.group(2).replace(",", ""))

            flat_txt = re.sub(r"\s+", " ", raw_text)
            m_srisk = re.search(
                r"The risk of the Scheme\s+is\s+(Low to Moderate|Moderately High|Very High|Moderate|High|Low)",
                flat_txt,
                re.IGNORECASE,
            )
            if m_srisk:
                sc["scheme_riskometer"] = m_srisk.group(1).strip()

            m_brisk = re.search(
                r"The risk of the Benchmark\s*\(.+?\)\s*is\s+(Low to Moderate|Moderately High|Very High|Moderate|High|Low)",
                flat_txt,
                re.IGNORECASE,
            )
            if m_brisk:
                sc["benchmark_riskometer"] = m_brisk.group(1).strip()

            for fm_name, fm_exp, fm_since in re.findall(
                r"((?:Ms\.|Mr\.|Mrs\.|Dr\.)\s+[A-Za-z .()]+?)\nTotal Experience\s+([^\n]+)\nManaging Since\s+([^\n]+)",
                raw_text,
            ):
                sc["fund_managers"].append(
                    {"name": fm_name.strip(), "experience": fm_exp.strip(), "managing_since": fm_since.strip()}
                )

            m_fn = re.search(r"The total number of schemes managed by\s+(.+?)\.", flat_txt)
            if m_fn:
                for pair in re.findall(r"((?:Ms\.|Mr\.|Mrs\.)\s+[A-Za-z ]+?)\s+is\s+(\d+)", m_fn.group(1)):
                    sc["footnote_manager_counts"][pair[0].strip()] = int(pair[1])

            m_sip_min = re.search(r"SIP Amount:\s*([^\n]+(?:\nmultiples[^\n]+)?)", raw_text)
            if m_sip_min:
                sc["min_sip"] = re.sub(r"\s+", " ", m_sip_min.group(1)).strip()
            m_lump_min = re.search(r"Lumpsum Amount:\s*([^\n]+(?:\nand in multiples[^\n]+)?)", raw_text)
            if m_lump_min:
                sc["min_lumpsum"] = re.sub(r"\s+", " ", m_lump_min.group(1)).strip()
            m_exit = re.search(r"Exit load\s*\n(.+?)(?=\nLoad Structure|\nTotal Expense Ratio)", raw_text, re.DOTALL)
            if m_exit:
                sc["exit_load"] = re.sub(r"\s+", " ", m_exit.group(1)).strip()

            m_ter = re.search(
                r"Regular\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)\s*\n\*Total Expense Ratio",
                raw_text,
            )
            if m_ter:
                sc["ter_regular_raw"] = m_ter.group(1).strip()
                sc["ter_direct_raw"] = m_ter.group(2).strip()
                sc["ter_regular"] = safe_float(sc["ter_regular_raw"])
                sc["ter_direct"] = safe_float(sc["ter_direct_raw"])

            m_perf_hdr = re.search(r"(Compounded|Simple)\s+Annualised Returns\*", raw_text)
            if m_perf_hdr:
                sc["returns_heading"] = f"{m_perf_hdr.group(1)} Annualised Returns"
                for period_lbl in ["1 Year", "3 Year", "5 Year", "Since Inception"]:
                    m_pr = re.search(
                        rf"{period_lbl}\s+(-?\d+\.\d{{2}}|NA|-)\s+(-?\d+\.\d{{2}}|NA|-)?\s*(-?\d+\.\d{{2}}|NA|-)",
                        raw_text,
                    )
                    if m_pr:
                        g1, g2, g3 = m_pr.group(1), m_pr.group(2), m_pr.group(3)
                        sc["returns_table"][period_lbl] = {
                            "Regular": g1,
                            "Direct": "-" if not g2 else g2,
                            "Benchmark": g3,
                        }

            fy_items = [it for it in coords if 175 <= it["x"] <= 435 and 430 <= it["y"] <= 565]
            if any("FY 25-26" in it["text"] or "FY 26-27" in it["text"] for it in fy_items):
                x_fy_labels = [it["x"] for it in fy_items if "FY 25-26" in it["text"]]
                axis_cutoff = (min(x_fy_labels) - 38.0) if x_fy_labels else 208.0
                bar_pcts: List[Tuple[float, float]] = []
                for it in fy_items:
                    if it["x"] >= axis_cutoff:
                        for tok in re.findall(r"-?\d+\.\d{2}%", it["text"]):
                            bar_pcts.append((it["x"], float(tok.replace("%", ""))))
                bar_pcts.sort(key=lambda pair: pair[0])
                vals_only = [v for _, v in bar_pcts]
                if ckey == "goldetf" and len(vals_only) == 4:
                    sc["fy_chart"] = {
                        "FY 25-26": {"Regular": vals_only[0], "Direct": None, "Benchmark": vals_only[1]},
                        "FY 26-27": {"Regular": vals_only[2], "Direct": None, "Benchmark": vals_only[3]},
                    }
                elif len(vals_only) == 6:
                    sc["fy_chart"] = {
                        "FY 25-26": {"Regular": vals_only[0], "Direct": vals_only[1], "Benchmark": vals_only[2]},
                        "FY 26-27": {"Regular": vals_only[3], "Direct": vals_only[4], "Benchmark": vals_only[5]},
                    }

            m_t10 = re.search(
                r"Top 10 Holdings\s+% to NAV\s*\n(.+?)(?=\nAbsolute Returns|\nPortfolio Data|\n\d+\.\d{2}Other Sectors|\n0\.37|\nAllocation of Net Asset|\nDetailed Investment)",
                raw_text,
                re.DOTALL,
            )
            if m_t10:
                for hln in [x.strip() for x in m_t10.group(1).split("\n") if x.strip()]:
                    if hln in {"- -", "-"} or hln.startswith("Past Performance"):
                        continue
                    mh = re.match(r"^(.+?)\s+(-?\d+\.\d{2})$", hln)
                    if mh and mh.group(1).strip() != "-":
                        sc["top_10_holdings"].append({"security": mh.group(1).strip(), "pct": float(mh.group(2))})

            if "Allocation of Net Asset by Sectors" in raw_text:
                m_sec = re.search(
                    r"(\d+\.\d{2})\s*Other Sectors\s*\n((?:\d+\.\d{2}\s*\n)+)(.+?)\nAllocation of Net Asset by Sectors",
                    raw_text,
                    re.DOTALL,
                )
                if m_sec:
                    other_val = float(m_sec.group(1))
                    sec_vals = [float(v) for v in re.findall(r"\d+\.\d{2}", m_sec.group(2))]
                    sec_names = [x.strip() for x in m_sec.group(3).split("\n") if x.strip()]
                    if len(sec_vals) == len(sec_names):
                        for s_nm, s_vl in zip(reversed(sec_names), reversed(sec_vals)):
                            sc["sectors"].append({"sector": s_nm, "pct": s_vl})
                        sc["sectors"].append({"sector": "Other Sectors", "pct": other_val})

            if "Allocation of Net Asset Class" in raw_text:
                m_dac = re.search(
                    r"((?:\d+\.\d{2}\s*\n){4,8})(.+?)\nAllocation of Net Asset Class",
                    raw_text,
                    re.DOTALL,
                )
                if m_dac:
                    ac_vals = [float(v) for v in re.findall(r"\d+\.\d{2}", m_dac.group(1))]
                    raw_ac_lines = [x.strip() for x in m_dac.group(2).split("\n") if x.strip()]
                    merged_ac_names: List[str] = []
                    skip_next = False
                    for idx_l, ln_ac in enumerate(raw_ac_lines):
                        if skip_next:
                            skip_next = False
                            continue
                        if ln_ac.endswith("Current") and idx_l + 1 < len(raw_ac_lines):
                            merged_ac_names.append(f"{ln_ac} {raw_ac_lines[idx_l + 1]}")
                            skip_next = True
                        else:
                            merged_ac_names.append(ln_ac)
                    if len(ac_vals) == len(merged_ac_names):
                        for a_nm, a_vl in zip(reversed(merged_ac_names), reversed(ac_vals)):
                            sc["asset_class"][a_nm] = a_vl

            right_items = [it for it in coords if it["x"] > 430 and 145 <= it["y"] <= 420]
            y_mcap = next((it["y"] for it in right_items if "Market Capitalization" in it["text"]), None)
            y_cred = next((it["y"] for it in right_items if "Credit Rating" in it["text"]), None)
            y_acls = next((it["y"] for it in right_items if it["text"] == "Asset Class"), None)
            if y_acls is None and ckey in {"goldetf", "goldetffof"}:
                y_acls = next((it["y"] for it in coords if it["x"] > 430 and it["text"] == "Asset Class"), None)

            if y_mcap is not None:
                y_low_bound = (y_acls + 5.0) if y_acls else 290.0
                mcap_num_items = []
                for it in right_items:
                    if y_low_bound < it["y"] < y_mcap:
                        for idx_n, nv in enumerate(split_concatenated_decimals(it["text"])):
                            mcap_num_items.append({"x": it["x"] + idx_n * 18.0, "y": it["y"], "val": nv})
                if len(mcap_num_items) == 4:
                    cx, cy = 508.0, (max(i["y"] for i in mcap_num_items) + min(i["y"] for i in mcap_num_items)) / 2.0
                    for item in mcap_num_items:
                        item["angle"] = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
                    ms = sorted(mcap_num_items, key=lambda d: d["angle"])
                    sc["market_cap"] = {
                        "Large Cap": ms[0]["val"],
                        "Mid Cap": ms[1]["val"],
                        "Small Cap": ms[2]["val"],
                        "Cash, Cash Equivalents And Others": ms[3]["val"],
                    }

            if y_cred is not None:
                cred_nums = []
                for it in right_items:
                    if 328.0 < it["y"] < y_cred:
                        for idx_n, nv in enumerate(split_concatenated_decimals(it["text"])):
                            cred_nums.append({"x": it["x"] + idx_n * 15.0, "y": it["y"], "val": nv})
                if len(cred_nums) == 5:
                    cx, cy = 508.0, 368.0
                    for item in cred_nums:
                        item["angle"] = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
                    cs = sorted(cred_nums, key=lambda d: d["angle"])
                    sc["credit_rating"] = {
                        "A1+": cs[0]["val"],
                        "SOVEREIGN": cs[1]["val"],
                        "AAA & Equivalent": cs[2]["val"],
                        "Alternative Investment Fund Units": cs[3]["val"],
                        "Cash & Cash Equivalent": cs[4]["val"],
                    }

            if y_acls is not None and not sc["asset_class"]:
                ac_zone = [it for it in coords if it["x"] > 430 and (y_acls - 135.0) <= it["y"] < y_acls]
                ac_nums = []
                for it in ac_zone:
                    for idx_n, nv in enumerate(split_concatenated_decimals(it["text"])):
                        ac_nums.append({"x": it["x"] + idx_n * 12.0, "y": it["y"], "val": nv})
                if ac_nums:
                    cx = 508.0
                    cy = (max(i["y"] for i in ac_nums) + min(i["y"] for i in ac_nums)) / 2.0
                    for item in ac_nums:
                        item["angle"] = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
                    asort = sorted(ac_nums, key=lambda d: d["angle"])
                    if len(asort) == 2:
                        k0 = "Gold" if ckey == "goldetf" else ("Commodities Gold" if ckey == "goldetffof" else "Equity Shares")
                        sc["asset_class"] = {k0: asort[0]["val"], "Cash & Cash Equivalent": asort[1]["val"]}
                    elif len(asort) == 3:
                        if ckey == "arbitrage":
                            sc["asset_class"] = {
                                "Equity (Hedged)": asort[0]["val"],
                                "Mutual Fund Units": asort[1]["val"],
                                "Cash & Cash Equivalent": asort[2]["val"],
                            }
                        else:
                            sc["asset_class"] = {
                                "Equity Shares": asort[0]["val"],
                                "Non Convertible Debentures": asort[1]["val"],
                                "Cash & Cash Equivalent": asort[2]["val"],
                            }
                    elif len(asort) == 8 and ckey == "multiasset":
                        vd = [d["val"] for d in asort]
                        sc["asset_class"] = {
                            "Equity Shares": vd[0],
                            "Non Convertible Debentures": vd[1],
                            "Gold": vd[2],
                            "Cash & Cash Equivalent": vd[3],
                            "Silver": vd[4],
                            "Real Estate Investment Trusts": vd[5],
                            "Mutual Fund Units": vd[6],
                            "Commercial Papers": vd[7],
                        }

            for q_lbl, q_pat in [
                ("Modified Duration (Years)", r"Modified Duration \(Years\)\s+(-?\d+\.\d+)"),
                ("Macaulay Duration (Years)", r"Macaulay Duration \(Years\)\s+(-?\d+\.\d+)"),
                ("Average Maturity (Years)", r"Average Maturity \(Years\)\s+(-?\d+\.\d+)"),
                ("Yield to Maturity (%)", r"Yield to Maturity \(%\)\s*/\s*Annualised\s*Portfolio Yield \(%\)\s+(-?\d+\.\d+)%?"),
                ("Equity Turnover", r"Equity Turnover\s+(-|\d+\.\d+)"),
                ("Gross Exposure Turnover", r"Gross Exposure Turnover\s+(-|\d+\.\d+)"),
                ("Tracking Error (%)", r"Tracking Error \(%\)\s+(-?\d+\.\d+)"),
                ("Tracking Difference (%)", r"Tracking Difference \(%\)\s+(-?\d+\.\d+)"),
            ]:
                mq = re.search(q_pat, raw_text, re.DOTALL)
                if mq:
                    sc["quants"][q_lbl] = mq.group(1).strip()

            m_ir = re.search(
                r"Information Ratio \(1 Year\)\s*\nRegular\s+(-?\d+\.\d+|-)\s*\nDirect\s+(-?\d+\.\d+|-)",
                raw_text,
            )
            if m_ir:
                sc["quants"]["Information Ratio - Regular"] = m_ir.group(1).strip()
                sc["quants"]["Information Ratio - Direct"] = m_ir.group(2).strip()

            m_bse = re.search(r"BSE script code\s+(\S+)", raw_text)
            if m_bse:
                sc["bse_code"] = m_bse.group(1).strip()
            m_nse = re.search(r"NSE Symbol\s+(\S+)", raw_text)
            if m_nse:
                sc["nse_symbol"] = m_nse.group(1).strip()

        if is_page2:
            y_hdr_chg = next(
                (it["y"] for it in coords if "Securities Added" in it["text"] or "Deleted / Reduced" in it["text"]),
                712.0,
            )
            y_stop_chg = next(
                (
                    it["y"]
                    for it in coords
                    if any(
                        s in it["text"]
                        for s in ["Description/Inference", "Additional Disclosure", "PRC Matrix", "Listing approval", "Past Performance is not"]
                    )
                    and it["y"] < y_hdr_chg - 20
                ),
                450.0,
            )
            left_items = sorted(
                [it for it in coords if it["x"] < 295 and (y_stop_chg + 8) < it["y"] < (y_hdr_chg - 4)],
                key=lambda d: (-d["y"], d["x"]),
            )
            raw_rows: List[List[Dict[str, Any]]] = []
            for it in left_items:
                if raw_rows and abs(raw_rows[-1][0]["y"] - it["y"]) <= 4.0:
                    raw_rows[-1].append(it)
                else:
                    raw_rows.append([it])

            pending_side: Optional[str] = None
            pending_parts: List[str] = []
            for r_items in raw_rows:
                row_txt = " ".join(x["text"] for x in sorted(r_items, key=lambda k: k["x"])).strip()
                if re.fullmatch(r"[-\s]+", row_txt):
                    continue
                side = "Added" if min(x["x"] for x in r_items) < 140.0 else "Deleted / Reduced"
                m_end_num = re.match(r"^(.+?)\s+(\d+\.\d{2})$", row_txt)
                if m_end_num:
                    nm_part = m_end_num.group(1).strip()
                    full_nm = " ".join(pending_parts + [nm_part]) if (pending_parts and pending_side == side) else nm_part
                    pending_parts, pending_side = [], None
                    if full_nm != "-":
                        sc["major_changes"].append({"type": side, "security": re.sub(r"\s+", " ", full_nm), "pct": float(m_end_num.group(2))})
                else:
                    pending_parts = (pending_parts + [row_txt]) if pending_side == side else [row_txt]
                    pending_side = side

            m_tc = re.search(
                r"Change in\s+Previous Month\s+Current Month\s*\nRegular\s+(-|\d+\.\d{2}%?)\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)\s+(-|\d+\.\d{2}%?)",
                raw_text,
            )
            if m_tc:
                sc["ter_change"] = {
                    "Regular_Prev": m_tc.group(1),
                    "Regular_Curr": m_tc.group(2),
                    "Direct_Prev": m_tc.group(3),
                    "Direct_Curr": m_tc.group(4),
                }

            risk_pat = r"(Low to Moderate|Moderately High|Very High|Moderate|High|Low)"
            m_rc = re.search(
                rf"Changes in Risk-o-Meter of scheme.*?\nScheme\s+{risk_pat}\s+{risk_pat}\s*\nBenchmark\s+{risk_pat}\s+{risk_pat}",
                raw_text,
                re.DOTALL | re.IGNORECASE,
            )
            if m_rc:
                sc["riskometer_change"] = {
                    "Scheme_Prev": m_rc.group(1),
                    "Scheme_Curr": m_rc.group(2),
                    "Benchmark_Prev": m_rc.group(3),
                    "Benchmark_Curr": m_rc.group(4),
                }

            if "Changes in Credit Quality" in raw_text:
                m_cq = re.search(
                    r"Changes in Credit Quality\s*\nName\s+of\s+security\s+Rating Previous\s+Month\s+Rating Current\s+Month\s*\n([^\n]+)",
                    raw_text,
                    re.DOTALL,
                )
                if m_cq:
                    sc["credit_quality_change"].append(m_cq.group(1).strip())

            if "PRC Matrix" in raw_text:
                m_prc = re.search(r"\b([ABC]-(?:III|II|I))\b", raw_text)
                if m_prc:
                    sc["prc_matrix"] = m_prc.group(1)

            if "Additional Disclosure by AMC" in raw_text or "Total Amount Invested" in raw_text:
                sip_data: Dict[str, Any] = {"present": True}
                m_inv = re.search(
                    r"Total Amount Invested.*?\s+([\d,]+|NA)\s+(?:([\d,]+|NA)\s+)?(?:([\d,]+|NA)\s+)?([\d,]+|NA)",
                    raw_text,
                )
                if m_inv:
                    sip_data["Invested_SI"] = safe_float(m_inv.group(1))
                    sip_data["Invested_1Y"] = safe_float(m_inv.group(4))

                m_bm1 = re.search(
                    r"\n([^\n]+?\(%\)#)\s+(-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(-?\d+\.\d{2}|NA)",
                    raw_text,
                )
                if m_bm1:
                    sip_data["BM_SI"], sip_data["BM_1Y"] = safe_float(m_bm1.group(2)), safe_float(m_bm1.group(3))

                m_bm2 = re.search(
                    r"\n([^\n]+?\(%\)##)\s+(-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(-?\d+\.\d{2}|NA)",
                    raw_text,
                )
                if m_bm2:
                    sip_data["AddBM_SI"], sip_data["AddBM_1Y"] = safe_float(m_bm2.group(2)), safe_float(m_bm2.group(3))

                for p_tag, p_rx in [("Reg", r"Regular\s*-\s*plan"), ("Dir", r"Direct\s*-\s*plan")]:
                    mb = re.search(
                        rf"{p_rx}\s*\nMarket Value[^\n]*?\s+([\d,]+|NA)\s+(?:[\d,]+|NA)\s+(?:[\d,]+|NA)\s+([\d,]+|NA)\s*\nReturns \(Annualised\) \(%\)\s+(-?\d+\.\d{{2}}|NA)\s+(?:-?\d+\.\d{{2}}|NA)\s+(?:-?\d+\.\d{{2}}|NA)\s+(-?\d+\.\d{{2}}|NA)",
                        raw_text,
                    )
                    if mb:
                        sip_data[f"{p_tag}_MV_SI"] = safe_float(mb.group(1))
                        sip_data[f"{p_tag}_MV_1Y"] = safe_float(mb.group(2))
                        sip_data[f"{p_tag}_Ret_SI"] = safe_float(mb.group(3))
                        sip_data[f"{p_tag}_Ret_1Y"] = safe_float(mb.group(4))

                sc["sip_table"] = sip_data

    report_dt = max(report_dates_found) if report_dates_found else None
    for sc in schemes.values():
        if report_dt and sc["allotment_dt"]:
            days = (report_dt - sc["allotment_dt"]).days
            sc["age_months"] = round(days / 30.4375, 2)
            sc["age_days"] = days

    return {
        "report_dt": report_dt,
        "report_month_str": report_dt.strftime("%B %Y") if report_dt else "Detected Month",
        "schemes": schemes,
        "scheme_order": scheme_order,
        "total_pages": len(reader.pages),
    }
