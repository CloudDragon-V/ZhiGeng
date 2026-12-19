"""Source evidence, reading order and lengths for the feed, reader and AI."""
import hashlib
import re
from functools import lru_cache
from .content_quality import content_issue, source_material, SOURCE_FIELDS
from .material_cleaning import clean_material

DIRECT_SOURCE_LIMIT = 1000
MIN_BRIEF_LENGTH = 1000
_TEXT_KEYS = ("title", "url", "author", "source_name", "published_at", *SOURCE_FIELDS,
              "article_content_scope", "content_scope")
_FLAG_KEYS = ("source_text_truncated", "source_content_trimmed")


@lru_cache(maxsize=256)
def english_prose(sample, lesson=False):
    """Detect prose, not an English headline, list of URLs or code in a Chinese report."""
    sample = re.sub(r"https?://\S+|~~~.*?~~~|\x60{3}.*?\x60{3}", "", sample, flags=re.S)
    words = re.findall(r"[a-z]+", sample.lower())
    if len(words) < 5 or sum(map(len, words)) < .85 * sum(c.isalpha() for c in sample):
        return False
    return lesson or bool(set(words) & {
        "the", "this", "that", "these", "those", "there", "with", "from", "into", "and",
        "for", "of", "to", "is", "are", "was", "were", "has", "have", "had", "been", "an",
        "after", "before", "but", "can", "could", "will", "at", "on", "in", "his", "her", "their",
        "we", "they", "he", "she", "it", "what", "how", "why", "when", "you", "your", "our",
    })


def _snapshot(item):
    return tuple(str(item.get(key) or "") for key in _TEXT_KEYS) + tuple(bool(item.get(key)) for key in _FLAG_KEYS)


@lru_cache(maxsize=128)
def _policy(snapshot):
    """Cache exact immutable source snapshots, so new article text invalidates itself."""
    item = dict(zip(_TEXT_KEYS + _FLAG_KEYS, snapshot))
    # A local teaser must never replace a longer RSS description.
    if (item["article_summary"] and len(item["summary"]) > len(item["article_summary"])
            and not any(item[k] for k in ("article_content", "content", "source_content"))):
        item["article_summary"], item["summary"] = item["summary"], item["article_summary"]
    if content_issue(item, source_only=True):
        return "", 0, ""
    text = source_material(item)
    length = len(re.sub(r"\s", "", text))
    full_page = (item.get("article_content_scope") in ("source_full_text", "article_full_text")
                 and clean_material(item.get("article_content"), item) == text)
    clipped = (item.get("source_text_truncated") or item.get("source_content_trimmed")
               or item.get("article_content_scope") == "source_excerpt"
               or item.get("content_scope") in ("source_excerpt", "search_excerpt"))
    direct = text if length <= DIRECT_SOURCE_LIMIT and (not clipped or full_page) else ""
    return text, length, direct


def source_text(item):
    """Concrete cleaned source, never generated prose or recommendation text."""
    return _policy(_snapshot(item))[0]


def source_length(item):
    return _policy(_snapshot(item))[1]


def english_original(item):
    text = source_text(item)
    return text if english_prose(text[:1600], item.get("reading") == "english") else ""


def reading_excerpt(text, *, english=False):
    """Match Android's excerpt by visible characters, preferring a sentence ending."""
    if len(text) <= DIRECT_SOURCE_LIMIT:
        return text
    target, maximum = (1800, 2000) if english else (550, 700)
    visible = best = last_space = limit = 0
    distance = maximum
    for i, ch in enumerate(text, 1):
        if not ch.isspace():
            visible += 1
        if visible > maximum:
            if not english and visible <= DIRECT_SOURCE_LIMIT:
                continue
            return text[:best or last_space or limit].rstrip()
        limit = i
        if visible < target * 3 // 4:
            continue
        if ch.isspace():
            last_space = i
        if ch in "\n。！？" or (ch in ".!?" and (i == len(text) or text[i].isspace())):
            if abs(visible - target) < distance:
                best, distance = i, abs(visible - target)
    return text


def translation_source(item):
    """Excerpt used by the compact preview and older cached translations."""
    return reading_excerpt(english_original(item), english=True)


def translation_chunks(text, limit=5000):
    """Bound each request, not the story. Prefer nearby paragraph/sentence ends."""
    start = 0
    while start < len(text):
        end = min(len(text), start + limit)
        if end < len(text):
            # Avoid leaving a tiny final chunk on a one-sentence boundary.
            end = min(end, len(text) - 240)
            lower = start + (end - start) * 2 // 3
            for sep in ("\n", ". ", "? ", "! ", " "):
                pos = text.rfind(sep, lower, end)
                if pos >= 0:
                    end = pos + 1
                    break
        chunk = text[start:end].strip()
        if chunk:
            yield chunk
        start = end


def generation_passage(item):
    return next(translation_chunks(english_original(item)), "")


def _source_hash(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def translation_fields(source, translation):
    return {"ai_translation": translation, "translation_hash": _source_hash(source)}


def cached_translation(item, source):
    text = item.get("ai_translation", "")
    digest = item.get("translation_hash")
    if not text or not source or not digest:
        return ""
    if digest == _source_hash(source):
        return clean_material(text, item)
    # A 0.34 translation may still cover the exact passage with controls removed.
    # Never reuse it if the story changed or the new excerpt reaches further.
    if source == translation_source(item):
        for key in SOURCE_FIELDS:
            raw = item.get(key)
            if isinstance(raw, str) and raw:
                old = reading_excerpt(raw, english=True)
                if _source_hash(old) == digest and clean_material(old, item) == source:
                    return clean_material(text, item)
    return ""


def model_material_limit(item, budget):
    """Keep prompt sizes independent of the amount saved for the reader."""
    if item.get("article_content"):
        if item.get("source_kind") == "github":
            return min(budget, len(item.get("summary", "")) + len("\n\nREADME 摘录\n") + 5000)
        return budget
    if item.get("source_content") and item.get("source_kind") in ("rss", "bilibili", "github"):
        return min(budget, 6000 if item.get("content_scope") == "source_full_text" else 1800)
    return budget


def direct_source_text(item):
    # A known clipped excerpt cannot establish the original article's length.
    # A later successful full-page extraction supersedes an older feed flag.
    return _policy(_snapshot(item))[2]


def short_material(item):
    """Even a known excerpt stays verbatim. Its provenance is kept separately."""
    text, length, _ = _policy(_snapshot(item))
    return text if length <= DIRECT_SOURCE_LIMIT else ""


def needs_ai_summary(item):
    return source_length(item) > DIRECT_SOURCE_LIMIT


def brief_length(text):
    """Count body characters, excluding whitespace; comments are separate."""
    return len(re.sub(r"\s", "", str(text or "")))


def has_complete_brief(text, item=None):
    if not isinstance(text, str):
        return False
    if item:
        original = short_material(item)
        if original:
            return text == original
        length = source_length(item)
        if length > DIRECT_SOURCE_LIMIT:
            return 120 <= brief_length(text) <= 700
    return MIN_BRIEF_LENGTH <= brief_length(text) <= 4000
