"""Conservative source-content checks; title lists are not standalone stories.

No text is invented and no legacy record is mutated. A roundup is split only
when its own material has explicit matching headings with readable paragraphs.
"""
from copy import deepcopy
import hashlib
import re
from .material_cleaning import clean_material

SOURCE_FIELDS = ("article_content", "source_content", "content", "article_summary", "summary")
ROUNDUP_MESSAGE = "这是一条多新闻合集，尚未取得与各条标题对应的独立正文。"
THIN_MESSAGE = "当前只有标题、简短索引或页面介绍，尚未取得具体正文。"
_SITE_SUFFIX = re.compile(r"\s+[-–—|]\s*(?:知乎|新闻|.*?网|.*?日报|.*?News)\s*$", re.I)
_PLACEHOLDER = re.compile(r"^(?:点击)?(?:查看|阅读|继续阅读)(?:全文|原文)[。.!！…>\s]*$|^(?:read\s*more|continue\s*reading)[.\s>]*$", re.I)
_BOILERPLATE = re.compile(r"知乎[，,：:]?\s*(?:中文互联网|有问题就会有答案)|与世界分享你的知识|专业问答社区|(?:登录|注册).{0,10}(?:查看|阅读)(?:全文|内容)|关注我们.{0,10}(?:获取|了解)更多")
_RECOMMENDATION = re.compile(r"^(?:内容主题[：:]|推荐理由[：:]|这(?:条|篇)(?:简报|新闻|文章).{0,12}(?:涉及|值得|推荐)|涉及.{0,30}(?:可按|推荐|值得))")


def _normalized(text):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", str(text).lower())


def _without_site(title):
    return _SITE_SUFFIX.sub("", str(title or "").strip())


def roundup_titles(item):
    """Only explicit separators between three substantial headlines qualify.

    A normal headline with punctuation or a two-part explanatory subtitle is
    left alone. This intentionally avoids guessing topics from individual nouns.
    """
    title = _without_site(item.get("title"))
    parts = [part.strip() for part in re.split(r"[;；]|\s+[|｜]\s+", title)]
    return parts if len(parts) >= 3 and all(len(_normalized(part)) >= 6 for part in parts) else []


def is_roundup(item):
    return bool(roundup_titles(item))


def _concrete(text, title, *, body=False):
    """Check an already cleaned field without parsing the whole article again."""
    if _PLACEHOLDER.fullmatch(text) or re.fullmatch(r"https?://\S+", text):
        return False
    clean = _normalized(text)
    headline = _normalized(_without_site(title))
    # A useful short report may be one sentence. Reject pure title repetition
    # and search-result ellipses rather than requiring arbitrary paragraph counts.
    # Keep complete micro-stories and short notices. A feed index still needs
    # evidence of substance before it can take the place of an article.
    if len(clean) < 40 and not (body and clean and re.search(r"[。！？.!?][”’\"'）)]?$", text)):
        return False
    if headline and (clean in headline or clean.replace(headline, "") == ""):
        return False
    if headline and clean.startswith(headline) and len(clean) - len(headline) < 25:
        return False
    if len(clean) < 220 and _BOILERPLATE.search(text):
        return False
    if len(clean) < 100 and _RECOMMENDATION.search(text):
        return False
    if "..." not in text and "…" not in text:
        return True
    chunks = [piece.strip() for piece in re.split(r"\.\.\.|…+", text) if piece.strip()]
    if len(chunks) >= 3 and all(len(_normalized(piece)) < 40 for piece in chunks):
        return False
    return True


def _body_field(item, key):
    if key in ("article_content", "source_content", "content"):
        return True
    return key == "summary" and item.get("content_scope") in ("source_full_text", "article_full_text", "user_import")


def source_material(item):
    """Return the first substantive source field, otherwise the best raw field."""
    first = ""
    for key in SOURCE_FIELDS:
        text = clean_material(item.get(key), item)
        if text and _concrete(text, item.get("title"), body=_body_field(item, key)):
            return text
        first = first or text
    return first


def source_input(item):
    """Keep invalid cached high-priority fields out of the model's material pick."""
    row = dict(item)
    for key in SOURCE_FIELDS:
        if key in row:
            row[key] = clean_material(row[key], item)
            if not _concrete(row[key], row.get("title"), body=_body_field(item, key)):
                row.pop(key)
    return row


def content_issue(item, *, source_only=False):
    """Display-safe reason for hiding an incomplete brief; empty means readable.

    Historic AI-only summaries can remain readable, but a model's prose never
    supplies the source evidence required when producing a new issue.
    """
    if roundup_titles(item):
        return ROUNDUP_MESSAGE
    fields = SOURCE_FIELDS if source_only else (*SOURCE_FIELDS, "ai_summary")
    for key in fields:
        if item.get(key) and _concrete(clean_material(item[key], item), item.get("title"), body=_body_field(item, key)):
            return ""
    return THIN_MESSAGE


def split_roundup(item):
    titles = roundup_titles(item)
    if not titles:
        return [item]
    material = source_material(item)
    lines = material.splitlines()
    matches = []
    for index, line in enumerate(lines):
        heading = re.sub(r"^\s*(?:#{1,6}\s*|\d+[.、)）]\s*)", "", line.strip())
        key = _normalized(heading)
        if key in {_normalized(title) for title in titles}:
            matches.append((index, next(title for title in titles if _normalized(title) == key)))
    if len(matches) < 2 or len({title for _, title in matches}) != len(matches):
        return []
    result = []
    for n, (index, title) in enumerate(matches):
        end = matches[n + 1][0] if n + 1 < len(matches) else len(lines)
        section = lines[index + 1:end]
        # Do not swallow an unrelated, unmatched heading into the previous
        # story just because the parent headline omitted it.
        if any(line.strip() and (re.match(r"^\s*(?:#{1,6}\s+|\d+[.、)）]\s*)", line)
                                or (len(line.strip()) < 55 and not re.search(r"[。！？.!?]", line)))
               for line in section):
            continue
        body = "\n".join(section).strip()
        if not _concrete(body, title):
            continue
        row = deepcopy(item)
        for key in tuple(row):
            if key.startswith("ai_") or key in ("verification", "commentary", "article_summary", "translation_hash"):
                row.pop(key, None)
        identity = str(item.get("source_article_id") or item["id"])
        row.update(id="section-" + hashlib.sha256((identity + "\0" + title).encode()).hexdigest()[:24],
                   title=title, summary=body, article_content=body, source_content=body,
                   content_scope="source_excerpt", source_article_id=identity,
                   roundup_title=item.get("title", ""), roundup_section=True)
        # A parent content field must not reintroduce the other stories.
        if "content" in row:
            row["content"] = body
        result.append(row)
    return result
