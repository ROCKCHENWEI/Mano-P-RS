"""Local result verification for the mano_p tool.

The CLI's own ``--expected-result`` evaluation runs on the cloud agent only; in
``--local`` mode it never fires, and the on-device model is a GUI-action model
(it answers questions with ``<action>`` blocks), so it cannot judge outcomes.
Verification is therefore deterministic: OCR the final screen and look for the
expected content. Non-textual expectations return "uncertain" — the caller (a
vision-capable agent) should judge the evidence screenshot itself.
"""

from __future__ import annotations

import json
import os
import re
from difflib import SequenceMatcher

try:  # package import (Hermes loader) — falls back to a plain import elsewhere
    from .runtime import _run_cmd
except ImportError:  # pragma: no cover
    from runtime import _run_cmd

OCR_TIMEOUT_SECONDS = 120
#: One wrong character in a 5-char CJK phrase scores 0.8; 0.75 tolerates it
#: without letting an unrelated line through.
FUZZY_RATIO = 0.75
#: Below this length, fuzzy matching is too permissive to be safe.
FUZZY_MIN_LEN = 4
TESSDATA_DIR = os.path.expanduser("~/Documents/Coding/mano-P/tessdata")
# OCR confusions that must not fail a match (0/o, 1/l, 5/s, 8/b, ...).
_OCR_LOOKALIKE = str.maketrans({"o": "0", "l": "1", "i": "1", "s": "5", "b": "8", "z": "2", "g": "9"})

# Words that describe the expectation instead of naming the content to look for.
_EXPECTATION_NOISE = (
    "搜索框中", "屏幕中", "界面上", "页面上", "备忘录中", "笔记中", "窗口中", "列表中",
    "显示了", "显示", "包含了", "包含", "出现了", "出现", "有一条", "一条", "内容是",
    "内容为", "文字是", "文字为", "文字", "文本", "应该", "必须", "请", "是否",
    "新", "的", "了", "中", "上", "里", "被", "已", "有",
)


def _venv_python() -> str:
    """Interpreter of the project venv (has Pillow for the inverted OCR pass)."""
    try:
        with open(os.path.expanduser("~/.mano/config.json"), encoding="utf-8") as handle:
            configured = str(json.load(handle).get("python-path") or "")
        if configured and os.path.isfile(configured):
            return configured
    except Exception:
        pass
    default = os.path.expanduser("~/Documents/Coding/mano-P/venv/bin/python3")
    return default if os.path.isfile(default) else ""


def _ocr_text(image_path: str) -> "str | None":
    """Extract on-screen text (tesseract, incl. an inverted pass for dark UIs).

    The helper runs in the project venv (it needs Pillow to invert the image);
    dark-mode windows render light text on a dark background, which tesseract
    misses unless the image is inverted.
    """
    helper = os.path.expanduser("~/Documents/Coding/mano-P/tools/ocr.py")
    python_path = _venv_python()
    if python_path and os.path.isfile(helper):
        code, out, timed_out = _run_cmd([python_path, helper, image_path], OCR_TIMEOUT_SECONDS)
        if not timed_out and code == 0 and out.strip():
            return out
    # Fallback: Vision (good on Latin, unreliable on Chinese here).
    try:
        from Foundation import NSURL
        from Vision import VNImageRequestHandler, VNRecognizeTextRequest

        url = NSURL.fileURLWithPath_(image_path)
        handler = VNImageRequestHandler.alloc().initWithURL_options_(url, None)
        request = VNRecognizeTextRequest.alloc().init()
        request.setRecognitionLevel_(1)
        request.setAutomaticallyDetectsLanguage_(True)
        handler.performRequests_error_([request], None)
        lines = [obj.topCandidates_(1)[0].string()
                 for obj in request.results() if obj.topCandidates_(1)]
        if lines:
            return "\n".join(lines)
    except Exception:
        pass
    return None


def _strip_noise_edges(segment: str) -> str:
    """Remove noise words only from the ends of a segment.

    Deleting them everywhere corrupts real words ("已验证" -> "验证").
    """
    text = segment.strip()
    changed = True
    while changed:
        changed = False
        for noise in sorted(_EXPECTATION_NOISE, key=len, reverse=True):
            if len(text) > len(noise) and (text.startswith(noise) or text.endswith(noise)):
                text = text[len(noise):] if text.startswith(noise) else text[:-len(noise)]
                changed = True
                break
    return text.strip()


def _key_phrase(expected: str) -> str:
    """Extract the content to look for from a natural-language expectation.

    Prefers explicitly quoted content, then the most distinctive segment
    (one carrying digits/latin), falling back to the longest remaining phrase.
    """
    text = (expected or "").strip()
    for pattern in (r"「([^」]+)」", r"“([^”]+)”", r'"([^"]+)"', r"'([^']+)'"):
        match = re.search(pattern, text)
        if match and match.group(1).strip():
            return match.group(1).strip()
    segments = re.split(r"[\s,，。;；、:：!！?？()（）\[\]【】'\"“”]+", text)
    best, best_score = "", -1
    for segment in segments:
        cleaned = _strip_noise_edges(segment)
        if len(cleaned) < 2:
            continue
        score = (100 if re.search(r"[A-Za-z0-9]", cleaned) else 0) + len(cleaned)
        if score > best_score:
            best, best_score = cleaned, score
    return best


def _latin_run(segments: list) -> str:
    """Longest run of consecutive latin/digit segments, joined with a space.

    "备忘录中有一条内容为 mano template smoke 1127 的新笔记" splits into
    segments where the only latin run is "mano template smoke 1127" — that is
    the text actually on screen, while the single longest segment would be
    just "template". Joining the run restores the full phrase.
    """
    best, current = "", []
    for segment in segments:
        if re.search(r"[A-Za-z0-9]", segment):
            current.append(segment)
        else:
            if len(" ".join(current)) > len(best):
                best = " ".join(current)
            current = []
    if len(" ".join(current)) > len(best):
        best = " ".join(current)
    return best.strip()


def _phrase_candidates(expected: str) -> list:
    """Ordered list of phrases to look for, strongest first.

    The first hit wins, so a strong full-phrase match is preferred but a
    weaker single-segment match still counts as a pass.
    """
    text = (expected or "").strip()
    candidates = []
    for pattern in (r"「([^」]+)」", r"“([^”]+)”", r'"([^"]+)"', r"'([^']+)'"):
        match = re.search(pattern, text)
        if match and match.group(1).strip():
            candidates.append(match.group(1).strip())
            break
    segments = [segment for segment in
                re.split(r"[\s,，。;；、:：!！?？()（）\[\]【】'\"“”]+", text) if segment]
    run = _latin_run(segments)
    if run and run not in candidates:
        candidates.append(run)
    single = _key_phrase(text)
    if single and single not in candidates:
        candidates.append(single)
    return candidates


def _normalize(text: str) -> str:
    """Whitespace-free, case-folded text for substring comparison."""
    return re.sub(r"\s+", "", (text or "")).casefold()


def _loose(text: str) -> str:
    """Normalised text with OCR lookalike digits folded (P0 <-> Po)."""
    return _normalize(text).translate(_OCR_LOOKALIKE)


def _fuzzy_present(phrase: str, ocr: str) -> bool:
    """True when the phrase appears in the OCR text, allowing small read errors.

    Compares against sliding windows of the phrase length inside each OCR
    line: a note title often shares its line with the date, and OCR routinely
    confuses a digit with a CJK glyph ("5" -> "引"), which whole-line
    comparison would miss.
    """
    target = _loose(phrase)
    if not target:
        return False
    best = 0.0
    width = len(target)
    for line in ocr.splitlines():
        candidate = _loose(line)
        if not candidate:
            continue
        if width <= len(candidate):
            for start in range(len(candidate) - width + 1):
                ratio = SequenceMatcher(None, target, candidate[start:start + width]).ratio()
                if ratio > best:
                    best = ratio
                    if best >= FUZZY_RATIO:
                        return True
        else:
            ratio = SequenceMatcher(None, target, candidate).ratio()
            if ratio > best:
                best = ratio
                if best >= FUZZY_RATIO:
                    return True
    return best >= FUZZY_RATIO


def _verify_against_expectation(image_path: str, expected: str) -> dict:
    """Decide whether the final screen shows the expected content."""
    candidates = _phrase_candidates(expected)
    base = {"expected_result": expected, "checked_phrase": candidates[0] if candidates else "",
            "checked_phrases": candidates}
    if not candidates:
        return {**base, "verdict": "uncertain",
                "verdict_reason": "no checkable phrase in expected_result — judge evidence_screenshot yourself"}
    ocr = _ocr_text(image_path)
    if not ocr:
        return {**base, "verdict": "uncertain",
                "verdict_reason": "no local OCR available (install tesseract) — judge evidence_screenshot yourself"}
    haystack = _loose(ocr)
    for phrase in candidates:
        if _loose(phrase) in haystack:
            return {**base, "verdict": "pass", "verdict_reason": f"'{phrase}' found on screen",
                    "matched_phrase": phrase, "ocr_excerpt": ocr[:200]}
        parts = [part for part in re.split(r"\s+", phrase) if len(part) >= 2]
        if len(parts) > 1 and all(_loose(part) in haystack for part in parts):
            return {**base, "verdict": "pass", "verdict_reason": "all parts found on screen",
                    "matched_phrase": phrase, "ocr_excerpt": ocr[:200]}
    # Fuzzy matching is the last resort and only for short phrases: on a long
    # string a 0.75 ratio can match a different phrase entirely.
    for phrase in candidates:
        if FUZZY_MIN_LEN <= len(phrase) <= 12 and _fuzzy_present(phrase, ocr):
            return {**base, "verdict": "pass",
                    "verdict_reason": f"'{phrase}' matched approximately (OCR noise)",
                    "matched_phrase": phrase, "ocr_excerpt": ocr[:200]}
    return {**base, "verdict": "fail",
            "verdict_reason": f"none of {candidates} found on screen",
            "ocr_excerpt": ocr[:200]}


def _verify_count(image_path: str, phrase: str, minimum: int) -> dict:
    """The phrase must appear at least *minimum* times on the final screen.

    Catches partial fills ("filled 13 of 15 rows") that a single-phrase check
    cannot see. Strict matching again: near-identical values must not vouch
    for each other.
    """
    key = _key_phrase(phrase) or phrase
    base = {"expected_count": {"phrase": key, "min": minimum}}
    try:
        minimum = max(1, int(minimum))
    except (TypeError, ValueError):
        minimum = 1
    ocr = _ocr_text(image_path)
    if not ocr:
        return {**base, "verdict": "uncertain",
                "verdict_reason": "no local OCR available — judge evidence_screenshot yourself"}
    haystack = _loose(ocr)
    needle = _loose(key)
    seen = haystack.count(needle) if needle else 0
    if seen >= minimum:
        return {**base, "verdict": "pass",
                "verdict_reason": f"'{key}' appears {seen} time(s), expected at least {minimum}",
                "seen": seen, "ocr_excerpt": ocr[:200]}
    return {**base, "verdict": "fail",
            "verdict_reason": f"'{key}' appears {seen} time(s), expected at least {minimum}",
            "seen": seen, "ocr_excerpt": ocr[:200]}


def _verify_all(image_path: str, phrases: list) -> dict:
    """Every phrase must be visible on the final screen.

    A single expected phrase only proves "the text is somewhere on screen" —
    a model that filled 13 of 15 rows would still pass. Listing every value
    turns that into a real completeness check.
    """
    wanted = [str(item).strip() for item in phrases or [] if str(item).strip()]
    base = {"expected_all": wanted, "checked_count": len(wanted)}
    if not wanted:
        return {**base, "verdict": "uncertain",
                "verdict_reason": "expected_all was empty — judge evidence_screenshot yourself"}
    ocr = _ocr_text(image_path)
    if not ocr:
        return {**base, "verdict": "uncertain",
                "verdict_reason": "no local OCR available — judge evidence_screenshot yourself"}
    haystack = _loose(ocr)
    found, missing = [], []
    for phrase in wanted:
        key = _key_phrase(phrase) or phrase
        # Strict containment only: fuzzy matching would let "benchcase05" be
        # satisfied by "benchcase06" (similarity 0.9) — for a series check
        # near-identical values must not vouch for each other.
        hit = _loose(key) in haystack
        (found if hit else missing).append(phrase)
    verdict = "pass" if not missing else "fail"
    reason = (f"all {len(wanted)} expected values are on screen" if not missing
              else f"{len(missing)} of {len(wanted)} expected values missing: "
                   f"{', '.join(missing[:6])}{' …' if len(missing) > 6 else ''}")
    return {**base, "verdict": verdict, "verdict_reason": reason,
            "missing": missing, "ocr_excerpt": ocr[:200]}
