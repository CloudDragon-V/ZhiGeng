"""Choose concrete saved material instead of a stale headline-like AI summary."""
import re

from .content_quality import content_issue
from .material_cleaning import clean_material
from .reading_policy import short_material, source_text, english_original, reading_excerpt, brief_length


def editorial_text(item):
    """Hide obsolete generated labels without editing the source or saved record."""
    text = re.split(r"(?m)^\s*(?:来源正文|保存的正文|原文全文)[：:]?\s*$",
                    str(item.get("ai_summary") or ""), maxsplit=1)[0]
    text = clean_material(text, item)
    return re.sub(r"(?m)^[ \t]*(?:阅读提示[\s：:]*)(?:事实待核实|情绪表达较多)[。 \t]*$", "", text).strip()


def display_summary(item, *, include_body=True):
    original = english_original(item)
    if original:
        return reading_excerpt(original, english=True)
    direct = short_material(item)
    if direct:
        return direct
    expanded = editorial_text(item)
    if brief_length(expanded) >= 120 and not content_issue(
            {"title": item.get("title", ""), "summary": expanded}, source_only=True):
        return expanded
    available = source_text(item)
    if available and (include_body or len(available) > 1000):
        return reading_excerpt(available)
    fields = ("ai_summary", "article_summary", "summary")
    if include_body:
        fields += ("article_content", "source_content", "content")
    for field in fields:
        value = expanded if field == "ai_summary" else clean_material(item.get(field), item)
        if value and not content_issue({"title": item.get("title", ""), "summary": value}, source_only=True):
            return reading_excerpt(value)
    return ""
