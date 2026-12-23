"""Full-bleed border compositing on existing 318x448 player-card canvas."""
from PySide6.QtCore import QRectF


def draw_full_bleed_border(catalog, painter, path, canvas):
    """Fill every side of the dancer card without cropping the border PNG.

    Alpha channel remains intact. This is cosmetic and never changes unlocks.
    """
    if not path:
        return
    pm = catalog.image(path, (760, 1100))
    if pm.isNull():
        return
    painter.drawPixmap(QRectF(canvas), pm, QRectF(pm.rect()))
