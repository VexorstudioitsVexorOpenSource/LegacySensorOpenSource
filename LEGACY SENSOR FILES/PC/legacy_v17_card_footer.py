"""Patch R — unobstructed Dancer Card typography.

No opaque label box. Raise nickname/alias clear of decorative frame bottoms.
Only painting; no profile reads/writes beyond the supplied mapping.
"""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetrics


def _fit(text, base, smallest, available, weight):
    font=QFont('Segoe UI', base, weight)
    for point_size in range(base, smallest-1, -1):
        font.setPointSize(point_size)
        if QFontMetrics(font).horizontalAdvance(text) <= available:
            return text,font
    return QFontMetrics(font).elidedText(text,Qt.ElideRight,available),font


def _shadow_text(painter, rect, value, font, color):
    painter.setFont(font)
    # Fine, translucent text shadow, NOT a background plate/rounded label.
    painter.setPen(QColor(16,6,43,210))
    for x,y in ((-1,0),(1,0),(0,1),(0,-1)):
        painter.drawText(rect.translated(x,y),Qt.AlignCenter|Qt.TextSingleLine,value)
    painter.setPen(QColor(color))
    painter.drawText(rect,Qt.AlignCenter|Qt.TextSingleLine,value)


def paint_card_footer(painter, profile):
    """Paint the nickname and alias on the 318×448 card, above footer ornaments."""
    nickname=' '.join(str(profile.get('nickname') or 'Legacy Dancer').split())
    alias=' '.join(str(profile.get('title') or 'Legacy Dancer!').split())
    name,nfont=_fit(nickname,18,12,262,QFont.Bold)
    title,tfont=_fit(alias,11,9,258,QFont.DemiBold)
    painter.save()
    _shadow_text(painter,QRectF(28,332,262,31),name,nfont,'#FFFFFF')
    _shadow_text(painter,QRectF(30,364,258,22),title,tfont,'#FFE8FB')
    painter.restore()
