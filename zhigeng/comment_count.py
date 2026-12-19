"""The same displayable comment set drives both the panel and its badge."""
from .appraisal import appraisal_entries
from .commentary import select_entries


def visible_comments(item):
    appraisal = item.get("ai_appraisal", "")
    opinions = appraisal_entries(appraisal) if isinstance(appraisal, str) else []
    record = item.get("commentary")
    raw = record.get("entries") if isinstance(record, dict) else []
    entries = select_entries(item, raw if isinstance(raw, list) else [])
    return opinions, entries


def comment_count(item):
    opinions, entries = visible_comments(item)
    return len(opinions) + len(entries)
