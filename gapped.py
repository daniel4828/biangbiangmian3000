"""带空位的结构（#1674）：`tanto ... como`、`ni ... ni`、`ne ... pas`。

词头约定：各部分用 `...`（三个半角点，两侧空格）或 `…` 隔开。句子里这些部分
必须按顺序出现，中间夹着别的词。中文的 `由...组成` 仍走 ai.py 里原有的分支，
本模块只给非中文语言用（`lang == "zh"` 时 match_span 退化为普通子串查找）。

匹配规则：
- 每一部分按词边界、不分大小写，从上一部分结束处往后找，取最早出现的位置
- 每一部分接受词汇表里的变形（tanto → tanta/tantos/tantas），见 part_forms
- 两部分之间的空隙至少含一个字母/数字，且不超过 MAX_GAP_CHARS 个字符
本模块不抛异常。
"""
import re

MAX_GAP_CHARS = 80

_SPLIT_RE = re.compile(r"\s*(?:\.\.\.|…)\s*")


def parts(word: str) -> list[str]:
    """Split a gapped headword into its parts; [] when it is not gapped."""
    try:
        ps = [p.strip() for p in _SPLIT_RE.split(word or "")]
        ps = [p for p in ps if p]
        return ps if len(ps) >= 2 else []
    except Exception:
        return []


def is_gapped(word: str) -> bool:
    return bool(parts(word))


def part_forms(part: str, lang: str) -> list[str]:
    """`part` plus (single-token parts, non-zh) its lexicon forms. Longest first."""
    forms = [part]
    try:
        if lang != "zh" and part and " " not in part.strip():
            import lexicon
            forms.extend(lexicon.forms_of(part, lang))
    except Exception:
        return [part]
    return sorted({f for f in forms if f}, key=len, reverse=True)


def _find_part(sentence: str, forms: list[str], start: int, lang: str):
    """Earliest occurrence of any form at/after `start`; ties → longest form."""
    best = None
    for f in forms:
        if lang == "zh":
            i = sentence.lower().find(f.lower(), start)
            if i < 0:
                continue
            span = (i, i + len(f))
        else:
            m = re.compile(rf"(?<!\w){re.escape(f)}(?!\w)",
                           re.IGNORECASE | re.UNICODE).search(sentence, start)
            if not m:
                continue
            span = (m.start(), m.end())
        if best is None or span[0] < best[0] or (
                span[0] == best[0] and span[1] > best[1]):
            best = span
    return best


def match_span(sentence: str, word: str, lang: str):
    """[(start, end), ...] per part, or None when the structure is not in `sentence`."""
    try:
        ps = parts(word)
        if not ps or not sentence:
            return None
        spans: list[tuple[int, int]] = []
        pos = 0
        for idx, p in enumerate(ps):
            forms = part_forms(p, lang)
            # A later part may be found too early (inside the gap-less region);
            # retry after it if the gap rules fail.
            search_from = pos
            found = None
            while True:
                span = _find_part(sentence, forms, search_from, lang)
                if span is None:
                    return None
                if idx == 0:
                    found = span
                    break
                gap = sentence[pos:span[0]]
                if len(gap) > MAX_GAP_CHARS:
                    return None
                if re.search(r"\w", gap, re.UNICODE):
                    found = span
                    break
                search_from = span[0] + 1
            spans.append(found)
            pos = found[1]
        return spans
    except Exception:
        return None


def matches(sentence: str, word: str, lang: str) -> bool:
    return match_span(sentence, word, lang) is not None
