"""Format AI appraisals and enforce the same style gate on cached prose."""
import re
from difflib import SequenceMatcher
from .appraisal_style import appraisal_style_issues, clean_opinion


MAX_APPRAISALS = 5
MIN_APPRAISALS = 5
_NUMBERED = re.compile(r"(?m)^[ \t]*(\d+)(?:[.．](?:[ \t]+|(?=【))|[、)）][ \t]*)(?=\S)")
_TITLE = re.compile(r"^\s*【([^】\r\n]{1,50})】\s*")
_GENERIC_TITLE = re.compile(r"^(?:AI\s*)?(?:评议|评论|分析|观点|点评|观察|第[一二三四五六七八九十\d]+条)[\s一二三四五六七八九十\d]*$", re.I)


def _title_and_body(part):
    match = _TITLE.match(part)
    return (match.group(1).strip(), part[match.end():].strip()) if match else ("", part.strip())


def _content_title(body):
    """A legacy heading is an excerpt of its own meaning, never invented analysis."""
    first = next((piece.strip(' \n\t“”‘’\"') for piece in re.split(r"[。！？!?；;\n，,：:]", body) if piece.strip()), body.strip())
    return first if len(first) <= 24 else first[:23].rstrip() + "…"


def appraisal_entries(text):
    """Return direction titles and bodies; old numbered prose stays compatible."""
    entries = []
    for part in split_appraisal(text):
        title, body = _title_and_body(part)
        if not body:
            continue
        if not title or _GENERIC_TITLE.fullmatch(title) or appraisal_style_issues(title):
            title = _content_title(body)
        entries.append({"title": title, "text": body})
    return entries


def _numbered_parts(text):
    matches = list(_NUMBERED.finditer(text))
    if not matches or text[:matches[0].start()].strip():
        return None
    if [int(match.group(1)) for match in matches] != list(range(1, len(matches) + 1)):
        return None
    parts = [text[match.end():matches[index + 1].start() if index + 1 < len(matches) else len(text)].strip()
             for index, match in enumerate(matches)]
    return parts if all(parts) else None


def has_too_many_appraisals(text):
    """Reject an unambiguous over-limit model list, not arbitrary legacy prose."""
    parts = _numbered_parts(text.strip()) if isinstance(text, str) else None
    return parts is not None and len(parts) > MAX_APPRAISALS


def clean_appraisal(text):
    """Return displayable opinions without modifying the saved original.

    New generated lists are validated for length/count before this step. Known
    templates in cached text use this same gate, without calling a paid model.
    """
    text = str(text or "").strip()
    if not text or not appraisal_style_issues(text):
        return text
    parts = _numbered_parts(text)
    cleaned = [value for part in (parts or [text]) if (value := clean_opinion(part))]
    if not cleaned:
        return ""
    if parts and len(cleaned) > 1:
        return "\n\n".join(f"{index}. {value}" for index, value in enumerate(cleaned, 1))
    return cleaned[0]


def split_appraisal(text):
    """Return 1–5 numbered opinions after the shared style check.

    Unnumbered paragraphs may all belong to one old opinion. Never infer separate
    opinions from blank lines. Clean legacy/irregular text stays one full block.
    """
    text = clean_appraisal(text)
    if not text:
        return []
    parts = _numbered_parts(text)
    return _distinct(parts if parts and len(parts) <= MAX_APPRAISALS else [text])


def _distinct(parts):
    result, keys = [], []
    for part in parts:
        key = re.sub(r"[\W_]+", "", _title_and_body(part)[1]).casefold()
        if not key or any(key == old or SequenceMatcher(None, key, old, autojunk=False).ratio() >= .90 for old in keys):
            continue
        result.append(part)
        keys.append(key)
    return result


def distinct_appraisals(text):
    return split_appraisal(text)


def has_complete_appraisal(text):
    parts = distinct_appraisals(text)
    return len(parts) >= MIN_APPRAISALS and all(len(re.sub(r"[\W_]+", "", _title_and_body(part)[1])) >= 12 for part in parts)


def clean_generated_appraisal(text):
    """Number distinct usable comments; an incomplete set remains incomplete."""
    parts = distinct_appraisals(text)
    if len(parts) <= 1:
        return parts[0] if parts else ""
    return "\n\n".join(f"{index}. {part}" for index, part in enumerate(parts, 1))


def preparation_state(text, *, enabled=True):
    """Actual cached readiness; incomplete model output is never marked ready."""
    if has_complete_appraisal(text):
        return {"ai_comments_status": "ready", "ai_comments_message": ""}
    return {"ai_comments_status": "failed" if enabled else "disabled",
            "ai_comments_message": "评论尚不足5条不同内容，可手动重试" if enabled else "AI评论未启用"}
