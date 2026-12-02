import io
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pdfplumber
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


def extract_plumber_coords(pl_page: pdfplumber.page.Page) -> List[Dict[str, Any]]:
    """Extracts words with exact PDF bottom-up (x, y) coordinates using pdfplumber (version-proof)."""
    page_h = float(pl_page.height)
    words = pl_page.extract_words(x_tolerance=2.5, y_tolerance=2.5, keep_blank_chars=False)
    if not words:
        return []

    # Group words on the same horizontal line & close x-proximity into clean phrases
    words_sorted = sorted(words, key=lambda w: (round(w["top"], 1), w["x0"]))
    merged: List[Dict[str, Any]] = []
    for w in words_sorted:
        txt = (
            w["text"]
            .replace("/uniFB06", "st")
            .replace("\uf097", "•")
            .replace("‘", "'")
            .replace("’", "'")
            .strip()
        )
        if not txt:
            continue
        y_bot = page_h - float(w["bottom"])
        x0 = float(w["x0"])
        x1 = float(w["x1"])
        if (
            merged
            and abs(merged[-1]["top"] - float(w["top"])) <= 2.8
            and 0 <= (x0 - merged[-1]["x1"]) <= 10.0
        ):
            merged[-1]["text"] += " " + txt
            merged[-1]["x1"] = x1
        else:
            merged.append({"x": x0, "x1": x1, "y": y_bot, "top": float(w["top"]), "text": txt})
    return merged


def parse_factsheet_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    pl_pdf = pdfplumber.open(io.BytesIO(pdf_bytes))

    schemes: Dict[str, Dict[str, Any]] = {}
    scheme_order: List[str] = []
    report_dates_found: List[datetime] = []

    try:
        for p_idx, pl_page in enumerate(pl_pdf.pages):
            py_text = reader.pages[p_idx].extract_text() or ""
            pl_text = pl_page.extract_text(x_tolerance=2, y_tolerance=3) or ""
            # Use pypdf stream for multi-column block regexes, fallback to pdfplumber text
            raw_text = (py_text if len(py_text) > 200 else pl_text)
            raw_text = (
                raw_text.replace("/uniFB06", "st")
                .replace("\uf097", "•")
                .replace("‘", "'")
                .replace("’", "'")
            )
            pl_clean = (
                pl_text.replace("/uniFB06", "st")
                .replace("\uf097", "•")
                .replace("‘", "'")
                .replace("’", "'")
            )

            coords = extract_plumber_coords(pl_page)
            if not coords and len(raw_text) < 40:
                continue

            # Robust Scheme Title Detection (Top 16% of page via pdfplumber words + regex fallback)
            title_line = ""
            top_phrases = sorted([it for it in coords if it["top"] < 110 and it["x"] < 420], key=lambda d: (d["top"], d["x"]))
            for it in top_phrases:
                tc = it["text"].strip()
                m_t = re.search(
                    r"(The\s+Wealth\s+Company\s+[A-Za-z0-9 &\-]+?(?:Fund|ETF\s+FOF|Gold\s+ETF|ETF|FOF))",
                    tc,
                    re.IGNORECASE,
                )
                if m_t:
                    cand = re.sub(r"\s*MUTUAL\s+FUND\s*$", "", m_t.group(1), flags=re.IGNORECASE).strip()
                    if " - " not in cand and "Growth" not in cand:
                        title_line = cand
                        break

            if not title_line:
                for src_txt in (pl_clean, raw_text):
                    for ln in [x.strip() for x in src_txt.split("\n") if x.strip()][:15]:
                        m_t2 = re.match(
                            r"^(The\s+Wealth\s+Company\s+[A-Za-z0-9 &]+?(?:Fund|ETF\s+FOF|ETF|FOF))(?:\s+MUTUAL\s+FUND)?$",
                            ln,
                            re.IGNORECASE,
                        )
                        if m_t2 and " - " not in ln and "Growth" not in ln:
                            title_line = m_t2.group(1).strip()
                            break
                    if title_line:
                        break

            if not title_line:
                continue

            ckey = canonical_scheme_key(title_line)
            if not ckey:
                continue

            printed_page = next(
                (it["text"] for it in coords if (it["y"] < 45 or it["top"] < 110) and re.fullmatch(r"\d{2}", it["text"])),
                "",
            )

            combined_check = f"{raw_text}\n{pl_clean}"
            is_page1 = ("Fund Details" in combined_check) or ("Date of Allotment" in combined_check)
            is_page2 = ("Major Changes" in combined_check) or ("Changes in Expense Ratio" in combined_check)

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
            if printed_page and printed_page not in sc["printed_pages"]:
                sc["printed_pages"].append(printed_page)

            if is_page1:
                # Left column items (x < 178) sorted top-to-bottom for rock-solid Fund Details extraction
                left_col_lines = [
                    it["text"]
                    for it in sorted([c for c in coords if c["x"] < 178], key=lambda d: (round(d["top"], 1), d["x"]))
                ]
                left_col_txt = "\n".join(left_col_lines)

                for src in (raw_text, pl_clean):
                    m_type = re.search(
                        r"Type of Scheme:\s*(.+?)(?=Product labeling:|0\d|\n\d{2}\n|MUTUAL FUND)",
                        src,
                        re.DOTALL,
                    )
                    if m_type:
                        sc["type_of_scheme"] = re.sub(r"\s+", " ", m_type.group(1)).strip()
                        break
                sc["category"] = infer_scheme_category(ckey, sc["type_of_scheme"], sc["fund_name"])

                for src in (left_col_txt, raw_text, pl_clean):
                    m_allot = re.search(r"Date of Allotment:\s*([^\n]+)", src)
                    if m_allot:
                        sc["allotment_date"] = m_allot.group(1).strip()
                        sc["allotment_dt"] = parse_date_flexible(sc["allotment_date"])
                        break

                for src in (left_col_txt, raw_text):
                    m_bm = re.search(r"Benchmark\s*Index\s*:\s*(.+?)(?=\nNAV\b)", src, re.DOTALL)
                    if m_bm:
                        sc["benchmark"] = re.sub(r"\s+", " ", m_bm.group(1)).strip()
                        break

                # NAV Extraction (Coordinate row-stitching in left column + regex fallback)
                nav_y_hdr = next((c["top"] for c in coords if c["x"] < 178 and c["text"] == "NAV"), None)
                aum_y_hdr = next((c["top"] for c in coords if c["x"] < 178 and "AUM as on" in c["text"]), None)
                if nav_y_hdr is not None and aum_y_hdr is not None:
                    nav_zone = [c for c in coords if c["x"] < 178 and (nav_y_hdr + 2) < c["top"] < (aum_y_hdr - 2)]
                    # Group by row top (~3pt)
                    n_rows: List[List[Dict[str, Any]]] = []
                    for nz in sorted(nav_zone, key=lambda d: (d["top"], d["x"])):
                        if n_rows and abs(n_rows[-1][0]["top"] - nz["top"]) <= 3.5:
                            n_rows[-1].append(nz)
                        else:
                            n_rows.append([nz])
                    for nr in n_rows:
                        r_str = " ".join(x["text"] for x in sorted(nr, key=lambda k: k["x"])).strip()
                        m_nv = re.match(r"^(.+?)\s+(\d+\.\d{3,4})$", r_str)
                        if m_nv:
                            sc["navs"][m_nv.group(1).strip()] = float(m_nv.group(2))

                if not sc["navs"]:
                    m_nav_blk = re.search(r"\bNAV\b\s*(.+?)(?=AUM as on)", raw_text, re.DOTALL)
                    if m_nav_blk:
                        for nln in [x.strip() for x in m_nav_blk.group(1).split("\n") if x.strip()]:
                            m_in = re.match(r"^(.+?)\s+(\d+\.\d{3,4})$", nln)
                            if m_in:
                                sc["navs"][m_in.group(1).strip()] = float(m_in.group(2))

                for src in (left_col_txt, raw_text, pl_clean):
                    if sc["aum_cr"] is None:
                        m_aum = re.search(
                            r"(?<!A)AUM as on\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s*'?\s*\d{2,4})\s*[`₹]?\s*(\d[\d,]*\.\d{2})\s*Crore",
                            src,
                        )
                        if m_aum:
                            sc["aum_date"] = re.sub(r"\s+", " ", m_aum.group(1)).strip()
                            sc["aum_cr"] = float(m_aum.group(2).replace(",", ""))
                            dt_r = parse_date_flexible(sc["aum_date"])
                            if dt_r:
                                report_dates_found.append(dt_r)
                    if sc["aaum_cr"] is None:
                        m_aaum = re.search(
                            r"AAUM as on\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s*'?\s*\d{2,4})\s*[`₹]?\s*(\d[\d,]*\.\d{2})\s*Crore",
                            src,
                        )
                        if m_aaum:
                            sc["aaum_date"] = re.sub(r"\s+", " ", m_aaum.group(1)).strip()
                            sc["aaum_cr"] = float(m_aaum.group(2).replace(",", ""))

                flat_txt = re.sub(r"\s+", " ", f"{raw_text} {pl_clean}")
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
                    left_col_txt + "\n" + raw_text,
                ):
                    nm_clean = fm_name.strip()
                    if not any(x["name"] == nm_clean for x in sc["fund_managers"]):
                        sc["fund_managers"].append(
                            {"name": nm_clean, "experience": fm_exp.strip(), "managing_since": fm_since.strip()}
                        )

                m_fn = re.search(r"The total number of schemes managed by\s+(.+?)\.", flat_txt)
                if m_fn:
                    for pair in re.findall(r"((?:Ms\.|Mr\.|Mrs\.)\s+[A-Za-z ]+?)\s+is\s+(\d+)", m_fn.group(1)):
                        sc["footnote_manager_counts"][pair[0].strip()] = int(pair[1])

                for src in (left_col_txt, raw_text):
                    if not sc["ter_regular_raw"]:
                        m_ter = re.search(
                            r"Regular\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)",
                            src,
                        )
                        if m_ter:
                            sc["ter_regular_raw"] = m_ter.group(1).strip()
                            sc["ter_direct_raw"] = m_ter.group(2).strip()
                            sc["ter_regular"] = safe_float(sc["ter_regular_raw"])
                            sc["ter_direct"] = safe_float(sc["ter_direct_raw"])

                m_sip_min = re.search(r"SIP Amount:\s*([^\n]+)", left_col_txt + "\n" + raw_text)
                if m_sip_min:
                    sc["min_sip"] = m_sip_min.group(1).strip()
                m_lump_min = re.search(r"Lumpsum Amount:\s*([^\n]+)", left_col_txt + "\n" + raw_text)
                if m_lump_min:
                    sc["min_lumpsum"] = m_lump_min.group(1).strip()
                m_exit = re.search(r"Exit load\s*\n(.+?)(?=\nLoad Structure|\nRegular|\nTotal Expense)", left_col_txt + "\n" + raw_text, re.DOTALL)
                if m_exit:
                    sc["exit_load"] = re.sub(r"\s+", " ", m_exit.group(1)).strip()

                # Performance Returns Table
                for src in (raw_text, pl_clean):
                    m_perf_hdr = re.search(r"(Compounded|Simple)\s+Annualised Returns\*", src)
                    if m_perf_hdr:
                        sc["returns_heading"] = f"{m_perf_hdr.group(1)} Annualised Returns"
                        for period_lbl in ["1 Year", "3 Year", "5 Year", "Since Inception"]:
                            m_pr = re.search(
                                rf"{period_lbl}\s+(-?\d+\.\d{{2}}|NA|-)\s+(-?\d+\.\d{{2}}|NA|-)?\s*(-?\d+\.\d{{2}}|NA|-)",
                                src,
                            )
                            if m_pr:
                                g1, g2, g3 = m_pr.group(1), m_pr.group(2), m_pr.group(3)
                                sc["returns_table"][period_lbl] = {
                                    "Regular": g1,
                                    "Direct": "-" if not g2 else g2,
                                    "Benchmark": g3,
                                }
                        break

                # FY Chart (Center Column 175 <= x <= 435, 430 <= y <= 575)
                fy_items = [it for it in coords if 175 <= it["x"] <= 435 and 430 <= it["y"] <= 575]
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

                # Top 10 Holdings (Coordinate-scoped center box 180 <= x <= 435)
                y_t10_hdr = next((it["top"] for it in coords if 175 <= it["x"] <= 435 and "Top 10 Holdings" in it["text"]), None)
                y_sec_hdr = next(
                    (it["top"] for it in coords if 175 <= it["x"] <= 435 and "Allocation of Net Asset" in it["text"]),
                    None,
                )
                if y_t10_hdr is not None:
                    t10_low = (y_sec_hdr - 4.0) if y_sec_hdr else (y_t10_hdr + 145.0)
                    t10_zone = [it for it in coords if 180 <= it["x"] <= 435 and (y_t10_hdr + 4) < it["top"] < t10_low]
                    t_rows: List[List[Dict[str, Any]]] = []
                    for tz in sorted(t10_zone, key=lambda d: (d["top"], d["x"])):
                        if t_rows and abs(t_rows[-1][0]["top"] - tz["top"]) <= 3.5:
                            t_rows[-1].append(tz)
                        else:
                            t_rows.append([tz])
                    for tr in t_rows:
                        r_s = " ".join(x["text"] for x in sorted(tr, key=lambda k: k["x"])).strip()
                        mh = re.match(r"^(.+?)\s+(-?\d+\.\d{2})$", r_s)
                        if mh and mh.group(1).strip() not in {"-", "- -", "Top 10 Holdings % to NAV"}:
                            sc["top_10_holdings"].append({"security": mh.group(1).strip(), "pct": float(mh.group(2))})

                # Sector Allocation / Debt Asset Class Bar Chart (Center Column below y_sec_hdr)
                if y_sec_hdr is not None:
                    y_perf_hdr = next(
                        (it["top"] for it in coords if 175 <= it["x"] <= 435 and it["top"] > y_sec_hdr and ("Fund Performance" in it["text"] or "Annualised Returns" in it["text"] or "Compound" in it["text"] or "Simple" in it["text"])),
                        float(pl_page.height) - 25.0,
                    )
                    sec_zone = [it for it in coords if 180 <= it["x"] <= 435 and (y_sec_hdr + 4) < it["top"] < (y_perf_hdr - 4)]
                    s_rows: List[List[Dict[str, Any]]] = []
                    for sz in sorted(sec_zone, key=lambda d: (d["top"], d["x"])):
                        if s_rows and abs(s_rows[-1][0]["top"] - sz["top"]) <= 4.0:
                            s_rows[-1].append(sz)
                        else:
                            s_rows.append([sz])

                    is_sector_chart = any("by Sectors" in it["text"] for it in coords if 175 <= it["x"] <= 435)
                    parsed_bars: List[Tuple[str, float]] = []
                    pending_lbl = ""
                    for sr in s_rows:
                        r_s = " ".join(x["text"] for x in sorted(sr, key=lambda k: k["x"])).strip()
                        r_s = re.sub(r"(\d+\.\d{2})\s*(Other Sectors)", r"\2 \1", r_s)
                        m_b = re.match(r"^(.+?)\s+(\d+\.\d{2})$", r_s)
                        if m_b:
                            lbl_b = (f"{pending_lbl} {m_b.group(1)}" if pending_lbl else m_b.group(1)).strip()
                            pending_lbl = ""
                            parsed_bars.append((lbl_b, float(m_b.group(2))))
                        elif not re.fullmatch(r"[\d.\s%]+", r_s):
                            pending_lbl = f"{pending_lbl} {r_s}".strip()

                    if parsed_bars:
                        if is_sector_chart:
                            for s_nm, s_vl in parsed_bars:
                                sc["sectors"].append({"sector": s_nm, "pct": s_vl})
                        else:
                            for a_nm, a_vl in parsed_bars:
                                sc["asset_class"][a_nm] = a_vl

                # Right-Column Donut Charts (x > 430)
                right_items = [it for it in coords if it["x"] > 430 and 130 <= it["y"] <= 510]
                y_mcap = next((it["y"] for it in right_items if "Market Capitalization" in it["text"]), None)
                y_cred = next((it["y"] for it in right_items if "Credit Rating" in it["text"]), None)
                y_acls = next((it["y"] for it in right_items if "Asset Class" in it["text"]), None)

                if y_mcap is not None:
                    y_low_b = (y_acls + 5.0) if y_acls else 290.0
                    mcap_nums = []
                    for it in right_items:
                        if y_low_b < it["y"] < y_mcap:
                            for idx_n, nv in enumerate(split_concatenated_decimals(it["text"])):
                                mcap_nums.append({"x": it["x"] + idx_n * 18.0, "y": it["y"], "val": nv})
                    if len(mcap_nums) == 4:
                        cx = 508.0
                        cy = (max(i["y"] for i in mcap_nums) + min(i["y"] for i in mcap_nums)) / 2.0
                        for item in mcap_nums:
                            item["angle"] = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
                        ms = sorted(mcap_nums, key=lambda d: d["angle"])
                        sc["market_cap"] = {
                            "Large Cap": ms[0]["val"],
                            "Mid Cap": ms[1]["val"],
                            "Small Cap": ms[2]["val"],
                            "Cash, Cash Equivalents And Others": ms[3]["val"],
                        }

                if y_cred is not None:
                    cred_nums = []
                    for it in right_items:
                        if 325.0 < it["y"] < y_cred:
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
                    ac_zone = [it for it in right_items if (y_acls - 135.0) <= it["y"] < y_acls]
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

                q_src = left_col_txt + "\n" + raw_text + "\n" + pl_clean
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
                    mq = re.search(q_pat, q_src, re.DOTALL)
                    if mq:
                        sc["quants"][q_lbl] = mq.group(1).strip()

                m_ir = re.search(
                    r"Information Ratio \(1 Year\)\s*\nRegular\s+(-?\d+\.\d+|-)\s*\nDirect\s+(-?\d+\.\d+|-)",
                    q_src,
                )
                if m_ir:
                    sc["quants"]["Information Ratio - Regular"] = m_ir.group(1).strip()
                    sc["quants"]["Information Ratio - Direct"] = m_ir.group(2).strip()

                m_bse = re.search(r"BSE script code\s+(\S+)", q_src)
                if m_bse:
                    sc["bse_code"] = m_bse.group(1).strip()
                m_nse = re.search(r"NSE Symbol\s+(\S+)", q_src)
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
                            for s in ["Description/Inference", "Additional Disclosure", "PRC Matrix", "Listing approval", "Sr. No."]
                        )
                        and it["y"] < y_hdr_chg - 20
                    ),
                    450.0,
                )
                chg_zone = [it for it in coords if it["x"] < 298 and (y_stop_chg + 6) < it["y"] < (y_hdr_chg - 3)]

                # Separate right-hand Change % column (x >= 220) from security name columns (x < 220)
                pct_anchors: List[Dict[str, Any]] = []
                name_frags: List[Dict[str, Any]] = []
                for it in chg_zone:
                    txt_c = it["text"].strip()
                    if re.fullmatch(r"[-\s]+", txt_c):
                        continue
                    m_only_num = re.fullmatch(r"(\d+\.\d{2})", txt_c)
                    if m_only_num and it["x"] >= 215:
                        pct_anchors.append({"y": it["y"], "pct": float(m_only_num.group(1)), "inline_name": None, "x": it["x"]})
                    else:
                        m_glued = re.match(r"^(.+?)\s+(\d+\.\d{2})$", txt_c)
                        if m_glued and it["x"] < 215:
                            pct_anchors.append({
                                "y": it["y"],
                                "pct": float(m_glued.group(2)),
                                "inline_name": m_glued.group(1).strip(),
                                "x": it["x"],
                            })
                        elif it["x"] < 225:
                            name_frags.append(it)

                pct_anchors.sort(key=lambda d: -d["y"])
                used_frag_ids = set()

                for idx_a, anc in enumerate(pct_anchors):
                    ay = anc["y"]
                    upper_mid = (pct_anchors[idx_a - 1]["y"] + ay) / 2.0 if idx_a > 0 else (y_hdr_chg - 2.0)
                    lower_mid = (ay + pct_anchors[idx_a + 1]["y"]) / 2.0 if idx_a + 1 < len(pct_anchors) else (y_stop_chg + 4.0)

                    matched_frags = [
                        f for i_f, f in enumerate(name_frags)
                        if i_f not in used_frag_ids and lower_mid <= f["y"] <= upper_mid and abs(f["y"] - ay) <= 11.5
                    ]
                    for f in matched_frags:
                        used_frag_ids.add(name_frags.index(f))

                    matched_frags.sort(key=lambda f: (-round(f["y"], 1), f["x"]))
                    parts = [f["text"].strip() for f in matched_frags]
                    if anc["inline_name"]:
                        parts.append(anc["inline_name"])

                    full_nm = re.sub(r"\s+", " ", " ".join(parts)).strip()
                    if not full_nm or full_nm == "-":
                        continue

                    min_x = min([f["x"] for f in matched_frags] + ([anc["x"]] if anc["inline_name"] else [999.0]))
                    side = "Added" if min_x < 140.0 else "Deleted / Reduced"
                    sc["major_changes"].append({"type": side, "security": full_nm, "pct": anc["pct"]})
                            )
                    else:
                        pending_parts = (pending_parts + [row_txt]) if pending_side == side else [row_txt]
                        pending_side = side

                p2_src = pl_clean + "\n" + raw_text
                m_tc = re.search(
                    r"Regular\s+(-|\d+\.\d{2}%?)\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)\s+(-|\d+\.\d{2}%?)",
                    p2_src,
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
                    rf"Scheme\s+{risk_pat}\s+{risk_pat}\s*\nBenchmark\s+{risk_pat}\s+{risk_pat}",
                    p2_src,
                    re.DOTALL | re.IGNORECASE,
                )
                if m_rc:
                    sc["riskometer_change"] = {
                        "Scheme_Prev": m_rc.group(1),
                        "Scheme_Curr": m_rc.group(2),
                        "Benchmark_Prev": m_rc.group(3),
                        "Benchmark_Curr": m_rc.group(4),
                    }

                if "Changes in Credit Quality" in p2_src:
                    m_cq = re.search(r"Rating Current\s*Month\s*\n([^\n]+)", p2_src, re.DOTALL)
                    if m_cq:
                        sc["credit_quality_change"].append(m_cq.group(1).strip())

                if "PRC Matrix" in p2_src:
                    m_prc = re.search(r"\b([ABC]-(?:III|II|I))\b", p2_src)
                    if m_prc:
                        sc["prc_matrix"] = m_prc.group(1)

                if "Additional Disclosure by AMC" in p2_src or "Total Amount Invested" in p2_src:
                    sip_data: Dict[str, Any] = {"present": True}
                    m_inv = re.search(
                        r"Total Amount Invested.*?\s+([\d,]+|NA)\s+(?:([\d,]+|NA)\s+)?(?:([\d,]+|NA)\s+)?([\d,]+|NA)",
                        p2_src,
                    )
                    if m_inv:
                        sip_data["Invested_SI"] = safe_float(m_inv.group(1))
                        sip_data["Invested_1Y"] = safe_float(m_inv.group(4))

                    m_bm1 = re.search(
                        r"\n([^\n]+?\(%\)#)\s+(-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(-?\d+\.\d{2}|NA)",
                        p2_src,
                    )
                    if m_bm1:
                        sip_data["BM_SI"], sip_data["BM_1Y"] = safe_float(m_bm1.group(2)), safe_float(m_bm1.group(3))

                    m_bm2 = re.search(
                        r"\n([^\n]+?\(%\)##)\s+(-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(?:-?\d+\.\d{2}|NA)\s+(-?\d+\.\d{2}|NA)",
                        p2_src,
                    )
                    if m_bm2:
                        sip_data["AddBM_SI"], sip_data["AddBM_1Y"] = safe_float(m_bm2.group(2)), safe_float(m_bm2.group(3))

                    for p_tag, p_rx in [("Reg", r"Regular\s*-\s*plan"), ("Dir", r"Direct\s*-\s*plan")]:
                        mb = re.search(
                            rf"{p_rx}\s*\nMarket Value[^\n]*?\s+([\d,]+|NA)\s+(?:[\d,]+|NA)\s+(?:[\d,]+|NA)\s+([\d,]+|NA)\s*\nReturns \(Annualised\) \(%\)\s+(-?\d+\.\d{{2}}|NA)\s+(?:-?\d+\.\d{{2}}|NA)\s+(?:-?\d+\.\d{{2}}|NA)\s+(-?\d+\.\d{{2}}|NA)",
                            p2_src,
                        )
                        if mb:
                            sip_data[f"{p_tag}_MV_SI"] = safe_float(mb.group(1))
                            sip_data[f"{p_tag}_MV_1Y"] = safe_float(mb.group(2))
                            sip_data[f"{p_tag}_Ret_SI"] = safe_float(mb.group(3))
                            sip_data[f"{p_tag}_Ret_1Y"] = safe_float(mb.group(4))

                    sc["sip_table"] = sip_data
    finally:
        pl_pdf.close()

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
