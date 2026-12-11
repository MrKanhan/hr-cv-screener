"""Spelling and light grammar checks for CV text.

English: pyspellchecker's frequency dictionary (loaded lazily once per process) + an allow-list of tech/business
terms, places and names + a curated map of common CV misspellings. A word is only reported when a confident
correction exists (curated map, or a frequent dictionary word one edit away) - unknown words without a close
correction are usually names or technical terms, so they are ignored. Proper nouns (capitalised words in the middle
of a sentence), ALL-CAPS acronyms and camelCase brands are skipped.
Arabic: a tiny curated list of very common misspellings. Kurdish: none (avoids noisy false positives).
"""
from __future__ import annotations

import re
import string
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from .types import Finding

__all__ = ["check_spelling", "check_grammar", "is_known", "suggest", "warm_up"]

_WL_DIR = Path(__file__).with_name("wordlists")
_LETTERS = string.ascii_lowercase


def _read_lines(name: str) -> list[str]:
    p = _WL_DIR / name
    if not p.exists():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


@lru_cache(maxsize=1)
def _allow() -> frozenset[str]:
    return frozenset(w.lower() for w in _read_lines("allow_en.txt"))


@lru_cache(maxsize=1)
def _misspell_en() -> dict[str, str]:
    out = {}
    for line in _read_lines("misspellings_en.txt"):
        parts = line.split(None, 1)
        if len(parts) == 2:
            out[parts[0].lower()] = parts[1].strip()
    return out


@lru_cache(maxsize=1)
def _misspell_ar() -> dict[str, str]:
    out = {}
    for line in _read_lines("misspellings_ar.txt"):
        parts = line.split(None, 1)
        if len(parts) == 2:
            out[parts[0]] = parts[1].strip()
    return out


@lru_cache(maxsize=1)
def _freq() -> dict:
    """Word -> corpus frequency of pyspellchecker's English dictionary (built once, ~150 ms)."""
    try:
        from spellchecker import SpellChecker
    except ImportError:          # library missing: spelling check silently disabled
        return {}
    return SpellChecker(distance=1).word_frequency.dictionary


def warm_up() -> None:
    """Load the dictionaries now (so the first CV is not slower than the others)."""
    _freq()
    _freq_ar()
    _allow()
    _misspell_en()
    _misspell_ar()


# British -> American endings (the dictionary is American-biased; CVs in the region often use British spelling)
_BRIT_SUFFIXES = (
    ("isations", "izations"), ("isation", "ization"), ("ising", "izing"), ("ised", "ized"), ("ises", "izes"),
    ("ise", "ize"), ("ysing", "yzing"), ("ysed", "yzed"), ("yse", "yze"), ("tres", "ters"), ("tre", "ter"),
    ("mmes", "ms"), ("mme", "m"), ("ences", "enses"), ("ence", "ense"), ("lled", "led"), ("lling", "ling"),
    ("ller", "ler"), ("ogues", "ogs"), ("ogue", "og"),
)


def _variants(w: str) -> list[str]:
    out = []
    for a, b in _BRIT_SUFFIXES:
        if w.endswith(a) and len(w) > len(a) + 2:
            out.append(w[: -len(a)] + b)
    if "our" in w:
        out.append(w.replace("our", "or"))
    if "ae" in w:
        out.append(w.replace("ae", "e"))
    return out


def is_known(word: str) -> bool:
    """True if `word` (any case) is a dictionary word, an allow-listed term or a British variant of one."""
    w = word.lower()
    wf = _freq()
    if not wf:
        return True
    if w in wf or w in _allow():
        return True
    if (w.endswith("'s") or w.endswith("’s")) and w[:-2] in wf:
        return True
    return any(v in wf for v in _variants(w))


def _edits1(w: str) -> set[str]:
    splits = [(w[:i], w[i:]) for i in range(len(w) + 1)]
    deletes = [a + b[1:] for a, b in splits if b]
    transposes = [a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1]
    replaces = [a + c + b[1:] for a, b in splits if b for c in _LETTERS]
    inserts = [a + c + b for a, b in splits for c in _LETTERS]
    return set(deletes + transposes + replaces + inserts)


def _best_known(cands: Iterable[str], min_freq: int) -> str | None:
    wf = _freq()
    best, best_f = None, min_freq - 1
    for c in cands:
        f = wf.get(c, 0)
        if f > best_f or (f == best_f and best is not None and f >= min_freq and c < best):
            best, best_f = c, f
    return best


def _undouble(w: str) -> list[str]:
    return [w[:i] + w[i + 1:] for i in range(1, len(w)) if w[i] == w[i - 1]]


@lru_cache(maxsize=50000)
def suggest(word: str) -> str | None:
    """Confident correction of a misspelled lower-case word, or None (cheap: edit distance 1 only)."""
    w = word.lower()
    m = _misspell_en().get(w)
    if m:
        return m
    if not _freq():
        return None
    best = _best_known(_edits1(w), 100)
    if best and best != w:
        return best
    for v in _undouble(w):                    # "proffesional" -> "profesional" -> "professional"
        if _freq().get(v, 0) >= 100:
            return v
        b = _best_known(_edits1(v), 100)
        if b and b != w:
            return b
    return None


# ---------------------------------------------------------------------------------------------------------------
_URL_EMAIL_RE = re.compile(r"\S+@\S+|https?://\S+|www\.\S+|\b\S+\.(?:com|org|net|io|iq|edu|gov|dev|app)\b\S*", re.I)
_CHUNK_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.#+/@'’&\-]*")
_PART_RE = re.compile(r"[A-Za-z]+(?:['’]s)?")
_BAD_CHARS = set("0123456789_#+/@&")
_AR_TOKEN_RE = re.compile(r"[ء-يـً-ْ٠-٩ٱ-ۓە]+")
_AR_STRIP = dict.fromkeys(list(range(0x064B, 0x0653)) + [0x0640], None)
_RUN_TOGETHER_RE = re.compile(r"(?<=[a-z]{2})\.(?=[A-Z][a-z]{2})")      # "closing.Organized" (missing space)


def _blank(match: re.Match) -> str:
    return " " * len(match.group(0))


# Sorani orthography: a word never starts with a plain ر (always ڕ), and a plain ه between two consonants (or after a
# consonant at the end of a word) stands for the vowel ە. Only applied to CVs that consistently use Kurdish letters.
_CKB_TOKEN_RE = re.compile(r"[ء-يٱ-ەی‌]+")
_CKB_SPECIFIC_RE = re.compile(r"[ڕڵێۆە]")
_KU_ONLY_RE = re.compile(r"[کیگپچژڤڕڵێۆە]")
_CKB_VOWELISH = set("اەێیوۆئهآأإ‌")
_CKB_LETTERS = set("ءآأؤإئابةتثجحخدذرزسشصضطظعغفقكلمنهوىيٱپچژکگڕڵۆێەیڤ")


def _ckb_fix(tok: str) -> str | None:
    """Corrected spelling of a Sorani token that breaks one of the orthography rules above, or None."""
    if len(tok) < 4 or "‌" in tok:
        return None
    if tok[0] == "ر" and _CKB_SPECIFIC_RE.search(tok):
        return "ڕ" + tok[1:]
    if not _KU_ONLY_RE.search(tok):          # Arabic-spelled word inside a Kurdish line (e.g. a company name)
        return None
    for i in range(1, len(tok)):
        if tok[i] != "ه":
            continue
        prev = tok[i - 1]
        nxt = tok[i + 1] if i + 1 < len(tok) else ""
        if prev in _CKB_VOWELISH or prev not in _CKB_LETTERS:
            continue
        if nxt == "" or (nxt not in _CKB_VOWELISH and nxt in _CKB_LETTERS):
            return tok[:i] + "ە" + tok[i + 1:]
    return None


@lru_cache(maxsize=1)
def _freq_ar() -> dict:
    """Word -> frequency of pyspellchecker's Arabic dictionary (loaded on the first Arabic CV, ~0.3 s)."""
    try:
        from spellchecker import SpellChecker
        return SpellChecker(language="ar", distance=1).word_frequency.dictionary
    except Exception:            # library or dictionary missing: Arabic dictionary check disabled
        return {}


_AR_LETTERS = "ءآأؤإئابةتثجحخدذرزسشصضطظعغفقكلمنهوىي"
_AR_WORD_RE = re.compile(r"[ء-ي]{4,}")


@lru_cache(maxsize=1)
def _allow_ar() -> frozenset[str]:
    return frozenset(_read_lines("allow_ar.txt"))


@lru_cache(maxsize=20000)
def _ar_fix(tok: str) -> str | None:
    """Confident correction of an Arabic word (final ه typed for ة, two swapped inner letters, a dropped inner
    letter). Words of the allow-list (places, organisations) are never corrected."""
    wf = _freq_ar()
    if not wf or tok in _allow_ar():
        return None
    f0 = wf.get(tok, 0)
    if f0 >= 400:
        return None
    if tok.endswith("ه"):
        alt = tok[:-1] + "ة"
        fa = wf.get(alt, 0)
        if fa >= 1000 and fa >= 10 * max(f0, 1):
            return alt
    if f0 >= 5:
        return None
    best, best_f = None, 0
    cands = {tok[:i] + tok[i + 1] + tok[i] + tok[i + 2:] for i in range(1, len(tok) - 2)}
    cands |= {tok[:i] + c + tok[i:] for i in range(1, len(tok)) for c in _AR_LETTERS}
    for c in cands:
        f = wf.get(c, 0)
        if f > best_f:
            best, best_f = c, f
    if best and best != tok and best_f >= 1000:
        return best
    return None


def _ckb_items(items: list[tuple[int, str, str, str]]) -> bool:
    return sum(len(_CKB_SPECIFIC_RE.findall(line)) for _i, line, _s, _m in items) >= 15


def check_spelling(items: Iterable[tuple[int, str, str, str]], limit: int = 5) -> list[Finding]:
    """items: (line index, original line, section key, mode) with mode "full" or "map_only" (curated list only,
    used for sections full of names/technical terms). Returns at most `limit` spelling Findings, one per word,
    each with the verbatim word as evidence_quote and a `suggestion` param."""
    out: list[Finding] = []
    seen: set[str] = set()
    mis_en = _misspell_en()
    mis_ar = _misspell_ar()
    wf = _freq()
    allow = _allow()
    items = list(items)
    ckb = _ckb_items(items)
    n_ar = 0
    # words of short lines (titles, company / place lines) are treated as names by the Arabic dictionary check
    short_ar = {t.translate(_AR_STRIP) for _i, ln_, _s, _m in items if not ln_.isascii() and len(ln_.split()) < 6
                for t in _AR_TOKEN_RE.findall(ln_)}
    for line_idx, line, section, mode in items:
        if len(out) >= limit:
            break
        if ckb and mode == "full" and _CKB_SPECIFIC_RE.search(line):
            for m in _CKB_TOKEN_RE.finditer(line):
                tok = m.group(0)
                fix = _ckb_fix(tok)
                if fix and tok not in seen:
                    seen.add(tok)
                    out.append(Finding("spelling", "low", {"word": tok, "suggestion": fix, "line": line_idx + 1},
                                       evidence_quote=tok, location=section))
                    if len(out) >= limit:
                        return out
        if not line.isascii() and not ckb and mode == "full" and not _CKB_SPECIFIC_RE.search(line):
            sentence = len(line.split()) >= 6
            for m in _AR_TOKEN_RE.finditer(line):
                tok = m.group(0)
                key = tok.translate(_AR_STRIP)
                if not _AR_WORD_RE.fullmatch(key) or key in seen or n_ar >= 3:
                    continue
                corr = mis_ar.get(key) or (_ar_fix(key) if sentence and key not in short_ar else None)
                if corr:
                    seen.add(key)
                    n_ar += 1
                    out.append(Finding("spelling", "low", {"word": tok, "suggestion": corr, "line": line_idx + 1},
                                       evidence_quote=tok, location=section))
                    if len(out) >= limit:
                        return out
        elif mis_ar and not line.isascii():
            for m in _AR_TOKEN_RE.finditer(line):
                tok = m.group(0)
                key = tok.translate(_AR_STRIP)
                corr = mis_ar.get(key)
                if corr and key not in seen:
                    seen.add(key)
                    out.append(Finding("spelling", "low", {"word": tok, "suggestion": corr, "line": line_idx + 1},
                                       evidence_quote=tok, location=section))
                    if len(out) >= limit:
                        return out
        if not any("a" <= ch.lower() <= "z" for ch in line):
            continue
        clean = _RUN_TOGETHER_RE.sub(". ", _URL_EMAIL_RE.sub(_blank, line))
        first = True
        # capitalised words are only checked at the start of a real sentence (titles, company and place lines are
        # short and full of proper nouns)
        sentence_like = len(clean.split()) >= 6
        for cm in _CHUNK_RE.finditer(clean):
            chunk = cm.group(0).rstrip(".,;:!?)'’-").lstrip("'(")
            before = clean[:cm.start()].rstrip()
            sentence_start = sentence_like and (first or before[-1:] in (".", "!", "?", "•", "*", "▪", "●"))
            first = False
            if not chunk or any(c in _BAD_CHARS for c in chunk) or "." in chunk:
                continue
            for part in chunk.split("-"):
                if not _PART_RE.fullmatch(part):
                    continue
                base = part[:-2] if part[-2:] in ("'s", "’s") else part
                if len(base) < 4 or base.isupper() or any(c.isupper() for c in base[1:]):
                    continue
                low = base.lower()
                if low in seen or low in allow:
                    continue
                corr = mis_en.get(low)
                if corr is None:
                    if mode != "full" or not wf or is_known(low):
                        continue
                    title = base[0].isupper()
                    if title:
                        # capitalised: proper noun unless at a sentence start with a frequent close correction
                        if not sentence_start or len(low) < 5:
                            continue
                        corr = suggest(low)
                        if not corr or wf.get(corr, 0) < 1000:
                            continue
                    else:
                        corr = suggest(low)
                        if not corr:
                            continue
                if base[0].isupper():
                    corr = corr[:1].upper() + corr[1:]
                seen.add(low)
                out.append(Finding("spelling", "low", {"word": base, "suggestion": corr, "line": line_idx + 1},
                                   evidence_quote=base, location=section))
                if len(out) >= limit:
                    return out
    return out


# ---------------------------------------------------------------------------------------------------------------
_REPEAT_RE = re.compile(r"\b([A-Za-z]{2,})\s+(\1)\b", re.I)
_REPEAT_OK = {"had", "that", "bye", "very", "so", "no", "yes", "ha", "la", "bora", "walla", "is"}
_A_VOWEL_RE = re.compile(r"(?<![A-Za-z'’\-])a\s+([aeiAEI][a-z]+)\b")
_AN_CONS_RE = re.compile(r"(?<![A-Za-z'’\-])an\s+([bcdfgjklmnpqrstvwyz][a-z]+)\b")


# Conservative agreement / verb-form rules (each pattern is an unambiguous error in standard written English).
_BASE_VERBS = (r"work|manage|handle|prepare|do|make|use|help|develop|create|organi[sz]e|coordinate|study|teach|write"
               r"|build|analy[sz]e|know|like|want|need|believe|communicate|deal|finish|complete|improve|perform")
_PLURALS = (r"tasks|projects|reports|results|targets|colleagues|employees|customers|clients|students|members"
            r"|records|goals|products|services|systems|deadlines|documents|invoices|orders|requests|activities"
            r"|campaigns|accounts|patients|shipments|users|achievements|responsibilities|duties")
_GRAMMAR_EN = [
    re.compile(r"(?<![A-Za-z'’])I\s+(?:has|is|are)(?![A-Za-z'’])"),
    re.compile(r"(?<![A-Za-z'’])(?:[Ww]e|[Tt]hey|[Yy]ou)\s+(?:has|is|was)(?![A-Za-z'’])"),
    re.compile(r"(?<![A-Za-z'’])(?:[Hh]e|[Ss]he)\s+(?:have|are)(?![A-Za-z'’])"),
    re.compile(r"(?<![A-Za-z])[Rr]esponsible\s+of(?![A-Za-z])"),
    re.compile(r"(?<![A-Za-z])(?:am|is|are|was|were)\s+interesting\s+in(?![A-Za-z])"),
    re.compile(r"(?<![A-Za-z'’])I\s+am\s+(?:" + _BASE_VERBS + r")(?![A-Za-z'’\-])"),
    re.compile(r"(?:^|(?<=[.!?]\s))[\s\-*•·▪●–]*Me\s+and\s+(?:my|our|the|his|her)\s+[a-z]+"),
    re.compile(r"(?<![A-Za-z])(?:[Tt]he|[Oo]ur|[Mm]y|[Aa]ll|[Tt]hese|[Tt]hose)\s+(?:" + _PLURALS + r")\s+was(?![A-Za-z])"),
    re.compile(r"(?<![A-Za-z])(?:[Oo]ur|[Tt]he|[Mm]y)\s+(?:department|company|organi[sz]ation)\s+have\s+"
               r"(?:achieved|completed|met|reached|increased|improved|delivered)(?![A-Za-z])"),
    re.compile(r"(?<![A-Za-z])(?:was|were)\s+(?:finished|completed|achieved|prepared|delivered)\s+(?:the|all|a|an)\s"),
]
_KU_LETTERS_RE = re.compile(r"[ڕڵێۆەپچژگڤ]")
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?؟])\s+")
_SENT_LEAD = " \t-*•·▪●◦–—"
_GRAMMAR_AR = [re.compile(r"(?<![ء-ي])بشكل\s+(?!ال)[ء-ي]{2,}ية(?![ء-ي])")]
_GRAMMAR_CKB = [
    # 1st person singular subject with a 3rd person present verb (no relative clause in between)
    re.compile(r"^من\s+(?:(?!کە\s)\S+\s+){0,8}?(?:دە|ئە)\S{1,8}?(?:ات|ێت|ەن)(?=[\s.،!؟]|$)"),
    # 1st person plural subject with a 1st person singular verb
    re.compile(r"^ئێمە\s+(?:(?!کە\s)\S+\s+){0,12}?(?:بووم|کردم|هێنام|دەکەم|ئەکەم|دەبم)(?=[\s.،!؟]|$)"),
    # 3rd person plural subject with a 1st person singular verb
    re.compile(r"^ئەوان\s+(?:(?!کە\s)\S+\s+){0,8}?(?:(?:دە|ئە)\S{1,8}?ەم|کردم|بووم)(?=[\s.،!؟]|$)"),
]


def _sentences(line: str):
    """(start, end) offsets of the sentences of a line, without leading bullet characters."""
    pos = 0
    for part in _SENT_SPLIT_RE.split(line):
        start = line.find(part, pos)
        pos = start + len(part)
        lead = len(part) - len(part.lstrip(_SENT_LEAD))
        if part.strip(_SENT_LEAD):
            yield start + lead, pos


def _agreement(line: str) -> str | None:
    """Verbatim sentence of `line` with an agreement / verb-form error, or None."""
    if any("a" <= ch.lower() <= "z" for ch in line):
        for rx in _GRAMMAR_EN:
            m = rx.search(line)
            if m:
                for a, b in _sentences(line):
                    if a <= m.end() - 1 < b or a <= m.start() < b:
                        return line[a:b].strip()
                return line.strip()
    if not line.isascii():
        ku = len(_KU_LETTERS_RE.findall(line)) >= 2
        for a, b in _sentences(line):
            sent = line[a:b].strip()
            if ku:
                if any(rx.search(sent) for rx in _GRAMMAR_CKB):
                    return sent
            elif any(rx.search(sent) for rx in _GRAMMAR_AR):
                return sent
    return None


def check_grammar(items: Iterable[tuple[int, str, str, str]], limit: int = 3) -> list[Finding]:
    """Conservative grammar checks: repeated words ("the the"), a/an misuse and clear agreement / verb-form errors
    (EN: "I has", "responsible of", "the tasks was"; AR: "بشكل يومية"; CKB: subject-verb person mismatch)."""
    out: list[Finding] = []
    for line_idx, line, section, _mode in items:
        if len(out) >= limit:
            break
        sent = _agreement(line)
        if sent:
            out.append(Finding("grammar", "low", {"phrase": sent[:160], "variant": "agreement", "line": line_idx + 1},
                               evidence_quote=sent, location=section))
            continue
        if not line.isascii() and not any("a" <= ch <= "z" for ch in line):
            continue
        clean = _URL_EMAIL_RE.sub(_blank, line)
        for m in _REPEAT_RE.finditer(clean):
            w = m.group(1)
            if w.lower() in _REPEAT_OK or w.isupper() or w[0].isupper() != m.group(2)[0].isupper():
                continue
            phrase = line[m.start():m.end()]
            out.append(Finding("grammar", "low", {"phrase": phrase, "variant": "repeated_word", "line": line_idx + 1},
                               evidence_quote=phrase, location=section))
            break
        for rx in (_A_VOWEL_RE, _AN_CONS_RE):
            m = rx.search(clean)
            if m:
                nxt = m.group(1).lower()
                if rx is _A_VOWEL_RE and (nxt.startswith("eu") or nxt.startswith("ewe")):
                    continue
                phrase = line[m.start():m.end()]
                out.append(Finding("grammar", "low", {"phrase": phrase, "variant": "article", "line": line_idx + 1},
                                   evidence_quote=phrase, location=section))
        if len(out) >= limit:
            break
    return out[:limit]
