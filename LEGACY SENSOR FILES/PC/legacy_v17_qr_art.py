"""High-DPI artwork with the REAL unmodified QR URL for Phone Sensor.

This is presentation only. The server, URL, QR data and pairing callbacks
remain exactly as they were in the user's working Patch L.
"""
from __future__ import annotations
import os
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QLabel


def branded_qr_label(url: str, folder: str, width: int = 630) -> QLabel:
    """Overlay a module-accurate QR over nearly the ENTIRE original black square.

    512×285 source: rounded QR aperture x=9..182, y=99..275. Draw in the
    172×172 square x=10..182, y=101..273. Preserve all other user's art.
    Render 2× device pixels and never blur QR modules; the source art is
    resampled from a separately shipped 2048×1140 HQ *upscale*.
    """
    import qrcode
    from qrcode.constants import ERROR_CORRECT_M
    if not isinstance(url,str) or not url.startswith(('https://','http://')):
        raise ValueError('Phone Sensor URL is not a valid HTTP(S) address')
    master=os.path.join(folder,'LegacySensor_WebApp_QR_Frame_HQ.png')
    if not os.path.isfile(master):master=os.path.join(folder,'LegacySensor_WebApp_QR_Frame.png')
    art=QPixmap(master)
    if art.isNull():raise FileNotFoundError('Phone Sensor artwork: '+master)
    width=max(400,int(width));height=round(width*285/512)
    pixel_ratio=2
    canvas=QPixmap(width*pixel_ratio,height*pixel_ratio)
    canvas.fill(Qt.transparent)
    scale=(width*pixel_ratio)/512.0
    painter=QPainter(canvas)
    painter.setRenderHint(QPainter.SmoothPixmapTransform,True)
    painter.drawPixmap(QRectF(0,0,width*pixel_ratio,height*pixel_ratio),art,QRectF(art.rect()))
    # Overlay QR on the artwork's dark blank window with the correct quiet
    # zone (4 QR modules). No extra 15-25px WHITE rectangle around the QR.
    x=round(10*scale);y=round(101*scale);side=round(172*scale)
    q=qrcode.QRCode(version=None,error_correction=ERROR_CORRECT_M,box_size=1,border=4)
    q.add_data(url);q.make(fit=True)
    matrix=q.get_matrix();n=len(matrix)
    if side/n < 3:
        painter.end();raise ValueError('QR URL too long for source artwork')
    # Light pink-lavender contrast is intentional; dark code stays scannable.
    aperture=QPainterPath();aperture.addRoundedRect(QRectF(x,y,side,side),round(5*scale),round(5*scale))
    painter.setRenderHint(QPainter.Antialiasing,True)
    painter.fillPath(aperture,QColor('#F7F0FF'))
    painter.setClipPath(aperture)
    painter.setRenderHint(QPainter.Antialiasing,False)
    painter.setPen(Qt.NoPen);painter.setBrush(QColor('#140B28'))
    # Distribute pixel roundoff across modules: fill entire available square
    # while keeping every QR cell at least three physical pixels across.
    for j,row in enumerate(matrix):
        top=y+(j*side)//n
        bottom=y+((j+1)*side)//n
        for i,v in enumerate(row):
            if v:
                left=x+(i*side)//n
                right=x+((i+1)*side)//n
                painter.drawRect(left,top,right-left,bottom-top)
    painter.setClipping(False)
    painter.end()
    canvas.setDevicePixelRatio(float(pixel_ratio))
    label=QLabel();label.setObjectName('PhoneBrandedQR')
    label.setAlignment(Qt.AlignCenter)
    label.setStyleSheet('background:transparent;border:0;')
    label.setFixedSize(width,height);label.setPixmap(canvas)
    label.setToolTip('Scan the live Phone Sensor QR code')
    return label
