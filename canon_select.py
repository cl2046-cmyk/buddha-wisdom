"""
智能选经：由模型圈定 2～3 条**不同经书**的候选，去重/去相似后必要时从全库补 1 条，再随机取其一；
不改动主回答的系统提示词与三段式流程。
"""

from __future__ import annotations

import json
import random
import re
from collections import deque
from typing import Any, Optional

from canon_library import CANON_LIBRARY, CanonItem

# 最近 5 次实际选用的经文在 CANON_LIBRARY 中的下标（进程内；多 worker 各有一份）
# 临时关闭：避免与「扩大候选池」叠加后可选池为空、误回退到固定第 0 条（排查期可改回 True）
CANON_RECENT_MEMORY_ENABLED = False
_recent_canon_indices: deque[int] = deque(maxlen=5)

_SELECTOR_SYSTEM = """你是一个选经助手，只做一件事：从给定的「编号候选列表」里，为用户选出最贴切、最适合开导此人的 2～3 条佛经原文（按编号）。

规则（必须严格遵守）：
1. 必须且只能从列表中的编号里选 2 条或 3 条，不能编造经文，不能改写原文。
2. **每一条必须来自不同经书**：任意两条的《经名》不得相同；禁止同一部经里挑两句（即使原文不同也不允许）。
3. 所选 2～3 条须在义理或角度上彼此有差异，又都贴合用户当下的情绪与问题。
4. 只输出一行合法 JSON，不要 markdown，不要解释。格式严格为：{"chosen_indices": [整数, 整数, ...]}
5. 数组长度为 2 或 3；每个整数取值范围为 0 到 (列表条数-1)，互不相同。"""


def _random_canon_index(n: int) -> int:
    """从全库随机一个合法下标（n>=1）。"""
    return random.randrange(0, n)


def _fallback_canon() -> dict[str, str]:
    if not CANON_LIBRARY:
        return {"id": "fallback", "title": "心经", "quote": "心无挂碍，无有恐怖。"}
    return _item_to_canon(CANON_LIBRARY[_random_canon_index(len(CANON_LIBRARY))])


def _item_to_canon(item: CanonItem) -> dict[str, str]:
    return {
        "id": str(item["id"]),
        "title": str(item["title"]),
        "quote": str(item["quote"]),
    }


def _build_candidate_block() -> str:
    lines: list[str] = []
    for i, item in enumerate(CANON_LIBRARY):
        lines.append(f'{i}. 《{item["title"]}》 原文：{item["quote"]}')
    return "\n".join(lines)


def _similar_quote(a: str, b: str) -> bool:
    """判定两条原文是否明显重复或一方为另一方子串（短句包含）。"""
    a, b = a.strip(), b.strip()
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) >= 6 and shorter in longer:
        return True
    return False


def _refine_candidates_with_diversity(indices: list[int], n: int) -> list[int]:
    """
    去重索引；强制不同经书、剔除相似原文；若曾出现重复/同经/相似，则从全库随机补 1 条满足条件的编号。
    再交给长度归一化逻辑保证 2～3 条。
    """
    raw = [i for i in indices if 0 <= i < n]
    had_problem = len(raw) != len(set(raw))

    # 去重编号，保序
    uniq_idx: list[int] = []
    seen_i: set[int] = set()
    for i in raw:
        if i not in seen_i:
            seen_i.add(i)
            uniq_idx.append(i)

    # 同一经书只保留先出现的一条
    by_book: list[int] = []
    titles: set[str] = set()
    for i in uniq_idx:
        t = CANON_LIBRARY[i]["title"]
        if t in titles:
            had_problem = True
            continue
        titles.add(t)
        by_book.append(i)

    # 剔除与已保留条「原文过近」的条目（不同经但句面大量重合）
    refined: list[int] = []
    quotes_kept: list[str] = []
    for i in by_book:
        q = CANON_LIBRARY[i]["quote"].strip()
        if any(_similar_quote(q, qk) for qk in quotes_kept):
            had_problem = True
            continue
        refined.append(i)
        quotes_kept.append(q)

    if had_problem and len(refined) < 3:
        used_titles = {CANON_LIBRARY[i]["title"] for i in refined}
        used_quotes = [CANON_LIBRARY[i]["quote"].strip() for i in refined]
        pool = [j for j in range(n) if CANON_LIBRARY[j]["title"] not in used_titles]
        random.shuffle(pool)
        for j in pool:
            qj = CANON_LIBRARY[j]["quote"].strip()
            if any(_similar_quote(qj, uq) for uq in used_quotes):
                continue
            refined.append(j)
            break

    return refined


def _extract_json_object(s: str) -> Optional[str]:
    """从模型原文中抠出第一个完整 {...} 子串（支持比 [^{}]* 更深的嵌套）。"""
    start = s.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return s[start : i + 1]
    return None


def _parse_chosen_indices(raw: str, n: int) -> list[int]:
    """解析模型返回的 JSON，得到 0..n-1 内的若干索引（可能需后续归一化为 2～3 个）。"""
    text = raw.strip()
    # 去掉常见 markdown 代码块包裹
    if "```" in text:
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```\s*$", "", text)

    data: Optional[dict] = None
    for candidate in (text, _extract_json_object(text) or ""):
        if not candidate:
            continue
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                data = obj
                break
        except json.JSONDecodeError:
            continue
    if data is None:
        return []

    out: list[int] = []
    arr = data.get("chosen_indices")
    if isinstance(arr, list):
        for x in arr:
            try:
                idx = int(x)
            except (TypeError, ValueError):
                continue
            if 0 <= idx < n and idx not in out:
                out.append(idx)
        return out

    # 兼容旧格式 {"chosen_index": n}
    one = data.get("chosen_index")
    if one is not None:
        try:
            idx = int(one)
        except (TypeError, ValueError):
            return []
        if 0 <= idx < n:
            return [idx]
    return []


def _pick_extra_supplement(base: list[int], n: int, banned: set[int]) -> Optional[int]:
    """
    在 AI 候选（2～3 条）之外，再随机补 1 条：**不同经书**、不在 base、不在 banned（通常为最近用过的下标）。
    """
    if not base or n < 1:
        return None
    titles_base = {CANON_LIBRARY[i]["title"] for i in base if 0 <= i < n}
    pool = [
        j
        for j in range(n)
        if j not in base
        and CANON_LIBRARY[j]["title"] not in titles_base
        and j not in banned
    ]
    if not pool:
        pool = [j for j in range(n) if j not in base and CANON_LIBRARY[j]["title"] not in titles_base]
    if not pool:
        return None
    return random.choice(pool)


def _finalize_pick_pool(candidates: list[int], n: int) -> list[int]:
    """
    在模型给出的 2～3 条候选基础上，额外加入 1 条不同经书；再剔除「最近 5 次用过的下标」。
    若剔除后为空，则从全库「非最近用过」中重新构成可选池。
    """
    recent = set(_recent_canon_indices) if CANON_RECENT_MEMORY_ENABLED else set()
    base = [i for i in candidates if 0 <= i < n][:3]
    extra = _pick_extra_supplement(base, n, recent)
    expanded = base + ([extra] if extra is not None else [])
    eligible = [i for i in expanded if i not in recent]
    if not eligible:
        fallback = [i for i in range(n) if i not in recent]
        if not fallback:
            return list(range(n))
        random.shuffle(fallback)
        return fallback[: min(4, len(fallback))]
    return eligible


def _record_canon_pick(index: int) -> None:
    if CANON_RECENT_MEMORY_ENABLED:
        _recent_canon_indices.append(index)


def _normalize_candidate_indices(indices: list[int], n: int) -> list[int]:
    """
    将解析结果整理为长度 2 或 3 的候选编号列表（去重、截断），不足则从全库随机补足。
    补足时优先选择**尚未出现的经书**，与主流程「不同经书」要求一致。
    """
    seen: set[int] = set()
    out: list[int] = []
    for i in indices:
        if 0 <= i < n and i not in seen:
            seen.add(i)
            out.append(i)
            if len(out) >= 3:
                return out[:3]

    if len(out) >= 2:
        return out

    if n == 1:
        return [0]

    used_titles = {CANON_LIBRARY[i]["title"] for i in out}
    pool = [i for i in range(n) if i not in seen and CANON_LIBRARY[i]["title"] not in used_titles]
    random.shuffle(pool)
    while len(out) < 2 and pool:
        j = pool.pop()
        out.append(j)
        seen.add(j)
        used_titles.add(CANON_LIBRARY[j]["title"])

    if len(out) >= 3:
        return out[:3]
    return out


def select_canon_for_question(question: str, client: Optional[Any]) -> dict[str, str]:
    """
    调用大模型从 CANON_LIBRARY 中选出 2～3 条最贴切候选，再随机取其一；
    无 client 时从全库随机一条；调用失败时亦随机兜底，不固定第 0 条。
    返回 dict 不变：id, title, quote。
    """
    n = len(CANON_LIBRARY)
    if n == 0:
        return _fallback_canon()
    if client is None:
        pick = _random_canon_index(n)
        _record_canon_pick(pick)
        return _item_to_canon(CANON_LIBRARY[pick])

    user_block = f"""用户问题：
{question.strip()}

候选经文（请选出 2～3 条编号写入 chosen_indices：**须来自不同经书**，不得两条同属一经）：
{_build_candidate_block()}
"""

    try:
        resp = client.chat.completions.create(
            model="deepseek-chat",
            messages=[
                {"role": "system", "content": _SELECTOR_SYSTEM},
                {"role": "user", "content": user_block},
            ],
            temperature=0.6,
            max_tokens=160,
            top_p=0.9,
        )
        raw = (resp.choices[0].message.content or "").strip()
        parsed = _parse_chosen_indices(raw, n)
        refined = _refine_candidates_with_diversity(parsed, n)
        candidates = _normalize_candidate_indices(refined, n)
        pool = _finalize_pick_pool(candidates, n)
        if not pool:
            pick = _random_canon_index(n)
        else:
            pick = random.choice(pool)
        _record_canon_pick(pick)
        return _item_to_canon(CANON_LIBRARY[pick])
    except Exception as e:
        print(f"选经 API 错误，全库随机兜底: {e}")
        pick = _random_canon_index(n)
        _record_canon_pick(pick)
        return _item_to_canon(CANON_LIBRARY[pick])
