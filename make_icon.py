"""Generate the application icon as code-native vector painting."""
from pathlib import Path
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QPixmap, QColor, QPen, QFont
from PySide6.QtWidgets import QApplication

app = QApplication([])
out = Path(__file__).parent / "assets"
out.mkdir(exist_ok=True)
canvas = QPixmap(256, 256)
canvas.fill(Qt.GlobalColor.transparent)
p = QPainter(canvas)
p.setRenderHint(QPainter.RenderHint.Antialiasing)
p.setBrush(QColor("#713e32"))
p.setPen(Qt.PenStyle.NoPen)
p.drawRoundedRect(QRectF(5, 5, 246, 246), 12, 12)
p.setPen(QPen(QColor("#f5ebd1"), 16, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
p.drawLine(65, 80, 180, 80)
p.drawLine(65, 128, 151, 128)
p.drawLine(65, 176, 125, 176)
p.setPen(Qt.PenStyle.NoPen)
p.setBrush(QColor("#c0a16b"))
p.drawEllipse(160, 153, 36, 36)
p.end()
canvas.save(str(out / "zhigeng.ico"))
canvas.save(str(out / "zhigeng.png"))
