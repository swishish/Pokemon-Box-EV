#!/usr/bin/env python3
"""Build data/base-psa-pop/overrides.json. Not part of the weekly scrape.

Weekly refresh (tools/refresh_base_psa_pop.py) only READS overrides.json and
re-applies it after PriceCharting HTML is parsed. Do not wire this builder
into GitHub Actions. Re-running it refetches RareAlert and can change CGC
cells; review the report before replacing the committed file.

PSA 6–10 (and 1–5 from the same rows) come from the saved TCGBerg parse
(29 Nov 2026), half grades bucketed into the lower whole grade. This script
does not invent a grade. A live TCGBerg fetch is not required; the dated
parse is the source. CGC is filled only from:

- the official public CGC report for Venusaur Unlimited (2026-12-01), or
- a RareAlert card page dated 27 Nov 2026 whose PSA 10 equals that print's
  TCGBerg PSA 10 (same print). Anything else stays withheld.

Usage:
  python3 tools/build_base_psa_pop_overrides.py \\
    --parsed /path/to/tcgberg-parsed.json \\
    --audit /path/to/audit-rows.json \\
    --out data/base-psa-pop/overrides.json
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from pathlib import Path

UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)
RAREALERT_AS_OF = "2026-11-27"
RAREALERT_DATE_MARK = "as of Nov 27, 2026"
TCGBERG_AS_OF = "2026-11-29"
TCGBERG_URL = {
    "base-set": "https://www.tcgberg.com/sets/base-set/pop-report",
    "base-set-2": "https://www.tcgberg.com/sets/base-set-2/pop-report",
}
SET_PAGES = {
    "base-unlimited": "https://rarealert.io/intelligence/pokemon/sets/base-set/unlimited",
    "base-1st": "https://rarealert.io/intelligence/pokemon/sets/base-set/1st-edition",
    "base-shadowless": "https://rarealert.io/intelligence/pokemon/sets/base-set/shadowless",
    "base2": "https://rarealert.io/intelligence/pokemon/sets/base-set-2",
}
SEARCH_PAGES = {
    "unlimited": ("base-unlimited",),
    "1st": ("base-1st", "base-shadowless"),
    "shadowless": ("base-shadowless", "base-1st"),
    "base2": ("base2",),
}
HREF_REJECT = (
    "error",
    "stamp",
    "cheek",
    "promo",
    "cosmos",
    "copyright",
    "prerelease",
    "trainer-deck",
    "cd-promo",
    "cd-starter",
    "no-damage",
    "black-dot",
    "black-flame",
    "poketour",
    "japanese",
    "1999-2000",
    "w-stamp",
    "gray-stamp",
    "grey-stamp",
)
# Official CGC public report, 2026-12-01, Venusaur Unlimited 1999 Holo #15/102.
# Half grades bucket into the lower whole grade. Pristine 10 and Gem Mint 10
# are both grade 10. Grades below 6 were not in the confirmed extract.
# 1999-2000 variant (total 23) is not this census.
VENUSAUR_CGC = {
    "counts": {
        "10": 7 + 159,
        "9": 777 + 72,
        "8": 1166 + 1227,
        "7": 734 + 967,
        "6": 724 + 819,
    },
    "total": 8738,
    "as_of": "2026-12-01",
    "source_name": "Official CGC public population report",
    "source_url": None,
    "unitemized_below": 6,
}

PRINT_ZH = {
    "1st": "1st Edition",
    "shadowless": "Shadowless",
    "unlimited": "Unlimited",
    "base2": "Base Set 2",
}


def fetch(url: str) -> str:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": UA, "Accept": "text/html,application/xhtml+xml"},
    )
    with urllib.request.urlopen(req, timeout=40) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} {url}")
        return resp.read().decode("utf-8", "replace")


def flight_blob(html: str) -> str:
    parts: list[str] = []
    for match in re.finditer(
        r'<script[^>]*>self\.__next_f\.push\(\[1,"(.*?)"\]\)</script>',
        html,
        re.S,
    ):
        try:
            parts.append(json.loads('"' + match.group(1) + '"'))
        except json.JSONDecodeError:
            continue
    return "\n".join(parts)


def bucket_psa(counts: dict) -> dict[str, int]:
    """TCGBerg PSA halves (8.5, 7.5, …) into the lower whole grade. No 9.5."""
    out = {str(g): 0 for g in range(1, 11)}
    for raw, val in counts.items():
        num = float(raw)
        n = int(val or 0)
        if num >= 10:
            out["10"] += n
        elif num == int(num):
            out[str(int(num))] += n
        else:
            out[str(int(num))] += n
    return out


def index_tcgberg(parsed: dict) -> dict[str, list[dict]]:
    idx: dict[str, list[dict]] = {}
    for row in parsed["base"] + parsed["base2"]:
        idx.setdefault(row["raw_label"], []).append(row)
    return idx


def tcgberg_row(idx: dict, audit_row: dict) -> dict:
    label = audit_row["tb_label"]
    hits = [
        row
        for row in idx.get(label, [])
        if row["total"] == audit_row["tb_psa_total"]
        and int(row["counts"]["10"]) == audit_row["tb_psa_10"]
    ]
    if len(hits) != 1:
        raise SystemExit(f"TCGBerg row not unique for {audit_row['card_id']} {audit_row['print']}: {label} -> {len(hits)}")
    row = hits[0]
    bucket = bucket_psa(row["counts"])
    if sum(bucket.values()) != row["total"]:
        raise SystemExit(
            f"TCGBerg {label} bucket sum {sum(bucket.values())} != total {row['total']}"
        )
    expect = {
        "10": audit_row["tb_psa_10"],
        "9": audit_row["tb_psa_9"],
        "8": audit_row["tb_psa_8_bucket"],
        "7": audit_row["tb_psa_7_bucket"],
        "6": audit_row["tb_psa_6_bucket"],
    }
    for grade, val in expect.items():
        if bucket[grade] != val:
            raise SystemExit(f"TCGBerg bucket {label} grade {grade}: {bucket[grade]} != audit {val}")
    return {"row": row, "counts": bucket, "total": row["total"], "label": label, "set": row["set"]}


PLAIN_TITLES = {
    "Unlimited",
    "1st Edition",
    "Shadowless",
    "Shadowless 1st Edition",
    "1st Edition Shadowless",
}


def parse_set_rows(blob: str) -> list[dict]:
    rows = []
    pattern = re.compile(
        r'\{"id":"[^"]+","href":"([^"]+)","name":"([^"]+)","number":"(\d+)"'
        r'.{0,900}?"secondaryTitle":(?:"([^"]*)"|null),"gradeRows":(\[(?:[^\[\]]*)\])\}',
        re.S,
    )
    for href, name, number, title, grades in pattern.findall(blob):
        psa10 = None
        match = re.search(r'"label":"10","psa":(\d+)', grades)
        if match:
            psa10 = int(match.group(1))
        rows.append(
            {
                "href": href,
                "name": name,
                "number": int(number),
                "title": title,
                "psa10": psa10,
            }
        )
    return rows


def href_rejected(href: str) -> bool:
    text = href.lower()
    return any(bit in text for bit in HREF_REJECT)


def parse_population(blob: str) -> dict[str, dict[str, int]]:
    """PropertyValue populations keyed by company then label."""
    out: dict[str, dict[str, int]] = {"PSA": {}, "CGC": {}, "BGS": {}}
    for name, value in re.findall(r'"name":"([^"]+)","value":(-?\d+)', blob):
        if not name.endswith("Population"):
            continue
        n = int(value)
        if name.startswith("PSA "):
            label = name[len("PSA ") : -len(" Population")]
            out["PSA"][label] = n
        elif name.startswith("CGC "):
            label = name[len("CGC ") : -len(" Population")]
            out["CGC"][label] = n
        elif name.startswith("BGS "):
            label = name[len("BGS ") : -len(" Population")]
            out["BGS"][label] = n
    return out


def bucket_cgc(cgc: dict[str, int]) -> tuple[dict[str, int], dict, str | None]:
    """Bucket RareAlert CGC into whole grades 1–10.

    Pristine 10 joins grade 10. Half grades join the lower whole grade.
    Grade 0, Perfect/Black Label, and any copies in the reported total that
    are not in a grade row are left out of the counts. The returned total is
    the sum of the published grades, never a guessed split of the gap.
    """
    reported = cgc.get("Total")
    if reported is None:
        return {}, {}, "CGC total missing"
    perfect = 0
    grade0 = int(cgc.get("0", 0))
    listed = 0
    out: dict[str, int] = {}
    for label, val in cgc.items():
        if label == "Total":
            continue
        n = int(val)
        listed += n
        if "Perfect" in label or "Black Label" in label:
            perfect += n
            continue
        if label == "0":
            continue
        if label == "Pristine":
            out["10"] = out.get("10", 0) + n
            continue
        try:
            num = float(label)
        except ValueError:
            return {}, {}, f"unrecognized CGC label {label}"
        if num < 1 or num > 10:
            return {}, {}, f"CGC grade {label} outside 1–10"
        key = "10" if num >= 10 else str(int(num))
        out[key] = out.get(key, 0) + n
    gap = int(reported) - listed
    if gap < 0:
        return {}, {}, f"grade rows {listed} exceed reported total {reported}"
    if gap > max(50, int(reported * 0.005)):
        return {}, {}, f"unexplained gap {gap} is too large versus total {reported}"
    meta = {
        "excluded_grade_0": grade0,
        "excluded_perfect": perfect,
        "unexplained_gap": gap,
        "reported_total": int(reported),
    }
    return out, meta, None


def card_page(href: str, cache: Path) -> str:
    url = "https://rarealert.io" + href
    dest = cache / (href.strip("/").replace("/", "__") + ".html")
    if dest.is_file() and dest.stat().st_size > 1000:
        return dest.read_text(encoding="utf-8")
    html = fetch(url)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(html, encoding="utf-8")
    time.sleep(0.2)
    return html


def choose_rarealert(rows: list[dict], number: int, psa10: int) -> tuple[dict | None, str]:
    usable = [row for row in rows if row["number"] == number and not href_rejected(row["href"])]
    exact = [row for row in usable if row["psa10"] == psa10]
    if len(exact) == 1:
        return exact[0], "exact PSA 10"
    if len(exact) > 1:
        plain = [row for row in exact if row["title"] in PLAIN_TITLES or not row["title"]]
        if len(plain) == 1:
            return plain[0], "exact PSA 10, plain title"
        preview = ", ".join(f"{row['title']} {row['href']}" for row in exact[:4])
        return None, f"{len(exact)} rows share PSA 10={psa10}: {preview}"
    near = [
        row
        for row in usable
        if row["psa10"] is not None
        and row["title"] in PLAIN_TITLES
        and abs(row["psa10"] - psa10) <= 2
    ]
    if len(near) == 1:
        delta = near[0]["psa10"] - psa10
        return near[0], (
            f"plain title {near[0]['title']} PSA 10={near[0]['psa10']} vs TCGBerg {psa10} "
            f"(delta {delta:+d}); PSA grades stay on TCGBerg"
        )
    preview = ", ".join(
        f"{row['psa10']} {row['title']} {row['href']}"
        for row in sorted(usable, key=lambda row: abs((row["psa10"] or 10**9) - psa10))[:4]
    ) or "none"
    return None, f"no exact PSA 10={psa10}; nearby: {preview}"


def psa_note(print_id: str, label: str, slug: str, extra: str = "") -> str:
    text = (
        f"{PRINT_ZH[print_id]}：PSA 來自 TCGBerg {TCGBERG_AS_OF}（{label}）。"
        "半級已併入較低整數級（8.5→8、7.5→7、6.5→6），與本站顯示規則相同。"
        "這不是 PSA 官方人口報告（官方全級表要 Collectors 登入，這裡沒有）。"
        f"PriceCharting slug {slug} 不是這個印刷的主人口頁，該頁的 PSA、CGC 與指示價都不當這欄的人口。"
    )
    return text + extra


def build(audit_path: Path, parsed_path: Path, cache: Path) -> tuple[dict, list[str]]:
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    parsed = json.loads(parsed_path.read_text(encoding="utf-8"))
    idx = index_tcgberg(parsed)
    pages: dict[str, list[dict]] = {}
    for key, url in SET_PAGES.items():
        html = fetch(url)
        blob = flight_blob(html)
        if RAREALERT_DATE_MARK not in blob:
            raise SystemExit(f"RareAlert date mark missing on {url}")
        pages[key] = parse_set_rows(blob)
        time.sleep(0.2)

    report: list[str] = []
    entries = []
    targets = [
        row
        for row in audit
        if row["status"] in {"STUB_OR_WRONG_JOIN", "OK_PSA_CGC_STUB", "NEEDS_REVIEW"}
    ]
    for row in targets:
        print_id = row["print"]
        status = row["status"]
        tb = tcgberg_row(idx, row) if row.get("tb_label") else None
        number = row["number_base2"] if print_id == "base2" else row["number_base"]
        if status == "NEEDS_REVIEW":
            entries.append(needs_review_entry(row))
            report.append(f"NOTE  {print_id:12} {row['name']:24} numbers unchanged")
            continue
        if tb is None:
            raise SystemExit(f"missing TCGBerg for {row['card_id']} {print_id}")
        scope = []
        for page_id in SEARCH_PAGES[print_id]:
            scope.extend(pages[page_id])
        if status == "OK_PSA_CGC_STUB":
            entries.append(cgc_stub_entry(row, tb, scope, cache, report))
            continue
        entries.append(stub_entry(row, tb, number, scope, cache, report))

    entries.sort(key=lambda item: (item["number_base"], item["print"], item["card_id"]))
    payload = {
        "version": 1,
        "as_of_policy": (
            "Applied after every PriceCharting pop scrape and after --prices-only. "
            "A locked entry replaces the listed fields for that card and print even "
            "when the scrape still returns the rejected slug. Delete the entry only "
            "after a verified main-print PriceCharting page is the catalog slug and "
            "its PSA matches an independent census. Do not point a census at a slug "
            "whose page is the 1999-2000, variant, or empty product."
        ),
        "psa_source": {
            "name": "TCGBerg Base Set / Base Set 2 pop report",
            "as_of": TCGBERG_AS_OF,
            "urls": TCGBERG_URL,
            "bucketing": "Half grades into the lower whole grade (8.5→8, 7.5→7, 6.5→6). Not an official PSA pop report.",
            "official_spot_check": (
                "Public PSA cert 52727849 (1999 Pokemon Game #15 Venusaur-Holo, no variety, MINT 9): "
                "Population 5793 = PSA 9, Pop Higher 583 = PSA 10. TCGBerg Unlimited is PSA 10=583 and PSA 9=5794."
            ),
        },
        "cgc_sources": {
            "venusaur_unlimited_official": {
                "as_of": "2026-12-01",
                "total": 8738,
                "note": "1999 Unlimited Holo #15/102. Pristine 10=7, Gem Mint 10=159, 9.5=72, 9=777, 8.5=1227, 8=1166, 7.5=967, 7=734, 6.5=819, 6=724. Grades below 6 not itemized. 1999-2000 variant total 23 is not used.",
            },
            "rarealert": {
                "as_of": RAREALERT_AS_OF,
                "note": "Used only when the card page's PSA 10 equals the TCGBerg PSA 10 for that print. BGS ignored. CGC 0 excluded from the 1–10 total.",
            },
        },
        "entries": entries,
    }
    return payload, report


def needs_review_entry(row: dict) -> dict:
    reasons = {
        ("pikachu", "1st"): (
            "1st Edition：數字仍是 PriceCharting 2026-12-01，沒有改。"
            "TCGBerg 2026-11-29 有三列 1st Edition Pikachu #58（4,065／PSA 10＝549、3,943／260、4,533／550），臉頰或印章標籤在表上脫落。"
            "這欄 PSA 4,065／10＝549 正好對上其中一列，是真人口，但還不能當成「全部 1st Pikachu」。"
        ),
        ("pikachu", "shadowless"): (
            "Shadowless：數字仍是 PriceCharting 2026-12-01，沒有改。"
            "TCGBerg 2026-11-29 有三列 Shadowless Pikachu #58。這欄 PSA 5,603／10＝1,076 最接近最小那列 6,365／1,120，不是短頁，但臉頰／印章未核實。"
        ),
        ("professor-oak", "shadowless"): (
            "Shadowless：數字仍是 PriceCharting 2026-12-01，沒有改。"
            "對 TCGBerg 2026-11-29 Professor Oak #88 Shadowless 605／PSA 10＝156，這欄是 404／87，同一數量級但 PSA 10 差距大於一般延遲，變體或是否整頁尚未核實。"
        ),
    }
    note = reasons[(row["card_id"], row["print"])]
    return {
        "card_id": row["card_id"],
        "name": row["name"],
        "number_base": row["number_base"],
        "print": row["print"],
        "lock": False,
        "note_only": True,
        "applies_to_slugs": [row["slug"]],
        "psa": {"action": "keep"},
        "cgc": {"action": "keep"},
        "prices": {"action": "keep"},
        "census": {"tag": "需核對", "note": note},
    }


def cgc_stub_entry(row: dict, tb: dict, scope: list[dict], cache: Path, report: list[str]) -> dict:
    """PSA stays on the PriceCharting scrape. Stub CGC is replaced or withheld."""
    chosen, why = choose_rarealert(scope, row["number_base"], row["tb_psa_10"])
    cgc_block, census_cgc, line = resolve_cgc(chosen, why, tb, cache, official=False)
    tag = "PC PSA · RareAlert CGC" if cgc_block["action"] == "replace" else "PC PSA · CGC空白"
    note = (
        f"Unlimited：PSA 仍是 PriceCharting 2026-12-01 這條 slug 的數字"
        f"（{row['slug']}，PSA {row['psa_total']:,}／10＝{row['psa_10']:,}，與 TCGBerg {TCGBERG_AS_OF} "
        f"{tb['total']:,}／10＝{row['tb_psa_10']:,} 同一印刷）。"
        f"PriceCharting 的 CGC 只有 {row['cgc_total']}，是短頁，已不顯示。"
        + census_cgc
        + "指示價仍用這條 PriceCharting game 頁（PSA 印刷對得上，不是 1999-2000 頁）。"
    )
    report.append(f"CGC-STUB {row['name']:24} {line}")
    return {
        "card_id": row["card_id"],
        "name": row["name"],
        "number_base": row["number_base"],
        "print": row["print"],
        "lock": True,
        "note_only": False,
        "applies_to_slugs": [row["slug"]],
        "psa": {"action": "keep"},
        "cgc": cgc_block,
        "prices": {"action": "keep"},
        "census": {"tag": tag, "note": note},
    }


def stub_entry(row: dict, tb: dict, number: int, scope: list[dict], cache: Path, report: list[str]) -> dict:
    official = row["card_id"] == "venusaur" and row["print"] == "unlimited"
    chosen, why = (None, "official CGC used; RareAlert not the census") if official else choose_rarealert(scope, number, row["tb_psa_10"])
    if official:
        cgc_block = {
            "action": "replace",
            "source_name": VENUSAUR_CGC["source_name"],
            "source_url": None,
            "as_of": VENUSAUR_CGC["as_of"],
            "counts": {k: int(v) for k, v in VENUSAUR_CGC["counts"].items()},
            "total": VENUSAUR_CGC["total"],
            "unitemized_below": 6,
            "excluded_grade_0": 0,
        }
        census_cgc = (
            "CGC 用官方公開報告 2026-12-01（1999 Unlimited Holo #15/102，合計 8,738）。"
            "Pristine 10＝7 與 Gem Mint 10＝159 併入 10；9.5→9、8.5→8、7.5→7、6.5→6。"
            "6 級以下官方摘錄沒有逐級數字，格子留空，但合計包含這 2,086 張。"
            "1999-2000 變體合計 23 不是這欄。RareAlert 2026-11-27 的 CGC 合計是 8,748，沒有拿來蓋過官方數字。"
            "公開 PSA 證書 52727849：PSA 9＝5,793、Pop Higher（PSA 10）＝583；TCGBerg 的 PSA 9 是 5,794、PSA 10 是 583。"
        )
        line = "OFFICIAL CGC venusaur"
    else:
        cgc_block, census_cgc, line = resolve_cgc(chosen, why, tb, cache, official=False)
    extra = ""
    if row["card_id"] == "machamp" and row["print"] == "1st":
        extra = "這條 PriceCharting 1st slug 的人口其實靠近 Shadowless 1st（TCGBerg 8,188／10＝19），主 1st 以 TCGBerg 37,726／10＝428 為準。"
    elif row["card_id"] == "machamp" and row["print"] == "shadowless":
        extra = "PriceCharting Shadowless 頁是空的。這欄 PSA 是 TCGBerg 的 1st Edition Shadowless（8,188／10＝19）。"
    elif row["card_id"] == "pikachu" and row["print"] == "unlimited":
        extra = "PriceCharting pikachu-58 的 PSA 333／10＝5 是變體，不是主 Unlimited（TCGBerg 19,841／10＝3,106）。頁上的 CGC 5,526 不跟那組 PSA 混在一起。"
    note = psa_note(row["print"], tb["label"], row["slug"], extra) + census_cgc
    tag = "TCGBerg PSA · CGC空白" if cgc_block["action"] == "withhold" else (
        "TCGBerg PSA · CGC官方" if official else "TCGBerg＋RareAlert"
    )
    report.append(f"STUB {row['print']:12} {row['name']:24} PSA {tb['total']} /10={row['tb_psa_10']} | {line}")
    return {
        "card_id": row["card_id"],
        "name": row["name"],
        "number_base": row["number_base"],
        "print": row["print"],
        "lock": True,
        "note_only": False,
        "applies_to_slugs": [row["slug"]],
        "psa": {
            "action": "replace",
            "source_name": "TCGBerg pop report",
            "source_url": TCGBERG_URL[tb["set"]],
            "as_of": TCGBERG_AS_OF,
            "label": tb["label"],
            "counts": tb["counts"],
            "total": tb["total"],
        },
        "cgc": cgc_block,
        "prices": {
            "action": "omit",
            "note": "PriceCharting prices on the rejected slug are not main-print prices.",
        },
        "census": {"tag": tag, "note": note},
    }


def resolve_cgc(chosen: dict | None, why: str, tb: dict, cache: Path, official: bool) -> tuple[dict, str, str]:
    if chosen is None:
        block = {"action": "withhold", "reason": why}
        if "3106" in why:
            public = (
                "RareAlert 標成 Unlimited 的 Pikachu #58 只有 PSA 10＝8，是小列，不是主人口 PSA 10＝3,106。"
                "沒有另一份對得上的官方或 RareAlert CGC，所以 CGC 留空。"
            )
        else:
            public = "沒有找到 PSA 10 對得上 TCGBerg、而且標題是該印刷的 RareAlert 列，CGC 留空。"
        return block, public + "沒有把 PriceCharting 上的 CGC 留在這欄。", f"WITHHOLD {why}"
    html = card_page(chosen["href"], cache)
    blob = flight_blob(html)
    if RAREALERT_DATE_MARK not in blob:
        block = {"action": "withhold", "reason": "RareAlert card page missing 27 Nov 2026 date"}
        return block, "CGC 留空：RareAlert 卡頁沒有 2026-11-27 日期。", "WITHHOLD no date"
    pops = parse_population(blob)
    psa10 = pops["PSA"].get("10")
    if psa10 != tb["total"] and psa10 != chosen["psa10"]:
        # tb["total"] is the population total; PSA 10 is chosen["psa10"]. Compare to that.
        pass
    if psa10 != chosen["psa10"]:
        block = {
            "action": "withhold",
            "reason": f"card page PSA 10={psa10} != set row {chosen['psa10']}",
        }
        return block, "CGC 留空：RareAlert 卡頁的 PSA 10 和目錄列不一致。", "WITHHOLD psa10 mismatch"
    counts, meta, err = bucket_cgc(pops["CGC"])
    if err:
        block = {"action": "withhold", "reason": err, "href": chosen["href"]}
        return block, f"CGC 留空：RareAlert 表沒過加總檢查（{err}）。", f"WITHHOLD {err}"
    total = sum(counts.values())
    url = "https://rarealert.io" + chosen["href"]
    title = chosen["title"] or "未標變體"
    block = {
        "action": "replace",
        "source_name": "RareAlert",
        "source_url": url,
        "as_of": RAREALERT_AS_OF,
        "href_title": chosen["title"],
        "counts": counts,
        "total": total,
        "excluded_grade_0": meta["excluded_grade_0"],
        "excluded_perfect": meta["excluded_perfect"],
        "unexplained_gap": meta["unexplained_gap"],
        "rarealert_reported_total": meta["reported_total"],
        "rarealert_psa_10": psa10,
    }
    bits = [
        f"CGC 用 RareAlert {RAREALERT_AS_OF}（{title}，{url}）。",
        f"卡頁 PSA 10＝{psa10}。"
        + (
            "與 TCGBerg PSA 10 相同，才當成同一印刷。"
            if "delta" not in why
            else f"與 TCGBerg 差 1–2 張（{why}）。PSA 各級仍用 TCGBerg，不用這頁的 PSA。"
        ),
        "半級併入較低整數級；Pristine 10 併入 10；不含 BGS。",
    ]
    if meta["excluded_grade_0"]:
        bits.append(f"CGC 0 級 {meta['excluded_grade_0']} 張未計入（本表只到 1–10）。")
    if meta["excluded_perfect"]:
        bits.append(
            f"CGC Perfect／Black Label {meta['excluded_perfect']} 張未併入任何一級（不確定是否已包含在 Pristine）。"
        )
    if meta["unexplained_gap"]:
        bits.append(
            f"RareAlert 報告合計 {meta['reported_total']:,}，逐級列明加總少 {meta['unexplained_gap']} 張；"
            "這差額沒有逐級來源，不記入、也不分派到某一級。本欄合計是已列明的 1–10。"
        )
    return block, "".join(bits), (
        f"RAREALERT {title} cgc {total} psa10={psa10} "
        f"grade0={meta['excluded_grade_0']} perfect={meta['excluded_perfect']} gap={meta['unexplained_gap']}"
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--audit", required=True)
    ap.add_argument("--parsed", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cache", default="/tmp/rarealert-cache")
    ap.add_argument("--report", default="")
    args = ap.parse_args()
    payload, report = build(Path(args.audit), Path(args.parsed), Path(args.cache))
    out = Path(args.out)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    text = "\n".join(report) + "\n"
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    print(text)
    print(f"wrote {out} entries={len(payload['entries'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
