"""Atomic, reversible application operations proposed by the reading assistant.

This layer accepts already-authorized structured actions, never free text. It
only changes owned preference, schedule, source-enabled and article-state fields.
The request snapshot is compared inside the same transaction as all writes.
"""
from __future__ import annotations

from copy import deepcopy
import json
import re
import sqlite3

from .store import DEFAULT_SETTINGS, SOURCE_KINDS

PREFERENCE_FIELDS = frozenset(("profile", "blocked_terms", "blocked_authors", "prefer_english", "prefer_stories"))
SCHEDULE_FIELDS = frozenset(("morning_time", "evening_time", "schedule_enabled", "max_items"))
ITEM_FIELDS = frozenset(("saved", "read", "dismissed", "feedback"))
ENTITY_FIELDS = {"settings": PREFERENCE_FIELDS | SCHEDULE_FIELDS,
                 "source": frozenset(("enabled",)), "item": ITEM_FIELDS}
ACTION_FIELDS = {"update_preferences": PREFERENCE_FIELDS, "update_schedule": SCHEDULE_FIELDS,
                 "set_source_enabled": ENTITY_FIELDS["source"], "set_item_state": ITEM_FIELDS}
ACTION_ENTITIES = {"update_preferences": "settings", "update_schedule": "settings",
                   "set_source_enabled": "source", "set_item_state": "item"}
_TABLES = {"settings": "settings", "source": "sources", "item": "items"}
_FEEDBACK = {"useful": "值得看", "less": "少推此类", "unreliable": "不可信", "": "无反馈"}
_SETTINGS_NAMES = {"profile": "阅读偏好", "blocked_terms": "屏蔽词", "blocked_authors": "屏蔽作者",
                   "prefer_english": "英语阅读优先", "prefer_stories": "小说与短文优先",
                   "morning_time": "早报时间", "evening_time": "晚报时间",
                   "schedule_enabled": "定时推送", "max_items": "每期条数"}


def _same(left, right):
    # bool is a subclass of int in Python; state types are part of the contract.
    return type(left) is type(right) and left == right


def _target_id(kind, value):
    if kind == "settings":
        if value not in (None, "", "1"):
            raise ValueError("这项设置不接受目标编号。")
        return "1"
    if not isinstance(value, str) or not value or len(value) > 200:
        raise ValueError("操作目标编号无效。")
    if kind == "source" and not re.fullmatch(r"[1-9][0-9]*", value):
        raise ValueError("信息源编号无效。")
    return value


def _validate_patch(kind, patch, allowed=None):
    allowed = ENTITY_FIELDS[kind] if allowed is None else allowed
    if not isinstance(patch, dict) or not patch or set(patch) - allowed:
        raise ValueError("这项操作包含不允许修改的字段。")
    for key, value in patch.items():
        if key == "profile":
            if not isinstance(value, str) or len(value) > 5000:
                raise ValueError("阅读偏好需为不超过 5000 字的文本。")
        elif key in ("blocked_terms", "blocked_authors"):
            if (not isinstance(value, list) or len(value) > 100
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 120 for v in value)):
                raise ValueError("屏蔽规则需为文本列表，最多 100 项，每项 1—120 字。")
        elif key in ("morning_time", "evening_time"):
            if not isinstance(value, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
                raise ValueError("推送时间必须为 HH:MM。")
        elif key == "max_items":
            if type(value) is not int or not 3 <= value <= 20:
                raise ValueError("每期条数应为 3—20 的整数。")
        elif key == "feedback":
            if not isinstance(value, str) or value not in _FEEDBACK:
                raise ValueError("阅读反馈类型无效。")
        elif type(value) is not bool:
            raise ValueError("启用、收藏、已读和删除状态必须为布尔值。")
    return deepcopy(patch)


def _field(data, kind, key):
    if key in data:
        if kind == "item" and data[key] is None:
            return "" if key == "feedback" else False
        return data[key]
    if kind == "settings":
        return deepcopy(DEFAULT_SETTINGS[key])
    return "" if key == "feedback" else kind == "source"


def _check_merged_settings(data):
    merged = deepcopy(DEFAULT_SETTINGS)
    merged.update(data)
    _validate_patch("settings", {key: merged[key] for key in ENTITY_FIELDS["settings"]})
    if merged["morning_time"] >= merged["evening_time"]:
        raise ValueError("早报时间应早于晚报时间，这次修改未保存。")


def _read(db, kind, id_):
    row = db.execute("SELECT data FROM " + _TABLES[kind] + " WHERE id=?", (id_,)).fetchone()
    if not row:
        raise ValueError({"settings": "阅读设置不存在。", "source": "这个信息源已被移除。",
                          "item": "这篇简报已不存在。"}[kind])
    data = json.loads(row[0])
    if not isinstance(data, dict):
        raise ValueError("本地记录格式异常，操作未执行。")
    if kind == "source" and data.get("kind") not in SOURCE_KINDS:
        raise ValueError("这个信息源已停用。")
    return data


def _short(value, limit=650):
    text = "、".join(value) if isinstance(value, list) else str(value)
    return text if len(text) <= limit else text[:limit] + "…（完整内容见设置）"


def _describe(kind, data, before, after, undo=False):
    prefix = "已撤销；" if undo else ""
    messages = []
    for key, value in after.items():
        if kind == "settings":
            old = before[key]
            if type(value) is bool:
                old, value = ("开启" if old else "关闭"), ("开启" if value else "关闭")
            elif key in ("blocked_terms", "blocked_authors"):
                old, value = (_short(old) or "无"), (_short(value) or "无")
            messages.append(prefix + _SETTINGS_NAMES[key] + "：" + _short(old) + " → " + _short(value))
        elif kind == "source":
            name = str(data.get("name") or "这个信息源")[:120]
            messages.append(prefix + "信息源「" + name + "」已" + ("启用。" if value else "暂停。"))
        else:
            title = str(data.get("title") or "这篇简报")[:120]
            description = {"saved": "已收藏" if value else "已取消收藏",
                           "read": "已标为已读" if value else "已标为未读",
                           "dismissed": "已从简报移除" if value else "已恢复到简报",
                           "feedback": "反馈已设为「" + _FEEDBACK.get(value, "") + "」"}[key]
            messages.append(prefix + "「" + title + "」" + description + "。")
    return messages


class AssistantActionExecutor:
    def __init__(self, store):
        self.store = store

    def _snapshot(self, context, kind, id_, fields):
        if kind == "settings":
            data = context.get("settings")
            if not isinstance(data, dict) or any(key not in data for key in fields):
                raise ValueError("本次对话缺少设置快照，请重新发送。")
        else:
            rows = context.get("sources" if kind == "source" else "items", [])
            if not isinstance(rows, list):
                raise ValueError("本次对话的目标快照无效。")
            candidates = [row for row in rows if isinstance(row, dict) and str(row.get("id")) == id_]
            selected = context.get("selected_article")
            if kind == "item" and isinstance(selected, dict) and str(selected.get("id")) == id_:
                candidates.append(selected)
            if not candidates:
                raise ValueError("这项操作的目标不在本次对话中，请先选中或查找它。")
            data = candidates[0]
            if any(any(not _same(_field(data, kind, key), _field(other, kind, key)) for key in fields)
                   for other in candidates[1:]):
                raise ValueError("本次对话中的目标状态不一致，请重新发送。")
        return {key: deepcopy(_field(data, kind, key)) for key in fields}

    def apply(self, actions, context):
        if not isinstance(actions, list) or not isinstance(context, dict):
            raise ValueError("助手操作格式无效。")
        if not actions:
            return {"messages": [], "undo": None}
        grouped = {}
        for action in actions:
            if (not isinstance(action, dict) or set(action) - {"type", "target_id", "changes"}
                    or not isinstance(action.get("type"), str) or action["type"] not in ACTION_FIELDS):
                raise ValueError("助手返回了不支持的操作，未执行任何修改。")
            action_type = action["type"]
            kind = ACTION_ENTITIES[action_type]
            if kind == "settings" and action.get("target_id") not in (None, ""):
                raise ValueError("设置操作不能指定其他目标。")
            id_ = _target_id(kind, action.get("target_id"))
            patch = _validate_patch(kind, action.get("changes"), ACTION_FIELDS[action_type])
            grouped.setdefault((kind, id_), {}).update(patch)
        plans = [{"kind": kind, "id": id_, "after": patch,
                  "before": self._snapshot(context, kind, id_, patch)}
                 for (kind, id_), patch in grouped.items()]
        try:
            return self._commit(plans, undo=False)
        except sqlite3.Error:
            raise ValueError("本地保存未完成，本次操作未生效，请稍后重试。") from None

    def undo(self, token):
        if (not isinstance(token, dict) or set(token) != {"version", "entities"}
                or type(token.get("version")) is not int or token["version"] != 1
                or not isinstance(token.get("entities"), list) or not token["entities"]):
            raise ValueError("没有可撤销的有效操作。")
        plans, seen = [], set()
        for entity in token["entities"]:
            if (not isinstance(entity, dict) or set(entity) != {"kind", "id", "before", "after"}
                    or not isinstance(entity.get("kind"), str) or entity["kind"] not in ENTITY_FIELDS):
                raise ValueError("撤销记录格式无效。")
            kind = entity["kind"]
            id_ = _target_id(kind, entity["id"])
            if (kind, id_) in seen:
                raise ValueError("撤销记录包含重复目标。")
            seen.add((kind, id_))
            before, after = _validate_patch(kind, entity["before"]), _validate_patch(kind, entity["after"])
            if set(before) != set(after):
                raise ValueError("撤销记录字段不一致。")
            plans.append({"kind": kind, "id": id_, "before": after, "after": before})
        try:
            return self._commit(plans, undo=True)
        except sqlite3.Error:
            raise ValueError("本地保存未完成，本次撤销未生效，请稍后重试。") from None

    def _commit(self, plans, undo):
        changed, messages = [], []
        with self.store._db() as db:
            db.execute("BEGIN IMMEDIATE")
            updates = []
            for plan in plans:
                kind, id_ = plan["kind"], plan["id"]
                current = _read(db, kind, id_)
                if any(not _same(_field(current, kind, key), value) for key, value in plan["before"].items()):
                    raise ValueError("相关设置或内容已在别处修改，本次" + ("撤销" if undo else "操作") + "未执行；请查看当前状态后重试。")
                after = {key: value for key, value in plan["after"].items()
                         if not _same(_field(current, kind, key), value)}
                if not after:
                    continue
                before = {key: deepcopy(_field(current, kind, key)) for key in after}
                updated = deepcopy(current)
                updated.update(after)
                if kind == "settings":
                    _check_merged_settings(updated)
                updates.append((kind, id_, updated))
                changed.append({"kind": kind, "id": id_, "before": before, "after": deepcopy(after)})
                messages.extend(_describe(kind, current, before, after, undo))
            # Complete all CAS and validation before the first write; SQL errors
            # also roll back the whole batch through Store._db's transaction.
            for kind, id_, updated in updates:
                db.execute("UPDATE " + _TABLES[kind] + " SET data=? WHERE id=?",
                           (json.dumps(updated, ensure_ascii=False), id_))
        return {"messages": messages or ["当前已经是要求的状态，无需修改。"],
                "undo": {"version": 1, "entities": changed} if changed and not undo else None}
