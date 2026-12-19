"""Stable reading positions across rebuilding and reordering article widgets.

Bookmarks contain article IDs and pixel offsets, never references to widgets
that may be deleted by a render. The caller owns layout timing and cancellation
of deferred restores when the user scrolls or changes the browsing scope.
"""
from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QPoint


@dataclass(frozen=True)
class ArticleAnchor:
    article_id: str
    offset: int


@dataclass(frozen=True)
class ReadingPosition:
    position: int
    viewport_width: int
    anchors: tuple[ArticleAnchor, ...]
    preferred_id: str | None = None


def _cards(scroll, layout):
    contents = scroll.widget()
    if contents is None:
        return []
    cards = []
    for index in range(layout.count()):
        item = layout.itemAt(index)
        widget = item.widget() if item else None
        if widget is None:
            continue
        article_id = widget.property("articleId")
        if article_id is None or str(article_id) == "":
            continue
        top_left = widget.mapTo(contents, QPoint(0, 0))
        cards.append((str(article_id), top_left.y(), top_left.x(), max(1, widget.height()), index))
    return cards


def capture_position(scroll, layout, exclude_ids=(), preferred_id=None):
    """Remember nearby visible articles, excluding a card about to move away.

    A card covering the viewport's top edge is the best anchor, followed by
    other visible cards and the next articles below them. Earlier cards are
    retained only as final fallbacks if all following articles disappear.
    """
    position = scroll.verticalScrollBar().value()
    viewport = scroll.viewport()
    bottom = position + max(1, viewport.height())
    excluded = {str(value) for value in exclude_ids}
    cards = [card for card in _cards(scroll, layout) if card[0] not in excluded]

    def priority(card):
        _, top, left, height, index = card
        if top <= position < top + height:
            return (0, position - top, left, index)
        if top < bottom and top + height > position:
            return (1, top - position, left, index)
        if top >= bottom:
            return (2, top - position, left, index)
        return (3, position - (top + height), left, index)

    cards.sort(key=priority)
    if preferred_id is not None:
        # The article the reader actually opened owns the return position,
        # including when nearby cards change height during a background update.
        cards.sort(key=lambda card: card[0] != str(preferred_id))
    return ReadingPosition(
        position=position,
        viewport_width=viewport.width(),
        anchors=tuple(ArticleAnchor(article_id, top - position)
                      for article_id, top, _left, _height, _index in cards),
        preferred_id=str(preferred_id) if preferred_id is not None else None,
    )


def restore_position(scroll, layout, bookmark):
    """Synchronously restore after the new layout has acquired its geometry.

    If an anchor was removed, the next original neighbor takes its place. A
    bookmark at the beginning always stays at the beginning. Qt clamps the
    resulting position to the new scrollbar range when content becomes shorter.
    Returns the actual scrollbar value for callers that track pending restores.
    """
    bar = scroll.verticalScrollBar()
    if bookmark is None:
        return bar.value()
    target = bookmark.position
    if target <= 0 and bookmark.preferred_id is None:
        bar.setValue(0)
        return bar.value()
    current = {article_id: (top, height)
               for article_id, top, _left, height, _index in _cards(scroll, layout)}
    for anchor in bookmark.anchors:
        if anchor.article_id not in current:
            continue
        top, height = current[anchor.article_id]
        offset = anchor.offset
        if offset <= -height:
            # A wider column or a shorter summary can shrink the anchored card.
            # Keep a visible part of it instead of scrolling past its new end.
            offset = -max(0, height - min(40, scroll.viewport().height()))
        target = top - offset
        break
    bar.setValue(target)
    return bar.value()
