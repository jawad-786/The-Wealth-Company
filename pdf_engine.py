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

KNOWN_ASSET_CLASS_LEGEND_ORDER = [
    "Equity Shares",
    "Equity (Hedged)",
    "Non Convertible Debentures",
    "Govt Securities / SDL / Treasury Bills",
    "Certificate of Deposits",
    "Commercial Papers",
    "Gold",
    "Commodities Gold",
    "Silver",
    "Real Estate Investment Trusts",
    "Mutual Fund Units",
    "Alternative Investment Fund Units",
    "Cash & Cash Equivalent",
    "Treps/Reverse Repo/Net Current Assets/Cash/Cash Equivalent",
]


def clean_pdf_text(text: Any) -> str:
    if not text:
        return ""
    s = str(text)
    s = s.replace("/uniFB06", "st").replace("\uf097", "•")
    s = s.replace("‘", "'").replace("’", "'").replace("“", '"').replace("”", '"')
    s = s.replace("\u00ad", "")
    # Fix replacement character inside dates like "16-Oct\ufffd2026" -> "16-Oct-2026"
    s = re.sub(r"([A-Za-z]{3})\ufffd(\d{4})", r"\1-\2", s)
    # Remove mid-word replacement artifacts like "re\ufffddeemed" -> "redeemed"
    s = s.replace("\ufffd", "")
    return s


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
    if (
        any(k in canon_key for k in ["arbitrage", "multiasset", "balanced"])
        or "dynamic asset allocation" in t
        or "multi asset" in t
    ):
        return "Hybrid"
    return "Equity"


def parse_date_flexible(text: str) -> Optional[datetime]:
    if not text:
        return None
    s = clean_pdf_text(text).strip()
    s = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", s, flags=re.IGNORECASE)
    s = s.replace("'", " ").replace(",", " ")
    s = re.sub(r"\s+", " ", s).strip()
    for fmt in (
        "%d %B %Y",
        "%d %b %Y",
        "%d %b %y",
        "%B %d %Y",
        "%b %d %Y",
        "%B %Y",
        "%b %Y",
        "%b %y",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            if dt.year < 100:
                dt = dt.replace(year=2000 + dt.year)
            return dt
        except ValueError:
            continue
    return None


def compute_calendar_months(start_dt: datetime, end_dt: datetime) -> float:
    months = (end_dt.year - start_dt.year) * 12 + (end_dt.month - start_dt.month)
    day_frac = (end_dt.day - start_dt.day) / 30.4375
    return round(max(0.0, months + day_frac), 2)


def safe_float(val: Any) -> Optional[float]:
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    s = (
        str(val)
        .strip()
        .replace(",", "")
        .replace("%", "")
        .replace("₹", "")
        .replace("`", "")
        .strip()
    )
    if s in {"", "-", "--", "NA", "N.A", "N.A.", "N/A", "Nil", "NIL", "nan", "None"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def split_concatenated_decimals(token_str: str) -> List[float]:
    return [float(m) for m in re.findall(r"-?\d+\.\d{2}", str(token_str))]


def extract_raw_words(pl_page: Any) -> List[Dict[str, Any]]:
    page_h = float(pl_page.height)
    words = pl_page.extract_words(x_tolerance=2.0, y_tolerance=2.5, keep_blank_chars=False)
    out: List[Dict[str, Any]] = []
    for w in words or []:
        txt = clean_pdf_text(w["text"]).strip()
        if not txt:
            continue
        out.append(
            {
                "x": float(w["x0"]),
                "x1": float(w["x1"]),
                "y": page_h - float(w["bottom"]),
                "top": float(w["top"]),
                "text": txt,
            }
        )
    return sorted(out, key=lambda d: (round(d["top"], 1), d["x"]))


def extract_plumber_coords(pl_page: Any, raw_words: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    words_sorted = raw_words if raw_words is not None else extract_raw_words(pl_page)
    if not words_sorted:
        return []
    merged: List[Dict[str, Any]] = []
    for w in words_sorted:
        if (
            merged
            and abs(merged[-1]["top"] - w["top"]) <= 2.8
            and 0 <= (w["x"] - merged[-1]["x1"]) <= 10.0
        ):
            merged[-1]["text"] += " " + w["text"]
            merged[-1]["x1"] = w["x1"]
        else:
            merged.append(dict(w))
    return merged


def estimate_donut_center(
    pl_page: Any, x_min: float, y_low: float, y_high: float, fallback_cx: float, fallback_cy: float
) -> Tuple[float, float]:
    """Estimates exact donut ring center from PDF vector curves inside the chart box."""
    page_h = float(pl_page.height)
    xs: List[float] = []
    ys: List[float] = []
    for obj in getattr(pl_page, "curves", []) or []:
        x0 = float(obj.get("x0", 0.0))
        x1 = float(obj.get("x1", 0.0))
        y0 = page_h - float(obj.get("bottom", 0.0))
        y1 = page_h - float(obj.get("top", 0.0))
        w, h = x1 - x0, y1 - y0
        if x0 >= x_min and y0 >= y_low and y1 <= y_high and w >= 12.0 and h >= 12.0 and w <= 150.0 and h <= 150.0:
            xs.extend([x0, x1])
            ys.extend([y0, y1])
    if xs and ys:
        return (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    return fallback_cx, fallback_cy


def parse_sip_block(coords: List[Dict[str, Any]], pl_clean: str, raw_text: str) -> Dict[str, Any]:
    """Extracts the 4-column Page-2 SIP table (Since Inception, 5Y, 3Y, 1Y) + labels, dates & footnotes."""
    p2_src = pl_clean + "\n" + raw_text
    if "Additional Disclosure by AMC" not in p2_src and "Total Amount Invested" not in p2_src:
        return {}

    sip: Dict[str, Any] = {
        "present": True,
        "mv_label": "Market Value (₹)",
        "mv_date_str": "",
        "bm_label": "First Tier Benchmark (%)#",
        "add_bm_label": "Additional Benchmark (%)##",
        "inception_date": "",
        "bm_footnote": "",
        "add_bm_footnote": "",
        "data_as_on": "",
        "rows": {},
    }

    flat_p2 = re.sub(r"\s+", " ", p2_src)
    m_inc = re.search(
        r"Inception Date\s*:\s*([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}\s+[A-Za-z]+,?\s*\d{4})",
        flat_p2,
        re.IGNORECASE,
    )
    if m_inc:
        sip["inception_date"] = m_inc.group(1).strip()

    m_dao = re.search(
        r"Data as on\s+([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}\s+[A-Za-z]+,?\s*\d{4})",
        flat_p2,
        re.IGNORECASE,
    )
    if m_dao:
        sip["data_as_on"] = m_dao.group(1).strip()

    m_mv_dt = re.search(
        r"Market Value as on\s+([A-Za-z]+\s+\d{1,2},\s*\d{4}|\d{1,2}\s+[A-Za-z]+,?\s*\d{4})",
        flat_p2,
        re.IGNORECASE,
    )
    if m_mv_dt:
        sip["mv_date_str"] = m_mv_dt.group(1).strip()

    m_fn_bm = re.search(r"(?<!#)#\s*Benchmark\s*:\s*([^,#]+?)(?=,\s*##|\s+##|$)", flat_p2, re.IGNORECASE)
    if m_fn_bm:
        sip["bm_footnote"] = m_fn_bm.group(1).strip()
    m_fn_abm = re.search(
        r"##\s*Additional Benchmark\s*:\s*(.+?)(?=\s+The Fund offers|\s+Data as on|\.\s|$)",
        flat_p2,
        re.IGNORECASE,
    )
    if m_fn_abm:
        sip["add_bm_footnote"] = m_fn_abm.group(1).strip()

    # 1) Coordinate X-Column + Y-Row Extraction
    hdr_top = next(
        (
            it["top"]
            for it in coords
            if "Since Inception" in it["text"] or (it["text"].strip() == "Particulars" and it["top"] > 300)
        ),
        None,
    )
    if hdr_top is not None:
        stop_top = next(
            (
                it["top"]
                for it in coords
                if it["top"] > hdr_top + 30
                and (
                    "Past performance may" in it["text"]
                    or "The Fund offers" in it["text"]
                    or "Inception Date:" in it["text"]
                )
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
            it
            for it in coords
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
            m_st = re.search(
                r"(?:Additional Disclosure by AMC|Particulars\s+Since Inception|Total Amount Invested)",
                src,
                re.IGNORECASE,
            )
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


def parse_fy_chart(coords: List[Dict[str, Any]], raw_words: List[Dict[str, Any]], ckey: str) -> Dict[str, Dict[str, Optional[float]]]:
    """Dynamically parses Absolute Returns for each FY bar chart across any number of financial years."""
    fy_hdr = next((it for it in coords if "Absolute Returns for each F.Y" in it["text"]), None)
    if fy_hdr is None:
        return {}

    top_min = fy_hdr["top"] + 5.0
    port_hdr = next((it for it in coords if it["top"] > fy_hdr["top"] and "Portfolio Data" in it["text"]), None)
    top_max = (port_hdr["top"] - 4.0) if port_hdr else (fy_hdr["top"] + 150.0)

    zone_coords = [it for it in coords if 170.0 <= it["x"] <= 445.0 and top_min <= it["top"] <= top_max]
    zone_words = [w for w in raw_words if 170.0 <= w["x"] <= 445.0 and top_min <= w["top"] <= top_max]

    # Discover all FY labels dynamically (e.g. FY 25-26, FY 26-27, FY 27-28, ...)
    fy_labels: List[Tuple[float, str]] = []
    for it in zone_coords:
        for m in re.finditer(r"\bFY\s*\d{2}-\d{2}\b", it["text"]):
            cx = (it["x"] + it["x1"]) / 2.0
            fy_labels.append((cx, re.sub(r"\s+", " ", m.group(0)).strip()))
    # Deduplicate by FY key
    seen_fy: Dict[str, float] = {}
    for cx, fk in fy_labels:
        seen_fy.setdefault(fk, cx)
    fy_sorted = sorted(seen_fy.items(), key=lambda kv: kv[1])
    if not fy_sorted:
        return {}

    # Detect Y-axis X-cutoff from 0.00% tick label (always sits on the Y-axis)
    zero_ticks = [w for w in zone_words if w["text"].strip() in {"0.00%", "0.0%"}]
    if zero_ticks:
        y_axis_x1 = min(w["x1"] for w in zero_ticks) + 3.5
    else:
        y_axis_x1 = min(cx for _, cx in fy_sorted) - 42.0

    # Extract bar percentage tokens strictly to the right of Y-axis
    bar_tokens: List[Tuple[float, float]] = []
    for w in zone_words:
        if w["x"] <= y_axis_x1:
            continue
        matches = re.findall(r"-?\d+\.\d{2}%", w["text"])
        if not matches:
            continue
        step = (w["x1"] - w["x"]) / max(1, len(matches))
        for idx_m, tok in enumerate(matches):
            val_x = w["x"] + (idx_m + 0.5) * step
            bar_tokens.append((val_x, float(tok.replace("%", ""))))

    if not bar_tokens:
        return {}

    # Assign each bar token to nearest FY center X
    clusters: Dict[str, List[Tuple[float, float]]] = {fk: [] for fk, _ in fy_sorted}
    for bx, bv in bar_tokens:
        nearest_fk = min(fy_sorted, key=lambda kv: abs(bx - kv[1]))[0]
        clusters[nearest_fk].append((bx, bv))

    # Fallback: if uneven clustering occurred due to wide FY label placement, split evenly by sorted X
    expected_per_fy = 2 if ckey == "goldetf" else 3
    if len(bar_tokens) == len(fy_sorted) * expected_per_fy and any(
        len(v) != expected_per_fy for v in clusters.values()
    ):
        bar_tokens.sort(key=lambda pair: pair[0])
        clusters = {}
        for idx_f, (fk, _) in enumerate(fy_sorted):
            clusters[fk] = bar_tokens[idx_f * expected_per_fy : (idx_f + 1) * expected_per_fy]

    fy_chart: Dict[str, Dict[str, Optional[float]]] = {}
    for fk, _ in fy_sorted:
        pts = sorted(clusters.get(fk, []), key=lambda pair: pair[0])
        vals = [v for _, v in pts]
        if ckey == "goldetf" and len(vals) == 2:
            fy_chart[fk] = {"Regular": vals[0], "Direct": None, "Benchmark": vals[1]}
        elif len(vals) == 3:
            fy_chart[fk] = {"Regular": vals[0], "Direct": vals[1], "Benchmark": vals[2]}
        elif len(vals) == 2:
            fy_chart[fk] = {"Regular": vals[0], "Direct": None, "Benchmark": vals[1]}
    return fy_chart


def parse_horizontal_bar_chart(
    coords: List[Dict[str, Any]],
    raw_words: List[Dict[str, Any]],
    hdr_keyword: str,
    x_min: float = 165.0,
    x_max: float = 440.0,
) -> List[Tuple[str, float]]:
    """Coordinate-based parser for horizontal bar charts (Sector Allocation & Liquid Asset Class)."""
    hdr = next((it for it in coords if hdr_keyword.lower() in it["text"].lower() and x_min <= it["x"] <= x_max), None)
    if hdr is None:
        return []

    stop_top = next(
        (
            it["top"]
            for it in coords
            if it["top"] > hdr["top"] + 15.0
            and any(k in it["text"] for k in ["Additional Information", "Past Performance is not", "Detailed Investment"])
        ),
        hdr["top"] + 210.0,
    )

    zone = [w for w in raw_words if x_min <= w["x"] <= x_max and (hdr["top"] + 4.0) < w["top"] < (stop_top - 4.0)]
    if not zone:
        return []

    rows: List[List[Dict[str, Any]]] = []
    for w in sorted(zone, key=lambda d: (d["top"], d["x"])):
        if rows and abs(rows[-1][0]["top"] - w["top"]) <= 4.8:
            rows[-1].append(w)
        else:
            rows.append([w])

    parsed: List[Tuple[str, float]] = []
    pending_lbl: List[str] = []
    for r_ws in rows:
        r_ws = sorted(r_ws, key=lambda d: d["x"])
        num_tokens = [w for w in r_ws if re.fullmatch(r"\d+\.\d{2}%?", w["text"])]
        lbl_tokens = [w for w in r_ws if not re.fullmatch(r"\d+\.\d{2}%?", w["text"])]
        lbl_str = re.sub(r"\s+", " ", " ".join(w["text"] for w in lbl_tokens)).strip()
        if num_tokens:
            val = float(num_tokens[-1]["text"].replace("%", ""))
            full_lbl = re.sub(r"\s+", " ", " ".join(pending_lbl + ([lbl_str] if lbl_str else []))).strip()
            pending_lbl = []
            if full_lbl:
                parsed.append((full_lbl, val))
        elif lbl_str:
            # Handle 2-line wrapped Y-axis labels (e.g. Liquid's Treps/Reverse Repo/Net Current\nAssets/Cash/Cash Equivalent)
            if parsed and lbl_str.startswith("Assets/"):
                prev_l, prev_v = parsed[-1]
                parsed[-1] = (f"{prev_l} {lbl_str}", prev_v)
            else:
                pending_lbl.append(lbl_str)
    return parsed


def parse_sectors_fallback(raw_text: str, pl_clean: str) -> List[Dict[str, Any]]:
    """Resilient regex fallback handling both 'Other Sectors 34.20' and '34.20 Other Sectors' + inline 'Banks 26.56'."""
    for src in (raw_text, pl_clean):
        if "Allocation of Net Asset by Sectors" not in src:
            continue
        m_sec = re.search(
            r"(?:(?P<o1>\d+\.\d{2})\s*Other Sectors|Other Sectors\s*(?P<o2>\d+\.\d{2}))\s*\n((?:\d+\.\d{2}\s*\n)+)(.+?)\nAllocation of Net Asset by Sectors",
            src,
            re.DOTALL,
        )
        if not m_sec:
            continue
        other_val = float(m_sec.group("o1") or m_sec.group("o2"))
        sec_vals = [float(v) for v in re.findall(r"\d+\.\d{2}", m_sec.group(3))]
        raw_names = [x.strip() for x in m_sec.group(4).split("\n") if x.strip()]
        inline_pairs: List[Tuple[str, float]] = []
        clean_names: List[str] = []
        for rn in raw_names:
            mi = re.match(r"^(.+?)\s+(\d+\.\d{2})$", rn)
            if mi:
                inline_pairs.append((mi.group(1).strip(), float(mi.group(2))))
            else:
                clean_names.append(rn)
        out: List[Dict[str, Any]] = []
        if len(sec_vals) == len(clean_names):
            for nm, vl in inline_pairs:
                out.append({"sector": nm, "pct": vl})
            for nm, vl in zip(reversed(clean_names), reversed(sec_vals)):
                out.append({"sector": nm, "pct": vl})
            out.append({"sector": "Other Sectors", "pct": other_val})
            return out
    return []


def parse_major_changes_block(pl_page: Any, coords: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Table-first Page-2 Major Changes extractor (handles wrapped 2-line names & centered % cleanly)."""
    changes: List[Dict[str, Any]] = []
    try:
        tables = pl_page.extract_tables() or []
    except Exception:
        tables = []

    for tbl in tables:
        if not tbl or len(tbl) < 2:
            continue
        hdr_row = " ".join(clean_pdf_text(c or "") for c in tbl[0]).lower()
        if "securities added" in hdr_row and ("deleted" in hdr_row or "reduced" in hdr_row):
            for row in tbl[1:]:
                if not row or len(row) < 3:
                    continue
                c_add = re.sub(r"\s+", " ", clean_pdf_text(row[0] or "")).strip()
                c_del = re.sub(r"\s+", " ", clean_pdf_text(row[1] or "")).strip()
                c_pct = safe_float(clean_pdf_text(row[2] or ""))
                if c_pct is None:
                    continue
                if c_add and c_add != "-":
                    changes.append({"type": "Added", "security": c_add, "pct": c_pct})
                if c_del and c_del != "-":
                    changes.append({"type": "Deleted / Reduced", "security": c_del, "pct": c_pct})
            if changes:
                return changes

    # Coordinate fallback with tolerant vertical matching for centered % cells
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
                for s in [
                    "Description/Inference",
                    "Additional Disclosure",
                    "PRC Matrix",
                    "Listing approval",
                    "Past Performance is not",
                ]
            )
            and it["y"] < y_hdr_chg - 20
        ),
        450.0,
    )
    left_items = sorted(
        [it for it in coords if it["x"] < 295 and (y_stop_chg + 8) < it["y"] < (y_hdr_chg - 4)],
        key=lambda d: (-d["y"], d["x"]),
    )
    pct_items = [it for it in left_items if it["x"] >= 235 and re.fullmatch(r"\d+\.\d{2}", it["text"].strip())]
    name_items = [it for it in left_items if it["x"] < 235 and not re.fullmatch(r"[-\s]+", it["text"].strip())]

    if pct_items and name_items:
        # Pair each name line with its nearest pct_item by vertical distance
        buckets: Dict[int, List[Dict[str, Any]]] = {i: [] for i in range(len(pct_items))}
        for ni in name_items:
            best_i = min(range(len(pct_items)), key=lambda idx: abs(pct_items[idx]["y"] - ni["y"]))
            if abs(pct_items[best_i]["y"] - ni["y"]) <= 14.0:
                buckets[best_i].append(ni)
        for idx, pi in enumerate(pct_items):
            parts = sorted(buckets[idx], key=lambda d: (-d["y"], d["x"]))
            if not parts:
                continue
            side = "Added" if min(p["x"] for p in parts) < 140.0 else "Deleted / Reduced"
            nm = re.sub(r"\s+", " ", " ".join(p["text"] for p in parts)).strip()
            if nm and nm != "-":
                changes.append({"type": side, "security": nm, "pct": float(pi["text"].strip())})
    return changes


def parse_page2_quant_descriptions(pl_page: Any, raw_text: str) -> List[str]:
    """Extracts the list of quantitative/risk measure titles described on Page 2."""
    found: List[str] = []
    try:
        for tbl in pl_page.extract_tables() or []:
            if not tbl or len(tbl) < 2:
                continue
            hdr = " ".join(clean_pdf_text(c or "") for c in tbl[0]).lower()
            if "quantitative measures" in hdr or "risk measures" in hdr:
                for row in tbl[1:]:
                    if len(row) >= 2 and row[1]:
                        nm = re.sub(r"\s+", " ", clean_pdf_text(row[1])).strip()
                        if nm:
                            found.append(nm)
                if found:
                    return found
    except Exception:
        pass

    for m in re.finditer(
        r"^\d+\.\s+(Modified Duration|Macaulay Duration|Average Maturity|Yield to Maturity[^\n]*|Portfolio Turnover Ratio|Information Ratio|Tracking Error|Tracking Difference)",
        raw_text,
        re.MULTILINE | re.IGNORECASE,
    ):
        found.append(m.group(1).strip())
    return found


def parse_asset_class_donut(
    pl_page: Any,
    raw_words: List[Dict[str, Any]],
    coords: List[Dict[str, Any]],
    ckey: str,
    y_acls: float,
) -> Dict[str, float]:
    """Parses right-column Asset Class donut chart with exact centroid & 12-o'clock wrap protection."""
    y_low = max(40.0, y_acls - 155.0)
    ac_words = [w for w in raw_words if w["x"] > 430.0 and y_low <= w["y"] < y_acls]
    ac_nums: List[Dict[str, Any]] = []
    for w in ac_words:
        vals = split_concatenated_decimals(w["text"])
        if not vals:
            continue
        step = (w["x1"] - w["x"]) / max(1, len(vals))
        for idx_n, nv in enumerate(vals):
            ac_nums.append({"x": w["x"] + (idx_n + 0.5) * step, "y": w["y"], "val": nv})

    if not ac_nums:
        return {}

    # 2-slice donuts (Equity/Gold + Cash): immune to 12 o'clock angle jitter
    if len(ac_nums) == 2:
        vals_sorted = sorted([d["val"] for d in ac_nums], reverse=True)
        k0 = "Gold" if ckey == "goldetf" else ("Commodities Gold" if ckey == "goldetffof" else "Equity Shares")
        return {k0: vals_sorted[0], "Cash & Cash Equivalent": vals_sorted[1]}

    cx, cy = estimate_donut_center(pl_page, 430.0, y_low, y_acls, 508.0, (y_low + y_acls) / 2.0)
    for item in ac_nums:
        raw_ang = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
        # Shift wrap boundary by 4 deg so tiny slices sitting directly at 12:00 stay last
        item["angle"] = (raw_ang - 4.0) % 360.0
    asort = sorted(ac_nums, key=lambda d: d["angle"])
    vd = [d["val"] for d in asort]

    if len(vd) == 3:
        if ckey == "arbitrage":
            return {
                "Equity (Hedged)": vd[0],
                "Mutual Fund Units": vd[1],
                "Cash & Cash Equivalent": vd[2],
            }
        return {
            "Equity Shares": vd[0],
            "Non Convertible Debentures": vd[1],
            "Cash & Cash Equivalent": vd[2],
        }

    # Dynamic legend extraction for multi-slice donuts (e.g. Multi Asset 6..10 slices)
    legend_text = " ".join(
        it["text"]
        for it in sorted(
            [c for c in coords if c["x"] > 430.0 and (y_low - 35.0) <= c["y"] < y_acls],
            key=lambda d: (-d["y"], d["x"]),
        )
    )
    detected_labels: List[Tuple[int, str]] = []
    # Check legend mentions in exact visual order
    for lbl in KNOWN_ASSET_CLASS_LEGEND_ORDER:
        pos = legend_text.lower().find(lbl.lower())
        if pos != -1:
            detected_labels.append((pos, lbl))
    # Preserve order of appearance in legend; if exact match count == len(vd), pair clockwise
    ordered_lbls = [lbl for _, lbl in sorted(detected_labels, key=lambda t: t[0])]

    if ckey == "multiasset" and len(vd) == 8:
        return {
            "Equity Shares": vd[0],
            "Non Convertible Debentures": vd[1],
            "Gold": vd[2],
            "Cash & Cash Equivalent": vd[3],
            "Silver": vd[4],
            "Real Estate Investment Trusts": vd[5],
            "Mutual Fund Units": vd[6],
            "Commercial Papers": vd[7],
        }
    if len(ordered_lbls) == len(vd):
        return dict(zip(ordered_lbls, vd))
    # Fallback: pair clockwise values with detected labels or generic keys
    return {
        (ordered_lbls[i] if i < len(ordered_lbls) else f"Asset Class {i + 1}"): v
        for i, v in enumerate(vd)
    }


@st.cache_data(show_spinner=False)
def parse_factsheet_pdf(pdf_bytes: bytes) -> Dict[str, Any]:
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    pl_pdf = pdfplumber.open(io.BytesIO(pdf_bytes))

    schemes: Dict[str, Dict[str, Any]] = {}
    scheme_order: List[str] = []
    report_dates_found: List[datetime] = []

    try:
        for p_idx, pl_page in enumerate(pl_pdf.pages):
            py_text_raw = reader.pages[p_idx].extract_text() or ""
            pl_text_raw = pl_page.extract_text(x_tolerance=2, y_tolerance=3) or ""
            has_corrupt_char = ("\ufffd" in py_text_raw) or ("\ufffd" in pl_text_raw)

            py_text = clean_pdf_text(py_text_raw)
            pl_clean = clean_pdf_text(pl_text_raw)
            raw_text = py_text if len(py_text) > 200 else pl_clean

            raw_words = extract_raw_words(pl_page)
            coords = extract_plumber_coords(pl_page, raw_words)
            if not coords and len(raw_text) < 40:
                continue

            # 1) Detect Scheme Title in Top Banner
            title_line = ""
            top_phrases = sorted(
                [it for it in coords if it["top"] < 110 and it["x"] < 430],
                key=lambda d: (d["top"], d["x"]),
            )
            for it in top_phrases:
                tc = it["text"].strip()
                m_t = re.search(
                    r"(The\s+Wealth\s+Company\s+[A-Za-z0-9 &\-]+?(?:ETF\s+FOF|Gold\s+ETF|Fund|ETF|FOF|Scheme|Plan))",
                    tc,
                    re.IGNORECASE,
                )
                if m_t:
                    cand = re.sub(r"\s*MUTUAL\s+FUND\s*$", "", m_t.group(1), flags=re.IGNORECASE).strip()
                    if " - " not in cand and "Growth" not in cand and "IDCW" not in cand:
                        title_line = cand
                        break

            if not title_line:
                for src_txt in (pl_clean, raw_text):
                    for ln in [x.strip() for x in src_txt.split("\n") if x.strip()][:15]:
                        m_t2 = re.match(
                            r"^(The\s+Wealth\s+Company\s+[A-Za-z0-9 &\-]+?(?:ETF\s+FOF|Gold\s+ETF|Fund|ETF|FOF|Scheme|Plan))(?:\s+MUTUAL\s+FUND)?$",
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

            # Printed page badge sits in bottom-right footer (y < 45, x > 500)
            printed_page = next(
                (
                    it["text"]
                    for it in coords
                    if it["y"] < 45 and it["x"] > 500 and re.fullmatch(r"\d{1,3}", it["text"])
                ),
                "",
            )
            if not printed_page:
                printed_page = next(
                    (it["text"] for it in coords if it["y"] < 45 and re.fullmatch(r"\d{2,3}", it["text"])),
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
                    "age_days": None,
                    "benchmark": "",
                    "navs": {},
                    "nav_decimals": {},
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
                    "returns_footnote": "",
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
                    "page2_quant_descriptions": [],
                    "hygiene_flags": [],
                }
                scheme_order.append(ckey)

            sc = schemes[ckey]
            sc["pdf_pages"].append(p_idx + 1)
            if printed_page and printed_page not in sc["printed_pages"]:
                sc["printed_pages"].append(printed_page)

            # PDF text hygiene / spelling checks
            if has_corrupt_char:
                sc["hygiene_flags"].append(f"Corrupted character (\\ufffd) on PDF p.{p_idx + 1}")
            if "finnese" in combined_check.lower():
                sc["hygiene_flags"].append(f"Typo 'Finnese' (should be 'Fineness') on PDF p.{p_idx + 1}")
            if "bse script code" in combined_check.lower():
                sc["hygiene_flags"].append(f"Typo 'BSE script code' (should be 'scrip') on PDF p.{p_idx + 1}")

            if is_page1:
                left_col_lines = [
                    it["text"]
                    for it in sorted(
                        [c for c in coords if c["x"] < 178],
                        key=lambda d: (round(d["top"], 1), d["x"]),
                    )
                ]
                left_col_txt = "\n".join(left_col_lines)

                # Type of Scheme (safe boundary — no bare 0\d that truncates "500"/"100")
                for src in (pl_clean, raw_text):
                    m_type = re.search(
                        r"Type of Scheme:\s*(.+?)(?=Product labeling:|\n\d{2}\s*\n|MUTUAL FUND)",
                        src,
                        re.DOTALL,
                    )
                    if m_type:
                        sc["type_of_scheme"] = re.sub(r"\s+", " ", m_type.group(1)).strip()
                        break
                sc["category"] = infer_scheme_category(ckey, sc["type_of_scheme"], sc["fund_name"])

                # Date of Allotment
                for src in (left_col_txt, pl_clean, raw_text):
                    m_allot = re.search(
                        r"Date of Allotment\s*:\s*(\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]+[\s,]+\d{4})",
                        src,
                        re.IGNORECASE,
                    )
                    if m_allot:
                        sc["allotment_date"] = re.sub(r"\s+", " ", m_allot.group(1)).strip()
                        sc["allotment_dt"] = parse_date_flexible(sc["allotment_date"])
                        break

                # Benchmark Index
                for src in (left_col_txt, raw_text, pl_clean):
                    m_bm = re.search(r"Benchmark\s*Index\s*:\s*(.+?)(?=\nNAV\b)", src, re.DOTALL)
                    if m_bm:
                        sc["benchmark"] = re.sub(r"\s+", " ", m_bm.group(1)).strip()
                        break

                # NAV (coordinate-first inside left column)
                nav_y_hdr = next((c["top"] for c in coords if c["x"] < 178 and c["text"].strip() == "NAV"), None)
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
                        m_nv = re.match(r"^(.+?)\s+(\d+\.\d{2,4})$", r_str)
                        if m_nv:
                            lbl_n, raw_n = m_nv.group(1).strip(), m_nv.group(2)
                            sc["navs"][lbl_n] = float(raw_n)
                            sc["nav_decimals"][lbl_n] = len(raw_n.split(".")[1])

                if not sc["navs"]:
                    m_nav_blk = re.search(r"\bNAV\b\s*(.+?)(?=AUM as on)", raw_text, re.DOTALL)
                    if m_nav_blk:
                        pending_val: Optional[Tuple[float, int]] = None
                        for nln in [x.strip() for x in m_nav_blk.group(1).split("\n") if x.strip()]:
                            m_in = re.match(r"^(.+?)\s+(\d+\.\d{2,4})$", nln)
                            if m_in:
                                lbl_n, raw_n = m_in.group(1).strip(), m_in.group(2)
                                sc["navs"][lbl_n] = float(raw_n)
                                sc["nav_decimals"][lbl_n] = len(raw_n.split(".")[1])
                                pending_val = None
                            elif re.fullmatch(r"\d+\.\d{2,4}", nln):
                                pending_val = (float(nln), len(nln.split(".")[1]))
                            elif pending_val is not None:
                                sc["navs"][nln] = pending_val[0]
                                sc["nav_decimals"][nln] = pending_val[1]
                                pending_val = None

                # AUM & AAUM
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

                # Riskometers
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

                # Fund Managers
                for fm_name, fm_exp, fm_since in re.findall(
                    r"((?:Ms\.|Mr\.|Mrs\.|Dr\.)\s+[A-Za-z .()]+?)\nTotal Experience\s+([^\n]+)\nManaging Since\s+([^\n]+)",
                    left_col_txt + "\n" + raw_text,
                ):
                    nm_clean = fm_name.strip()
                    if not any(x["name"] == nm_clean for x in sc["fund_managers"]):
                        sc["fund_managers"].append(
                            {"name": nm_clean, "experience": fm_exp.strip(), "managing_since": fm_since.strip()}
                        )

                # Footnote scheme counts & returns footnote text
                m_fn_full = re.search(
                    r"(\*(?:Compound|Simple) annualized returns.+?page no\. 28 to 30\)\.)",
                    flat_txt,
                    re.IGNORECASE,
                )
                if m_fn_full:
                    sc["returns_footnote"] = m_fn_full.group(1).strip()

                m_fn = re.search(
                    r"The total number of schemes managed by\s+(.+?)(?=\.\s+Different|\.\s+Past|$)",
                    flat_txt,
                    re.IGNORECASE,
                )
                if m_fn:
                    for pair in re.findall(r"((?:Ms\.|Mr\.|Mrs\.|Dr\.)\s+[A-Za-z ]+?)\s+is\s+(\d+)", m_fn.group(1)):
                        sc["footnote_manager_counts"][pair[0].strip()] = int(pair[1])

                # TER — strictly anchored to Total Expense Ratio / % sign so positive Info Ratio can NEVER collide
                for src in (left_col_txt, raw_text, pl_clean):
                    if not sc["ter_regular_raw"]:
                        m_ter = re.search(
                            r"(?:Total Expense Ratio\*?\s*\n)?Regular\s+(-|\d+\.\d{2}%)\s*\nDirect\s+(-|\d+\.\d{2}%)(?=\s*\n\*?Total Expense Ratio|\s*$|\s*\n)",
                            src,
                        )
                        if not m_ter:
                            m_ter = re.search(
                                r"Regular\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)\s*\n\*Total Expense Ratio",
                                src,
                            )
                        if m_ter:
                            sc["ter_regular_raw"] = m_ter.group(1).strip()
                            sc["ter_direct_raw"] = m_ter.group(2).strip()
                            sc["ter_regular"] = safe_float(sc["ter_regular_raw"])
                            sc["ter_direct"] = safe_float(sc["ter_direct_raw"])

                # Minimum Investment & Exit Load
                min_src = left_col_txt + "\n" + raw_text + "\n" + pl_clean
                m_sip_min = re.search(
                    r"SIP Amount\s*:\s*(Not Applicable\.?|Minimum[^\n]+(?:\n[^\n]*?thereafter\.?)?)",
                    min_src,
                    re.IGNORECASE,
                )
                if m_sip_min:
                    sc["min_sip"] = re.sub(r"\s+", " ", m_sip_min.group(1)).strip()
                m_lump_min = re.search(
                    r"Lumpsum Amount\s*:\s*(Minimum[^\n]+(?:\n[^\n]*?thereafter\.?)?|On the Stock Exchange[^\n]+)",
                    min_src,
                    re.IGNORECASE,
                )
                if m_lump_min:
                    sc["min_lumpsum"] = re.sub(r"\s+", " ", m_lump_min.group(1)).strip()

                m_exit = re.search(
                    r"Exit load\s*\n(.+?)(?=\nLoad Structure|\nTotal Expense|\nRegular\s+(?:-|\d+\.\d{2}%))",
                    left_col_txt + "\n" + raw_text,
                    re.DOTALL,
                )
                if m_exit:
                    sc["exit_load"] = re.sub(r"\s+", " ", m_exit.group(1)).strip()

                # Fund Performance Table (scoped strictly to the Fund Performance block)
                m_perf_blk = re.search(
                    r"((?:Compounded|Simple)\s+Annualised Returns\*.+?)(?=Absolute Returns for each F\.Y|Portfolio Data|$)",
                    raw_text + "\n" + pl_clean,
                    re.DOTALL,
                )
                perf_src = m_perf_blk.group(1) if m_perf_blk else raw_text
                m_perf_hdr = re.search(r"(Compounded|Simple)\s+Annualised Returns\*", perf_src)
                if m_perf_hdr:
                    sc["returns_heading"] = f"{m_perf_hdr.group(1)} Annualised Returns"
                    for period_lbl in ["1 Year", "3 Year", "5 Year", "Since Inception"]:
                        m_pr = re.search(
                            rf"\b{period_lbl}\s+(-?\d+\.\d{{2}}|NA|-)\s+(-?\d+\.\d{{2}}|NA|-)?\s*(-?\d+\.\d{{2}}|NA|-)",
                            perf_src,
                        )
                        if m_pr:
                            g1, g2, g3 = m_pr.group(1), m_pr.group(2), m_pr.group(3)
                            sc["returns_table"][period_lbl] = {
                                "Regular": g1,
                                "Direct": "-" if not g2 else g2,
                                "Benchmark": g3,
                            }

                # Dynamic FY Bar Chart
                sc["fy_chart"] = parse_fy_chart(coords, raw_words, ckey)

                # Top 10 Holdings (table-first or regex)
                m_t10 = re.search(
                    r"Top 10 Holdings\s+% to NAV\s*\n(.+?)(?=\nAbsolute Returns|\nPortfolio Data|\nOther Sectors|\n\d+\.\d{2}\s*Other Sectors|\n0\.37|\nAllocation of Net Asset|\nDetailed Investment)",
                    raw_text,
                    re.DOTALL,
                )
                if m_t10:
                    for hln in [x.strip() for x in m_t10.group(1).split("\n") if x.strip()]:
                        if hln in {"- -", "-"} or hln.startswith("Past Performance"):
                            continue
                        mh = re.match(r"^(.+?)\s+(-?\d+\.\d{2})$", hln)
                        if mh and mh.group(1).strip() != "-":
                            sc["top_10_holdings"].append(
                                {"security": mh.group(1).strip(), "pct": float(mh.group(2))}
                            )

                # Sector Allocation (coordinate-first, resilient regex fallback)
                if "Allocation of Net Asset by Sectors" in combined_check:
                    sec_pairs = parse_horizontal_bar_chart(coords, raw_words, "Allocation of Net Asset by Sectors")
                    if len(sec_pairs) >= 2:
                        sc["sectors"] = [{"sector": nm, "pct": vl} for nm, vl in sec_pairs]
                    else:
                        sc["sectors"] = parse_sectors_fallback(raw_text, pl_clean)

                # Liquid Fund Horizontal Asset Class Bar Chart
                if "Allocation of Net Asset Class" in combined_check:
                    ac_pairs = parse_horizontal_bar_chart(coords, raw_words, "Allocation of Net Asset Class")
                    if len(ac_pairs) >= 2:
                        for nm, vl in ac_pairs:
                            sc["asset_class"][nm] = vl
                    else:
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

                # Right-Column Donut Charts (Market Cap, Credit Rating, Asset Class)
                right_items = [it for it in coords if it["x"] > 430.0 and 120.0 <= it["y"] <= 560.0]
                y_mcap = next((it["y"] for it in right_items if "Market Capitalization" in it["text"]), None)
                y_cred = next((it["y"] for it in right_items if "Credit Rating" in it["text"]), None)
                y_acls = next((it["y"] for it in right_items if it["text"].strip() == "Asset Class"), None)
                if y_acls is None:
                    y_acls = next((it["y"] for it in coords if it["x"] > 430.0 and it["text"].strip() == "Asset Class"), None)

                if y_mcap is not None:
                    y_low_bound = (y_acls + 5.0) if (y_acls is not None and y_acls < y_mcap) else max(180.0, y_mcap - 150.0)
                    mcap_nums: List[Dict[str, Any]] = []
                    for w in raw_words:
                        if w["x"] > 430.0 and y_low_bound < w["y"] < y_mcap:
                            vals = split_concatenated_decimals(w["text"])
                            if not vals:
                                continue
                            step = (w["x1"] - w["x"]) / max(1, len(vals))
                            for idx_n, nv in enumerate(vals):
                                mcap_nums.append({"x": w["x"] + (idx_n + 0.5) * step, "y": w["y"], "val": nv})
                    if len(mcap_nums) == 4:
                        cx, cy = estimate_donut_center(
                            pl_page, 430.0, y_low_bound, y_mcap, 508.0, (y_low_bound + y_mcap) / 2.0
                        )
                        for item in mcap_nums:
                            raw_ang = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
                            item["angle"] = (raw_ang - 4.0) % 360.0
                        ms = sorted(mcap_nums, key=lambda d: d["angle"])
                        sc["market_cap"] = {
                            "Large Cap": ms[0]["val"],
                            "Mid Cap": ms[1]["val"],
                            "Small Cap": ms[2]["val"],
                            "Cash, Cash Equivalents And Others": ms[3]["val"],
                        }

                if y_cred is not None:
                    y_cred_low = max(250.0, y_cred - 150.0)
                    cred_nums: List[Dict[str, Any]] = []
                    for w in raw_words:
                        if w["x"] > 430.0 and y_cred_low < w["y"] < y_cred:
                            vals = split_concatenated_decimals(w["text"])
                            if not vals:
                                continue
                            step = (w["x1"] - w["x"]) / max(1, len(vals))
                            for idx_n, nv in enumerate(vals):
                                cred_nums.append({"x": w["x"] + (idx_n + 0.5) * step, "y": w["y"], "val": nv})
                    if len(cred_nums) == 5:
                        cx, cy = estimate_donut_center(
                            pl_page, 430.0, y_cred_low, y_cred, 508.0, (y_cred_low + y_cred) / 2.0
                        )
                        for item in cred_nums:
                            raw_ang = (np.degrees(np.arctan2(item["x"] - cx, item["y"] - cy)) + 360.0) % 360.0
                            item["angle"] = (raw_ang - 4.0) % 360.0
                        cs = sorted(cred_nums, key=lambda d: d["angle"])
                        sc["credit_rating"] = {
                            "A1+": cs[0]["val"],
                            "SOVEREIGN": cs[1]["val"],
                            "AAA & Equivalent": cs[2]["val"],
                            "Alternative Investment Fund Units": cs[3]["val"],
                            "Cash & Cash Equivalent": cs[4]["val"],
                        }

                if y_acls is not None and not sc["asset_class"]:
                    sc["asset_class"] = parse_asset_class_donut(pl_page, raw_words, coords, ckey, y_acls)

                # Quantitative Measures
                quant_src = left_col_txt + "\n" + raw_text
                for q_lbl, q_pat in [
                    ("Modified Duration (Years)", r"Modified Duration \(Years\)\s+(-?\d+\.\d+)"),
                    ("Macaulay Duration (Years)", r"Macaulay Duration \(Years\)\s+(-?\d+\.\d+)"),
                    ("Average Maturity (Years)", r"Average Maturity \(Years\)\s+(-?\d+\.\d+)"),
                    (
                        "Yield to Maturity (%)",
                        r"Yield to Maturity \(%\)\s*/\s*Annualised\s*Portfolio Yield \(%\)\s+(-?\d+\.\d+)%?",
                    ),
                    ("Equity Turnover", r"Equity Turnover\s+(-|\d+\.\d+)"),
                    ("Gross Exposure Turnover", r"Gross Exposure Turnover\s+(-|\d+\.\d+)"),
                    ("Tracking Error (%)", r"Tracking Error \(%\)\s+(-?\d+\.\d+)"),
                    ("Tracking Difference (%)", r"Tracking Difference \(%\)\s+(-?\d+\.\d+)"),
                ]:
                    mq = re.search(q_pat, quant_src, re.DOTALL)
                    if mq:
                        sc["quants"][q_lbl] = mq.group(1).strip()

                m_ir = re.search(
                    r"Information Ratio \(1 Year\)\s*\nRegular\s+(-?\d+\.\d+|-)\s*\nDirect\s+(-?\d+\.\d+|-)",
                    quant_src,
                )
                if m_ir:
                    sc["quants"]["Information Ratio - Regular"] = m_ir.group(1).strip()
                    sc["quants"]["Information Ratio - Direct"] = m_ir.group(2).strip()

                m_bse = re.search(r"BSE scrip[t]?\s+code\s+(\S+)", quant_src, re.IGNORECASE)
                if m_bse:
                    sc["bse_code"] = m_bse.group(1).strip()
                m_nse = re.search(r"NSE Symbol\s+(\S+)", quant_src, re.IGNORECASE)
                if m_nse:
                    sc["nse_symbol"] = m_nse.group(1).strip()

            if is_page2:
                # 1) Top 10 Major Changes
                sc["major_changes"] = parse_major_changes_block(pl_page, coords)

                # 2) Changes in TER
                m_tc = re.search(
                    r"Change in\s+Previous Month\s+Current Month\s*\nRegular\s+(-|\d+\.\d{2}%?)\s+(-|\d+\.\d{2}%?)\s*\nDirect\s+(-|\d+\.\d{2}%?)\s+(-|\d+\.\d{2}%?)",
                    raw_text + "\n" + pl_clean,
                )
                if m_tc:
                    sc["ter_change"] = {
                        "Regular_Prev": m_tc.group(1),
                        "Regular_Curr": m_tc.group(2),
                        "Direct_Prev": m_tc.group(3),
                        "Direct_Curr": m_tc.group(4),
                    }

                # 3) Changes in Risk-o-Meter
                risk_pat = r"(Low to Moderate|Moderately High|Very High|Moderate|High|Low)"
                m_rc = re.search(
                    rf"Changes in Risk-o-Meter of scheme.*?\nScheme\s+{risk_pat}\s+{risk_pat}\s*\nBenchmark\s+{risk_pat}\s+{risk_pat}",
                    raw_text + "\n" + pl_clean,
                    re.DOTALL | re.IGNORECASE,
                )
                if m_rc:
                    sc["riskometer_change"] = {
                        "Scheme_Prev": m_rc.group(1),
                        "Scheme_Curr": m_rc.group(2),
                        "Benchmark_Prev": m_rc.group(3),
                        "Benchmark_Curr": m_rc.group(4),
                    }

                # 4) Changes in Credit Quality
                if "Changes in Credit Quality" in combined_check:
                    m_cq = re.search(
                        r"Changes in Credit Quality\s*\nName\s+of\s+security\s+Rating Previous\s+Month\s+Rating Current\s+Month\s*\n([^\n]+)",
                        raw_text + "\n" + pl_clean,
                        re.DOTALL,
                    )
                    if m_cq:
                        sc["credit_quality_change"].append(m_cq.group(1).strip())

                # 5) PRC Matrix (Debt schemes)
                if "PRC Matrix" in combined_check:
                    m_prc = re.search(r"\b([ABC]-(?:III|II|I))\b", raw_text + "\n" + pl_clean)
                    if m_prc:
                        sc["prc_matrix"] = m_prc.group(1)

                # 6) Description/Inference of Quantitative Measures
                sc["page2_quant_descriptions"] = parse_page2_quant_descriptions(pl_page, raw_text)

                # 7) SIP Performance Table (using full coordinate + fallback parser)
                sip_parsed = parse_sip_block(coords, pl_clean, raw_text)
                if sip_parsed:
                    sc["sip_table"] = sip_parsed
    finally:
        pl_pdf.close()

    report_dt = max(report_dates_found) if report_dates_found else None
    for sc in schemes.values():
        if report_dt and sc["allotment_dt"]:
            days = (report_dt - sc["allotment_dt"]).days
            sc["age_days"] = days
            sc["age_months"] = compute_calendar_months(sc["allotment_dt"], report_dt)

    return {
        "report_dt": report_dt,
        "report_month_str": report_dt.strftime("%B %Y") if report_dt else "Detected Month",
        "schemes": schemes,
        "scheme_order": scheme_order,
        "total_pages": len(reader.pages),
    }
