"""Personal consequences of an event and of reading about it are separate."""
from .material_cleaning import clean_material


IMPACT_SCHEMA = {
    "type": "object",
    "properties": {
        "event": {"type": "integer", "minimum": 0, "maximum": 5},
        "event_reason": {"type": "string"},
        "reading": {"type": "integer", "minimum": 0, "maximum": 5},
        "reading_reason": {"type": "string"},
    },
    "required": ["event", "event_reason", "reading", "reading_reason"],
    "additionalProperties": False,
}

IMPACT_INSTRUCTIONS = """另在 impact 中评估对这位读者的影响。依据 profile 的目标、处境及偏好与正文事实，分别给出两个独立的 0 到 5 整数分。分数只表示影响大小，不表示文章质量、立场、喜恶、热度或推荐顺序。
event 衡量现实影响。即使读者从未看过这篇报道，事件本身会多大程度改变读者的学习、工作、开销、机会、日程或生活？仅仅感兴趣、关键词重合不算直接影响。event_reason 点明具体变化、与读者的联系、影响途径或成立条件。
reading 衡量阅读影响。相比没读，看完后读者的判断、选择、行动、注意力或情绪会改变多少？能解决当前问题、改变做法、引发焦虑、分心或无效追踪都可能有高分。reading_reason 写清获益或干扰的方向和具体原因，兼有两者时指出主要影响。不要认定读者必然有某种心理反应。
两个量表分别使用同一强度尺度。0 几乎无影响，1 很轻微，2 有限或间接，3 明显，4 很强，5 足以改变重要决定、实际安排或持续占用注意力。现实影响小而阅读影响大完全合理。资料缺失时写清条件，不编造读者的职业、订阅、资产或生活处境。每条理由用一句简短中文，尽量在 45 字内，避免空话，不在摘要或五条评论中重复打分。"""


def valid_impact(value):
    """An unavailable score is different from zero. Never invent a fallback."""
    if not isinstance(value, dict) or set(value) != set(IMPACT_SCHEMA["required"]):
        return None
    result = {}
    for key in ("event", "reading"):
        score = value[key]
        reason = value[key + "_reason"]
        if type(score) is not int or not 0 <= score <= 5 or not isinstance(reason, str) or len(reason) > 120:
            return None
        text = " ".join(clean_material(reason).split())
        if not text:
            return None
        result[key] = score
        result[key + "_reason"] = text
    return result


def impact_label(value):
    return f"现实影响 {value['event']}/5   ·   阅读影响 {value['reading']}/5"
