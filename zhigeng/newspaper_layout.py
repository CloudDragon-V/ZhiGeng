"""An ordered newspaper layout: one lead, paired columns, full-width sections.

Widgets remain direct layout children so reading order, accessibility order and
the existing feed's deletion/pagination behavior do not depend on visual columns.
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QSizePolicy, QSpacerItem, QWidgetItem


class NewspaperLayout(QLayout):
    def __init__(self, parent=None, *, column_gap=28, row_gap=24, breakpoint=800, editorial=False):
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self.column_gap = max(0, int(column_gap))
        self.breakpoint = max(1, int(breakpoint))
        self.editorial = bool(editorial)
        self.compact_height = None
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(max(0, int(row_gap)))

    def addItem(self, item):
        self._items.append(item)
        self.invalidate()

    def insertWidget(self, index, widget):
        self.addChildWidget(widget)
        self._items.insert(max(0, min(index, len(self._items))), QWidgetItem(widget))
        self.invalidate()

    def addStretch(self, stretch=0):
        # The feed uses a trailing stretch to leave breathing room below the last
        # article. It takes unused viewport height, never space within an article.
        self.addItem(QSpacerItem(0, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding))

    def addSpacing(self, size):
        self.addItem(QSpacerItem(0, max(0, int(size)), QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed))

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            item = self._items.pop(index)
            self.invalidate()
            return item
        return None

    def reorder_cards(self, ids):
        """Move an already loaded block of equal-height cards in one layout pass."""
        if not self.compact_height or len(ids) > len(self._items):
            return False
        block = self._items[:len(ids)]
        cards = {widget.property("articleId"): item for item in block if (widget := item.widget())}
        if cards.keys() != set(ids):
            return False
        self._items[:len(ids)] = [cards[i] for i in ids]
        self.invalidate()
        self.activate()
        return True

    def expandingDirections(self):
        return Qt.Orientation.Horizontal

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._arrange(QRect(0, 0, max(0, int(width)), 0), measure_only=True)

    def sizeHint(self):
        minimum = self.minimumSize()
        width = max(minimum.width(), self.breakpoint)
        return QSize(width, self.heightForWidth(width))

    def minimumSize(self):
        # Do not sum two column minima: the same articles must fit a single
        # column when the window is narrow. Height is governed by heightForWidth.
        result = QSize(0, 0)
        for item in self._items:
            result = result.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return result + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._arrange(rect, measure_only=False)

    @staticmethod
    def _height(item, width):
        if item.hasHeightForWidth():
            result = item.heightForWidth(max(1, width))
            if result >= 0:
                return max(item.minimumSize().height(), result)
        return max(item.minimumSize().height(), item.sizeHint().height(), 0)

    def _editorial_rows(self, wide):
        """A heading or new lead ends a row. Narrow windows stack every item."""
        first = True
        index = 0
        while index < len(self._items):
            item = self._items[index]
            widget = item.widget()
            index += 1
            if not wide or widget is None or widget.objectName() != "card":
                yield [item], "full"
                continue
            lead = widget.property("newspaperLead") or (first and not self.editorial)
            first = False
            if lead and not self.editorial:
                yield [item], "full"
                continue
            row = [item]
            for other in self._items[index:index + (2 if lead else 1)]:
                child = other.widget()
                if child is None or child.objectName() != "card" or child.property("newspaperLead"):
                    break
                row.append(other)
                index += 1
            yield row, ("feature" if len(row) > 1 else "full") if lead else "pair"

    def _arrange(self, rect, *, measure_only):
        margins = self.contentsMargins()
        width = max(1, rect.width() - margins.left() - margins.right())
        left = rect.x() + margins.left()
        y = rect.y() + margins.top()
        spacing = max(0, self.spacing())
        wide = width >= self.breakpoint
        if self.compact_height is not None:
            # Compact cards occupy exactly one fifth of the actual viewport.
            # Footer controls follow the cards and never consume a reading row.
            for item in self._items:
                widget = item.widget()
                if widget is None:
                    continue
                fixed = widget.property("articleId") and not widget.property("inlineExpanded")
                height = self.compact_height if fixed else self._height(item, width)
                if not measure_only:
                    item.setGeometry(QRect(left, y, width, height))
                y += height
            return y - rect.y() + margins.bottom()
        left_width = max(1, (width - self.column_gap) // 2)
        right_width = max(1, width - self.column_gap - left_width)
        had_content = False
        trailing_stretches = []
        for row, mode in self._editorial_rows(wide):
            # Zero-height flexible spacers should not create an extra row gap.
            spacer = row[0].spacerItem() if len(row) == 1 else None
            if spacer is not None:
                height = max(0, spacer.sizeHint().height())
                if not height:
                    trailing_stretches.append(row[0])
                elif not measure_only:
                    row[0].setGeometry(QRect(left, y, width, height))
                y += height
                continue
            if had_content:
                y += spacing
            if mode == "feature":
                lead_width = max(1, int((width - self.column_gap) * .60))
                brief_width = max(1, width - self.column_gap - lead_width)
                lead_height = self._height(row[0], lead_width)
                brief_heights = [self._height(item, brief_width) for item in row[1:]]
                if not measure_only:
                    row[0].setGeometry(QRect(left, y, lead_width, lead_height))
                    brief_y = y
                    for item, brief_height in zip(row[1:], brief_heights):
                        item.setGeometry(QRect(left + lead_width + self.column_gap, brief_y, brief_width, brief_height))
                        brief_y += brief_height + spacing
                y += max(lead_height, sum(brief_heights) + spacing * (len(brief_heights) - 1))
                had_content = True
                continue
            spans = mode == "full"
            widths = [width] if spans else [left_width, right_width]
            heights = [self._height(item, widths[index]) for index, item in enumerate(row)]
            row_height = max(heights, default=0)
            if not measure_only:
                for index, item in enumerate(row):
                    x = left if spans or index == 0 else left + left_width + self.column_gap
                    # Keep each article at its natural height. Longer neighbors
                    # determine the next row, while short pieces keep white space.
                    item.setGeometry(QRect(x, y, widths[index], heights[index]))
            y += row_height
            had_content = True
        height = y - rect.y() + margins.bottom()
        if not measure_only:
            extra = max(0, rect.height() - height)
            for item in trailing_stretches:
                item.setGeometry(QRect(left, y, width, extra))
        return height
