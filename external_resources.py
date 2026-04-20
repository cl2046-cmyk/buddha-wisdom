"""
从公开网络抓取与问题相关的参考资料，供大模型分析使用。

1. CBETA（法鼓 DILA）汉文电子佛典全文检索 API — 佛经原文语境（须带 Referer）
2. 中文维基百科 / 维基文库 — 辅助背景

使用说明见：https://cbdata.dila.edu.tw/stable/static_pages/common_parameters
"""

from __future__ import annotations

import html
import os
import re
import urllib.parse
from typing import Any

import httpx

# https://foundation.wikimedia.org/wiki/Policy:User-Agent_policy
DEFAULT_HEADERS = {
    "User-Agent": "ChaJieBot/1.0 (Buddhist-culture Q&A; FastAPI; contact:none)",
    "Accept": "application/json",
}

# CBETA 要求请求带 Referer，便于统计；部署时可设环境变量 CBETA_REFERER 为你的站点
CBETA_REFERER = os.getenv("CBETA_REFERER", "https://localhost")
CBETA_SEARCH_URL = "https://cbdata.dila.edu.tw/stable/search/all_in_one"

WIKIPEDIA_ZH_API = "https://zh.wikipedia.org/w/api.php"
WIKISOURCE_ZH_API = "https://zh.wikisource.org/w/api.php"


def _strip_html(text: str) -> str:
    t = re.sub(r"<[^>]+>", "", text or "")
    return html.unescape(t).strip()


def _chinese_snippet(text: str, max_len: int = 24) -> str:
    """取问题中的连续汉字，供 CBETA 检索。"""
    m = re.findall(r"[\u4e00-\u9fff]+", text or "")
    if not m:
        return ""
    s = "".join(m)
    return s[:max_len] if s else ""


def _cbeta_query_candidates(question: str) -> list[str]:
    """生成若干检索串：先用户原意，再按话题补充经典关键词，减少单一路径偏置。"""
    seen: set[str] = set()
    out: list[str] = []
    zh = _chinese_snippet(question, 20)
    if zh and len(zh) >= 2:
        for chunk in (zh, zh[:12], zh[:8]):
            if chunk not in seen and len(chunk) >= 2:
                seen.add(chunk)
                out.append(chunk)

    # 话题导向关键词：让检索更常覆盖心经/金刚经/地藏经等经典。
    thematic_terms: list[str] = []
    if any(k in question for k in ("焦虑", "担心", "害怕", "恐惧", "不安", "失眠")):
        thematic_terms.extend(["心經", "般若", "無罣礙", "金剛經"])
    if any(k in question for k in ("执着", "放不下", "比较", "委屈", "关系", "冲突")):
        thematic_terms.extend(["金剛經", "應無所住", "凡所有相"])
    if any(k in question for k in ("亲人", "去世", "离世", "超度", "孝", "亡者", "祭奠", "生死")):
        thematic_terms.extend(["地藏經", "地藏菩薩本願經", "大願", "拔苦"])

    for w in thematic_terms + ["心經", "金剛經", "地藏經", "般若"]:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out[:6]


async def _wiki_search(
    client: httpx.AsyncClient,
    api_url: str,
    srsearch: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    params = {
        "action": "query",
        "list": "search",
        "srsearch": srsearch,
        "srlimit": limit,
        "format": "json",
        "utf8": 1,
    }
    r = await client.get(api_url, params=params)
    r.raise_for_status()
    data = r.json()
    return data.get("query", {}).get("search", []) or []


async def _wiki_extracts(
    client: httpx.AsyncClient,
    api_url: str,
    titles: list[str],
) -> list[tuple[str, str]]:
    if not titles:
        return []
    joined = "|".join(titles[:8])
    params = {
        "action": "query",
        "prop": "extracts",
        "exintro": 1,
        "explaintext": 1,
        "titles": joined,
        "format": "json",
        "utf8": 1,
    }
    r = await client.get(api_url, params=params)
    r.raise_for_status()
    data = r.json()
    pages = data.get("query", {}).get("pages", {})
    out: list[tuple[str, str]] = []
    for _pid, page in pages.items():
        title = page.get("title", "")
        extract = (page.get("extract") or "").strip()
        if title and extract:
            out.append((title, extract))
    return out


def _wikisource_title_relevant(title: str) -> bool:
    """维基文库体量极大，仅保留标题上像佛典/注疏的条目，减少小说等噪音。"""
    if not title:
        return False
    keys = (
        "經", "論", "律", "般若", "華嚴", "法華", "金剛", "阿含", "增一",
        "中阿", "長阿", "雜阿", "六祖", "壇經", "心經", "楞嚴", "淨土",
        "無量壽", "阿彌陀", "維摩", "涅槃", "法句", "出曜", "大智度",
        "摩訶", "十誦", "四分", "五分", "瑜伽", "成實", "俱舍", "釋論",
    )
    return any(k in title for k in keys)


def _trim(text: str, max_len: int) -> str:
    t = " ".join(text.split())
    if len(t) <= max_len:
        return t
    return t[: max_len - 1] + "…"


async def _fetch_cbeta_blocks(
    client: httpx.AsyncClient,
    question: str,
    max_hits: int = 8,
) -> list[str]:
    """
    调用 CBETA Data API 全文检索，返回格式化的文本块（含经名、卷次、KWIC）。
    """
    headers = {
        **DEFAULT_HEADERS,
        "Referer": CBETA_REFERER,
    }
    lines_out: list[str] = []
    seen_key: set[tuple[str, str, str]] = set()
    candidates = _cbeta_query_candidates(question)

    for cq in candidates:
        if len(lines_out) >= max_hits:
            break
        params = {"q": cq, "limit": "5"}
        r = await client.get(CBETA_SEARCH_URL, params=params, headers=headers)
        r.raise_for_status()
        data = r.json()
        results = data.get("results") or []
        for item in results:
            if len(lines_out) >= max_hits:
                break
            title = item.get("title") or ""
            work = item.get("work") or ""
            juan = item.get("juan")
            canon = item.get("canon") or ""
            kwics = (item.get("kwics") or {}).get("results") or []
            for k in kwics[:2]:
                kwic_raw = k.get("kwic") or ""
                kwic = _strip_html(kwic_raw)
                lb = k.get("lb") or ""
                vol = k.get("vol") or ""
                key = (work, lb, kwic[:80])
                if key in seen_key or not kwic:
                    continue
                seen_key.add(key)
                if juan is not None:
                    loc = f"{canon} · {work} · 第{juan}卷" if canon else f"{work} · 第{juan}卷"
                else:
                    loc = f"{canon} · {work}" if canon else work
                linehead = k.get("linehead") or ""
                url = (
                    f"https://cbetaonline.dila.edu.tw/zh/{work}"
                    if work
                    else "https://www.cbeta.org/"
                )
                lines_out.append(
                    f"·《{title}》（{loc}）\n"
                    f"  摘录：{_trim(kwic, 320)}\n"
                    f"  行号：{linehead or lb}\n"
                    f"  检索词：{cq}  |  参考：{url}"
                )

    if not lines_out:
        return []

    header = (
        "【CBETA 汉文大藏经 · 全文检索摘录】\n"
        "（数据来自法鼓文理學院 CBETA Data 公开接口；摘录为 KWIC 上下文，非整段经文，引用请以正式校勘本为准。）"
    )
    return [header + "\n" + "\n\n".join(lines_out)]


async def fetch_external_context(question: str, timeout: float = 45.0) -> str:
    """
    抓取：CBETA 佛经检索 + 中文维基百科 + 中文维基文库。
    返回供模型阅读的纯文本；任一步失败则继续其它源，并附简短说明。
    """
    q = (question or "").strip()
    if not q:
        return "（用户未输入具体问题，无外部检索。）"

    q_short = q[:120]
    blocks: list[str] = []
    errors: list[str] = []

    t = httpx.Timeout(connect=18.0, read=timeout, write=18.0, pool=18.0)
    try:
        async with httpx.AsyncClient(
            timeout=t,
            headers=DEFAULT_HEADERS,
            follow_redirects=True,
        ) as client:
            # --- 1. CBETA 佛经全文（核心外部资源）---
            try:
                cbeta_parts = await _fetch_cbeta_blocks(client, q)
                blocks.extend(cbeta_parts)
            except Exception as e:
                errors.append(f"CBETA: {type(e).__name__}: {e}")

            # --- 2. 中文维基百科 ---
            try:
                wiki_hits = await _wiki_search(client, WIKIPEDIA_ZH_API, q_short, limit=5)
                if not wiki_hits:
                    wiki_hits = await _wiki_search(
                        client, WIKIPEDIA_ZH_API, f"{q_short} 佛教", limit=5
                    )
                wiki_titles = [h.get("title", "") for h in wiki_hits if h.get("title")]
                wiki_pairs = await _wiki_extracts(client, WIKIPEDIA_ZH_API, wiki_titles)

                if wiki_pairs:
                    lines = ["【中文维基百科 · 检索摘要】（百科释义，不等同佛经原文）"]
                    for i, (title, extract) in enumerate(wiki_pairs[:5], 1):
                        url = (
                            "https://zh.wikipedia.org/wiki/"
                            + urllib.parse.quote(title.replace(" ", "_"))
                        )
                        lines.append(
                            f"{i}. 《{title}》\n{_trim(extract, 420)}\n   来源: {url}"
                        )
                    blocks.append("\n".join(lines))
            except Exception as e:
                errors.append(f"维基百科: {type(e).__name__}: {e}")

            # --- 3. 中文维基文库 ---
            try:
                ws_hits = await _wiki_search(client, WIKISOURCE_ZH_API, q_short, limit=4)
                if not ws_hits:
                    ws_hits = await _wiki_search(
                        client, WIKISOURCE_ZH_API, f"{q_short} 经", limit=4
                    )
                ws_titles = [
                    h.get("title", "")
                    for h in ws_hits
                    if h.get("title") and _wikisource_title_relevant(h.get("title", ""))
                ]
                ws_pairs = await _wiki_extracts(client, WIKISOURCE_ZH_API, ws_titles)

                if ws_pairs:
                    lines = ["【中文维基文库 · 检索摘要】（古籍电子化页面摘录）"]
                    for i, (title, extract) in enumerate(ws_pairs[:4], 1):
                        url = (
                            "https://zh.wikisource.org/wiki/"
                            + urllib.parse.quote(title.replace(" ", "_"))
                        )
                        lines.append(
                            f"{i}. 《{title}》\n{_trim(extract, 500)}\n   来源: {url}"
                        )
                    blocks.append("\n".join(lines))
            except Exception as e:
                errors.append(f"维基文库: {type(e).__name__}: {e}")

    except Exception as e:
        return (
            "（外部检索客户端异常，未能完成请求。"
            f"{type(e).__name__}: {e}）"
        )

    footer = ""
    if errors and blocks:
        footer = "\n\n【检索说明】部分来源未成功：" + "；".join(errors)
    elif errors and not blocks:
        return "（本次外部佛经与百科检索均未返回可用摘要。）" + "\n" + "；".join(errors)

    if not blocks:
        return "（未检索到 CBETA / 维基有效摘要，请依据佛学常识谨慎作答。）"

    return "\n\n".join(blocks) + footer
