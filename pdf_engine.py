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


def extract_plumber_coords(pl_page: Any) -> List[Dict[str, Any]]:
    page_h = float(pl_page.height)
    words = pl_page.extract_words(x_tolerance=2.5, y_tolerance=2.5, keep_blank_chars=False)
    if not words:
        return []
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
        x0, x1 = float(w["x0"]), float(w["x1"])
        if merged and abs(merged[-1]["top"] - float(w["top"])) <= 2.8 and 0 <= (x0 - merged[-1]["x1"]) <= 10.0:
            merged[-1]["text"] += " " + txt
            merged[-1]["x1"] = x1
        else:
            merged.append({"x": x0, "x1": x1, "y": y_bot, "top": float(w["top"]), "text": txt})
    return merged


def parse_sip_block(coords: List[Dict[str, Any]], pl_clean: str, raw_text: str) -> Dict[str, Any]:
    """Extracts the exact 4-column Page-2 SIP table (Since Inception, 5 Years, 3 Years, 1 Year) + labels & footnotes."""
    p2_src = pl_clean + "\n" + raw_text
    if "Additional Disclosure by AMC" not in p2_src and "Total Amount Invested" not in p2_src:
        return {}

    sip: Dict[str, Any] = {
        "present": True,
        "mv_label": "Market Value (₹)",
        "bm_label": "First Tier Benchmark (%)#",
        "add_bm_label": "Additional Benchmark (%)##",
        "inception_date": "",
        "bm_footnote": "",
        "add_bm_footnote": "",
        "data_as_on": "",
        "rows": {},
    }

    flat_p2 = re.sub(r"\s+", " ", p2_src)
    m_inc = re.search(r"Inception Date\s*:\s*([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}\s+[A-Za-z]+,?\s*\d{4})", flat_p2, re.IGNORECASE)
    if m_inc:
        sip["inception_date"] = m_inc.group(1).strip()
    m_dao = re.search(r"Data as on\s+([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}\s+[A-Za-z]+,?\s*\d{4})", flat_p2, re.IGNORECASE)
    if m_dao:
        sip["data_as_on"] = m_dao.group(1).strip()
    m_fn_bm = re.search(r"(?<!#)#\s*Benchmark\s*:\s*([^,#]+?)(?=,\s*##|\s+##|$)", flat_p2, re.IGNORECASE)
    if m_fn_bm:
        sip["bm_footnote"] = m_fn_bm.group(1).strip()
    m_fn_abm = re.search(r"##\s*Additional Benchmark\s*:\s*(.+?)(?=\s+The Fund offers|\s+Data as on|\.\s|$)", flat_p2, re.IGNORECASE)
    if m_fn_abm:
        sip["add_bm_footnote"] = m_fn_abm.group(1).strip()

    # 1) Coordinate X-Column + Y-Row Extraction (handles superscript # / ## and all 4 period columns)
    hdr_top = next(
        (it["top"] for it in coords if "Since Inception" in it["text"] or (it["text"].strip() == "Particulars" and it["top"] > 300)),
        None,
    )
    if hdr_top is not None:
        stop_top = next(
            (
                it["top"]
                for it in coords
                if it["top"] > hdr_top + 30
                and ("Past performance may" in it["text"] or "The Fund offers" in it["text"] or "Inception Date:" in it["text"])
            ),
            9999.0,
        )
        hdr_band = [it for it in coords if abs(it["top"] - hdr_top) <= 6.0]
        x_si = next(((it["x"] + it["x1"]) / 2.0 for it in hdr_band if "Since" in it["text"] or "Inception" in it["text"]), 318.0)
        x_5y = next(((it["x"] + it["x1"]) / 2.0 for it in hdr_band if "5 Year" in it["text"] or it["text"].startswith("5 ")), 398.0)
        x_3y = next(((it["x"] + it["x1"]) / 2.0 for it in hdr_band if "3 Year" in it["text"] or it["text"].startswith("3 ")), 468.0)
        x_1y = next(((it["x"] + it["x1"]) / 2.0 for it in hdr_band if "1 Year" in it["text"] or it["text"].startswith("1 ")), 535.0)
        col_centers = [("SI", x_si), ("5Y", x_5y), ("3Y", x_3y), ("1Y", x_1y)]
        val_x_cutoff = x_si - 38.0

        body_items = [
            it for it in coords
            if (hdr_top + 5.0) < it["top"] < (stop_top - 2.0)
            and not re.fullmatch(r"#+", it["text"].strip())
        ]
        s_rows: List[List[Dict[str, Any]]] = []
        for bi in sorted(body_items, key=lambda d: (d["top"], d["x"])):
            if s_rows and abs(s_rows[-1][0]["top"] - bi["top"]) <= 4.5:
                s_rows[-1].append(bi)
            else:
                s_rows.append([bi])

        curr_plan = None
        bm_idx = 0
        for r_its in s_rows:
            r_sorted = sorted(r_its, key=lambda k: k["x"])
            full_r = " ".join(x["text"] for x in r_sorted).strip()
            low_r = full_r.lower()
            if re.search(r"regular\s*-\s*plan", low_r):
                curr_plan = "Reg"
                continue
            if re.search(r"direct\s*-\s*plan", low_r):
                curr_plan = "Dir"
                continue

            lbl_parts = [x["text"] for x in r_sorted if x["x"] < val_x_cutoff]
            val_parts = [x for x in r_sorted if x["x"] >= val_x_cutoff]
            if not lbl_parts or not val_parts:
                continue

            lbl_str = re.sub(r"\s+", " ", " ".join(lbl_parts)).strip()
            lbl_str = re.sub(r"\s*#+\s*$", "", lbl_str).strip()
            row_vals = {"SI": "NA", "5Y": "NA", "3Y": "NA", "1Y": "NA"}
            for vp in val_parts:
                vx = (vp["x"] + vp.get("x1", vp["x"])) / 2.0
                best_k = min(col_centers, key=lambda kv: abs(vx - kv[1]))[0]
                tok = vp["text"].strip()
                row_vals[best_k] = tok if row_vals[best_k] == "NA" else (row_vals[best_k] + tok).strip()

            ll = lbl_str.lower()
            if "total amount invested" in ll:
                sip["rows"]["Invested"] = row_vals
            elif "market value" in ll:
                sip["mv_label"] = re.sub(r"\(\s*[`₹]?\s*\)", "(₹)", lbl_str)
                sip["rows"]["Dir_MV" if curr_plan == "Dir" else "Reg_MV"] = row_vals
            elif "returns" in ll and "annualised" in ll:
                sip["rows"]["Dir_Ret" if curr_plan == "Dir" else "Reg_Ret"] = row_vals
            elif curr_plan is None and any(k in ll for k in ["%", "index", "tri", "nifty", "bse", "crisil"]):
                if bm_idx == 0:
                    sip["bm_label"] = f"{lbl_str}#"
                    sip["rows"]["BM"] = row_vals
                    bm_idx += 1
                elif bm_idx == 1:
                    sip["add_bm_label"] = f"{lbl_str}##"
                    sip["rows"]["AddBM"] = row_vals
                    bm_idx += 1

    # 2) Line-based 4-value regex fallback
    val_tok = r"(-?\d[\d,]*(?:\.\d+)?|NA|N\.A\.?|-)"
    four_end = re.compile(rf"^(.*?)\s+{val_tok}\s+{val_tok}\s+{val_tok}\s+{val_tok}\s*$")
    if len(sip["rows"]) < 7:
        for src in (pl_clean, raw_text):
            m_st = re.search(r"(?:Additional Disclosure by AMC|Particulars\s+Since Inception|Total Amount Invested)", src, re.IGNORECASE)
            if not m_st:
                continue
            curr_plan = None
            bm_idx = 0
            for ln in [x.strip() for x in src[m_st.start():].split("\n") if x.strip()]:
                lln = ln.lower()
                if re.search(r"^regular\s*-\s*plan", lln):
                    curr_plan = "Reg"
                    continue
                if re.search(r"^direct\s*-\s*plan", lln):
                    curr_plan = "Dir"
                    continue
                if lln.startswith("past performance") or lln.startswith("the fund offers"):
                    break
                m4 = four_end.match(ln)
                if not m4:
                    continue
                lraw = re.sub(r"\s*#+\s*$", "", m4.group(1)).strip()
                rv = {"SI": m4.group(2), "5Y": m4.group(3), "3Y": m4.group(4), "1Y": m4.group(5)}
                ll = lraw.lower()
                if "total amount invested" in ll and "Invested" not in sip["rows"]:
                    sip["rows"]["Invested"] = rv
                elif "market value" in ll:
                    sip["mv_label"] = re.sub(r"\(\s*[`₹]?\s*\)", "(₹)", lraw)
                    sip["rows"].setdefault("Dir_MV" if curr_plan == "Dir" else "Reg_MV", rv)
                elif "returns" in ll and "annualised" in ll:
                    sip["rows"].setdefault("Dir_Ret" if curr_plan == "Dir" else "Reg_Ret", rv)
                elif curr_plan is None:
                    if bm_idx == 0:
                        if sip["bm_label"].startswith("First Tier"):
                            sip["bm_label"] = f"{lraw}#"
                        sip["rows"].setdefault("BM", rv)
                        bm_idx += 1
                    elif bm_idx == 1:
                        if sip["add_bm_label"].startswith("Additional"):
                            sip["add_bm_label"] = f"{lraw}##"
                        sip["rows"].setdefault("AddBM", rv)
                        bm_idx += 1

    if sip["bm_footnote"] and sip["bm_label"].startswith("First Tier"):
        sip["bm_label"] = f"{sip['bm_footnote']} (%)#"
    if sip["add_bm_footnote"] and sip["add_bm_label"].startswith("Additional"):
        sip["add_bm_label"] = f"{sip['add_bm_footnote']} (%)##"

    for rk, rdict in sip["rows"].items():
        for pk in ("SI", "5Y", "3Y", "1Y"):
            sip[f"{rk}_{pk}"] = safe_float(rdict.get(pk))
    return sip


@st.cache_data(show_spinner=False)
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
            raw_text = (py_text if len(py_text) > 200 else pl_text)
            raw_text = raw_text.replace("/uniFB06", "st").replace("\uf097", "•").replace("‘", "'").replace("’", "'")
            pl_clean = pl_text.replace("/uniFB06", "st").replace("\uf097", "•").replace("‘", "'").replace("’", "'")

            coords = extract_plumber_coords(pl_page)
            if not coords and len(raw_text) < 40:
                continue

            title_line = ""
            top_phrases = sorted([it for it in coords if it["top"] < 110 and it["x"] < 420], key=lambda d: (d["top"], d["x"]))
            for it in top_phrases:
                tc = it["text"].strip()
                m_t = re.search(r"(The\s+Wealth\s+Company\s+[A-Za-z0-9 &\-]+?(?:Fund|ETF\s+FOF|Gold\s+ETF|ETF|FOF))", tc, re.IGNORECASE)
                if m_t:
                    cand = re.sub(r"\s*MUTUAL\s+FUND\s*$", "", m_t.group(1), flags=re.IGNORECASE).strip()
                    if " - " not in cand and "Growth" not in cand:
                        title_line = cand
                        break

            if not title_line:
                for src_txt in (pl_clean, raw_text):
                    for ln in [x.strip() for x in src_txt.split("\n") if x.strip()][:15]:
                        m_t2 = re.match(r"^(The\s+Wealth\s+Company\s+[A-Za-z0-9 &]+?(?:Fund|ETF\s+FOF|ETF|FOF))(?:\s+MUTUAL\s+FUND)?$", ln, re.IGNORECASE)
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
                    "canon_key": ckey, "scheme_code": KNOWN_SCHEME_CODES.get(ckey, ckey[:4].upper()),
                    "fund_name": title_line, "category": "Equity", "pdf_pages": [], "printed_pages": [],
                    "type_of_scheme": "", "allotment_date": "", "allotment_dt": None, "age_months": None,
                    "benchmark": "", "navs": {}, "aum_date": "", "aum_cr": None, "aaum_date": "", "aaum_cr": None,
                    "fund_managers": [], "footnote_manager_counts": {}, "exit_load": "", "min_sip": "", "min_lumpsum": "",
                    "ter_regular": None, "ter_regular_raw": "", "ter_direct": None, "ter_direct_raw": "",
                    "scheme_riskometer": "", "benchmark_riskometer": "", "returns_heading": "", "returns_table": {},
                    "fy_chart": {}, "top_10_holdings": [], "sectors": [], "market_cap": {}, "asset_class": {},
                    "credit_rating": {}, "quants": {}, "bse_code": "", "nse_symbol": "", "major_changes": [],
                    "ter_change": {}, "riskometer_change": {}, "credit_quality_change": [], "sip_table": {}, "prc_matrix": "",
                }
                scheme_order.append(ckey)

            sc = schemes[ckey]
            sc["pdf_pages"].append(p_idx + 1)
            if printed_page and printed_page not in sc["printed_pages"]:
                sc["printed_pages"].append(printed_page)

            if is_page1:
                left_col_lines = [it["text"] for it in sorted([c for c in coords if c["x"] < 178], key=lambda d: (round(d["top"], 1), d["x"]))]
                left_col_txt = "\n".join(left_col_lines)

                for src in (raw_text, pl_clean):
                    m_type = re.search(r"Type of Scheme:\s*(.+?)(?=Product labeling:|0\d|\n\d{2}\n|MUTUAL FUND)", src, re.DOTALL)
                    if m_type:
                        sc["type_of_scheme"] = re.sub(r"\s+", " ", m_type.group(1)).strip()
                        break
                sc["category"] = infer_scheme_category(ckey, sc["type_of_scheme"], sc["fund_name"])

                for src in (raw_text, pl_clean, left_col_txt):
                    m_allot = re.search(
                        r"Date of Allotment\s*:\s*(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+[\s,]+\d{4})",
                        src,
                        re.IGNORECASE,
                    )
                    if m_allot:
                        sc["allotment_date"] = re.sub(r"\s+", " ", m_allot.group(1)).strip()
                        sc["allotment_dt"] = parse_date_flexible(sc["allotment_date"])
                        break

                for src in (left_col_txt, raw_text):
                    m_bm = re.search(r"Benchmark\s*Index\s*:\s*(.+?)(?=\nNAV\b)", src, re.DOTALL)
                    if m_bm:
                        sc["benchmark"] = re.sub(r"\s+", " ", m_bm.group(1)).strip()
                        break

                nav_y_hdr = next((c["top"] for c in coords if c["x"] < 178 and c["text"] == "NAV"), None)
                aum_y_hdr = next((c["top"] for c in coords if c["x"] < 178 and "AUM as on" in c["text"]), None)
                if nav_y_hdr is not None and aum_y_hdr is not None:
                    nav_zone = [c for c in coords if c["x"] < 178 and (nav_y_hdr + 2) < c["top"] < (aum_y_hdr - 2)]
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
                        m_aum = re.search(r"(?<!A)AUM as on\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s*'?\s*\d{2,4})\s*[`₹]?\s*(\d[\d,]*\.\d{2})\s*Crore", src)
                        if m_aum:
                            sc["aum_date"] = re.sub(r"\s+", " ", m_aum.group(1)).strip()
                            sc["aum_cr"] = float(m_aum.group(2).replace(",", ""))
                            dt_r = parse_date_flexible(sc["aum_date"])
                            if dt_r:
                                report_dates_found.append(dt_r)
                    if sc["aaum_cr"] is None:
                        m_aaum = re.search(r"AAUM as on\s+(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+\s*'?\s*\d{2,4})\s*[`₹]?\s*(\d[\d,]*\.\d{2})\s*Crore", src)
                        if m_aaum:
                            sc["aaum_date"] = re.sub(r"\s+", " ", m_aaum.group(1)).strip()
                            sc["aaum_cr"] = float(m_aaum.group(2).replace(",", ""))

                flat_txt = re.sub(r"\s+", " ", f"{raw_text} {pl_clean}")
                m_srisk = re.search(r"The risk of the Scheme\s+is\s+(Low to Moderate|Moderately High|Very High|Moderate|High|Low)", flat_txt, re.IGNORECASE)
                if m_srisk:
                    sc["scheme_riskometer"] = m_srisk.group(1).strip()

                m_brisk = re.search(r"The risk of the Benchmark\s*\(.+?\)\s*is\s+(Low to Moderate|Moderately High|Very High|Moderate|High|Low)", flat_txt, re.IGNORECASE)
                if m_brisk:
                    sc["benchmark_riskometer"] = m_brisk.group(1).strip()

                for fm_name, fm_exp, fm_since in re.findall(r"((?:Ms\.|Mr\.|Mrs\.|Dr\.)\s+[A-Za-z .()]+?)\nTotal Experience\s+([^\n]+)\nManaging Since\s+([^\n]+)", left_col_txt + "\n" + raw_text):
                    nm_clean = fm_name.strip()
                    if not any(x["name"] == nm_clean for x in sc["fund_managers"]):
                        sc["fund_managers"].append({"name": nm_clean, "experience": fm_exp.strip(), "managing_since": fm_since.strip()})

                m_fn = re.search(
                    r"The total number of schemes managed by\s+(.+?)(?=\.\s+Different|\.\s+Past|$)",
                    flat_txt,
                    re.IGNORECASE,
                )
                if m_fn:
                    for pair in re.findall(r"((?:Ms\.|Mr\.|Mrs\.|Dr\.)\s+[A-Za-z ]+?)\s+is\s+(\d+)", m_fn.group(1)):
                        sc["footnote_manager_counts"][pair[0].strip()] = int(pair[1])

                for src in (left_col_txt, raw_text):
                    if not sc["ter_regular_raw"]:
                        m_ter = re.search(r"Regular\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)", src)
                        if m_ter:
                            sc["ter_regular_raw"], sc["ter_direct_raw"] = m_ter.group(1).strip(), m_ter.group(2).strip()
                            sc["ter_regular"], sc["ter_direct"] = safe_float(sc["ter_regular_raw"]), safe_float(sc["ter_direct_raw"])

                min_src = raw_text + "\n" + pl_clean
                m_sip_min = re.search(r"SIP Amount\s*:\s*(Minimum[^\n]+(?:\n[^\n]*?thereafter\.?)?)", min_src, re.IGNORECASE)
                if m_sip_min:
                    sc["min_sip"] = re.sub(r"\s+", " ", m_sip_min.group(1)).strip()
                m_lump_min = re.search(r"Lumpsum Amount\s*:\s*(Minimum[^\n]+(?:\n[^\n]*?thereafter\.?)?)", min_src, re.IGNORECASE)
                if m_lump_min:
                    sc["min_lumpsum"] = re.sub(r"\s+", " ", m_lump_min.group(1)).strip()

                m_exit = re.search(r"Exit load\s*\n(.+?)(?=\nLoad Structure|\nRegular|\nTotal Expense)", left_col_txt + "\n" + raw_text, re.DOTALL)
