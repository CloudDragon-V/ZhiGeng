"""Conservative, local editing of AI appraisals only; never edit source prose.

A model prompt cannot enforce a prose contract. Known corrective templates are
checked again on receipt and when old cached appraisals are displayed. Keep a
standalone statement before a trailing corrective aside; omit a whole sentence
when extracting a claim could change its meaning. No model call or storage write
is performed here, and ordinary negative facts and uncertainty remain intact.
"""
import re


_TEMPLATES = (
    ("corrective_negation", r"并不(?:必然|一定)?(?:意味着|是|代表|等(?:同)?于|能|说明|表示|表明|证明)|并非|绝非|不(?:必然)?(?:意味着|代表|等(?:同)?于|表示|表明)|不能(?:直接)?(?:说明|证明)|未必(?:意味着|代表|说明|表明|证明|等于)|不能据此|不能(?:由此|因此)(?:推出|推断|断定|证明|说明)|不(?:一定|见得)(?:意味着|代表|说明|等于)"),
    ("negative_contrast", r"而(?:不是|非)|不是[^。！？!?；;\n]{0,180}而(?:是|在)|不在(?:于)?[^。！？!?；;\n]{0,180}而在"),
    ("inflated_contrast", r"(?:不只是|不仅(?:仅)?)[^。！？!?；;\n]{0,180}(?:更是|更|而是)|真正重要的是"),
    ("imagined_misreading", r"不(?:要|应|能)(?:简单|直接)?(?:把|将)[^。！？!?；;\n]{0,100}(?:当作|当成|等同于)"),
    ("defensive_tail", r"(?:但|不过|然而)[^。！？!?；;\n]{0,12}(?:没有(?:给出|提供)|仍(?:需|待)|还要看)"),
    ("generic_reminder", r"值得注意的是|需要指出的是|理性看待|保持关注|仅供参考|不构成(?:任何)?(?:投资|医疗|法律)?建议"),
)
_COMPILED = tuple((name, re.compile(pattern)) for name, pattern in _TEMPLATES)
_FORMAT = re.compile(r"[\s\u200b-\u200f\u2060\ufeff*_`]")
_TAIL = re.compile(r"[,，]\s*(?:而\s*不\s*是|而\s*非)")
_CONDITIONAL = re.compile(r"如果|假如|假设|若|即使|虽然|尽管|只要|除非|当|为了|一旦|是否|不但|不是|不只是|不仅")
_QUOTES = re.compile(r"[“”‘’\"'「」『』]")


def _sentences(text):
    """Keep sentence punctuation inside a quotation with the whole quotation."""
    pairs = {"“": "”", "‘": "’", "「": "」", "『": "』"}
    stack, start = [], 0
    for index, character in enumerate(text):
        if stack and character == stack[-1]:
            stack.pop()
        elif character in pairs:
            stack.append(pairs[character])
        elif character == '"':
            stack.append('"')
        if not stack and character in "。！？!?；;\n":
            yield text[start:index + 1]
            start = index + 1
    if start < len(text):
        yield text[start:]


def appraisal_style_issues(text):
    """Return known template categories, not a claim to detect every AI style."""
    comparable = _FORMAT.sub("", str(text or ""))
    return [name for name, pattern in _COMPILED if pattern.search(comparable)]


def clean_opinion(text):
    """Keep exact clean sentences; never turn a negative claim into a positive."""
    if not appraisal_style_issues(text):
        return text.strip()
    kept = []
    for sentence in _sentences(text):
        if not appraisal_style_issues(sentence):
            kept.append(sentence)
            continue
        # A quoted comparison or conditional lead-in cannot safely be clipped.
        tail = _TAIL.search(sentence)
        if tail and not _QUOTES.search(sentence):
            prefix = sentence[:tail.start()].strip()
            if (len(re.sub(r"\W", "", prefix)) >= 8 and not _CONDITIONAL.search(prefix)
                    and not appraisal_style_issues(prefix)):
                kept.append(prefix.rstrip("，,；;：: ") + "。")
        # All other matches are omitted as complete sentences, retaining the
        # untouched original in storage for source inspection or regeneration.
    result = "".join(kept).strip()
    result = re.sub(r"\n[ \t]*\n(?:[ \t]*\n)+", "\n\n", result)
    return result if not appraisal_style_issues(result) else ""
