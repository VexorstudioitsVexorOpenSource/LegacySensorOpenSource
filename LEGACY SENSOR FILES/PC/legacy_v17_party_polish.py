"""Party Master visual polish — Qt-only, no bot/phone/server behavior changes."""
from __future__ import annotations
import math

PARTY_QSS = r"""
QFrame#PartyDialog {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #281044,stop:.60 #36165C,stop:1 #28144C);border:2px solid #BD67ED;border-radius:28px;}
QLabel#PartyTitle {color:#FFF6FF;font-family:"Bahnschrift","Segoe UI Semibold";font-size:26px;font-weight:900;}
QLabel#PartyBeta {color:#FFB3E8;font-weight:900;}
QLabel#PartyCopy {color:#F5E7FE;font-size:12px;}
QLabel#PartySmall {color:#DCC7F4;font-size:11px;}
QLabel#PartyError {color:#FFD08E;font-weight:800;}
QFrame#PartyCard {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(69,34,126,248),stop:1 rgba(43,21,94,247));border:1px solid rgba(221,150,255,184);border-radius:23px;}
QLabel#PartyCardTitle {color:#FFF6FF;font-family:"Bahnschrift","Segoe UI Semibold";font-size:17px;font-weight:900;}
QLabel#PartyCode {color:#FF83CD;font-family:"Bahnschrift","Segoe UI";font-size:34px;font-weight:900;}
QLabel#PartySlot {color:#DDB7F8;font-size:10px;font-weight:900;}
QLabel#PartyNick {color:#FFFFFF;font-size:13px;font-weight:800;}
QFrame#PartyRow {background:rgba(93,55,146,188);border:1px solid rgba(205,164,243,85);border-radius:14px;}
QLabel#PartySteps {background:rgba(81,49,138,182);color:#F7E6FF;border-radius:13px;padding:10px;}
QPushButton#PartyPrimary {color:white;font-family:"Segoe UI Semibold";font-size:14px;font-weight:900;
 background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FC4EAB,stop:1 #B345E6);border:1px solid #FFB2EA;border-radius:15px;min-height:41px;padding:0 17px;}
QPushButton#PartyPrimary:hover {background:#EE3FA8;}
QPushButton#PartyPrimary:disabled {background:#735477;color:#CEBDD3;border-color:#735477;}
QPushButton#PartySecondary {background:rgba(90,51,151,202);color:white;font-weight:800;border:1px solid #B483E5;border-radius:15px;min-height:41px;}
QPushButton#PartySecondary:hover {background:#8749B8;}
QPushButton#PartySmallBtn {background:rgba(112,64,165,198);color:#FFECFF;border:1px solid rgba(222,175,255,170);border-radius:11px;min-height:27px;font-size:12px;font-weight:800;}
QPushButton#PartySmallBtn:hover {background:#944FC0;}
QPushButton#PartyToggle {background:#40266F;color:white;border:1px solid #9868BE;border-radius:11px;}
QPushButton#PartyToggle:checked {background:#C74DBB;color:white;}
QLineEdit#PartyInput {background:#4D337C;color:white;border:1px solid #B97BE1;border-radius:12px;}
QScrollBar:vertical {background:rgba(77,34,120,30);width:8px;border:0;}
QScrollBar::handle:vertical {background:#AC6AD1;border-radius:4px;min-height:30px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
"""


def polish_party_dialog(dialog):
    """Append stylesheet after construction. Existing signals, code and QR unchanged."""
    try:
        dialog.setStyleSheet(dialog.styleSheet() + '\n' + PARTY_QSS)
    except Exception as exc:
        print('[UI Patch O] Party style unavailable:',exc)
    try:
        from PySide6.QtWidgets import QWidget
        from PySide6.QtGui import QPainter, QColor, QPen, QLinearGradient, QBrush
        from PySide6.QtCore import Qt, QRectF
        class BotStage(QWidget):
            """Simple vector-only decoration in the previously blank bots panel."""
            def __init__(self,parent=None):
                super().__init__(parent)
                self.setMinimumHeight(95)
                self.setSizePolicy(dialog.sizePolicy())
            def paintEvent(self,event):
                p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
                w=self.width();h=self.height()
                if w<15 or h<15:p.end();return
                g=QLinearGradient(0,0,w,h)
                g.setColorAt(0,QColor(72,29,135,110));g.setColorAt(1,QColor(23,12,76,90))
                p.setPen(Qt.NoPen);p.setBrush(g);p.drawRoundedRect(QRectF(2,2,w-4,h-4),20,20)
                cy=h*.62;scale=min(w/480.,h/220.,1.0)
                for i,frac in enumerate((.27,.50,.73)):
                    x=w*frac;rr=25*scale*(1.12 if i==1 else .93)
                    p.setBrush(QColor('#65E3FF') if i==1 else QColor('#FF81D9'))
                    p.setPen(QPen(QColor('#F1D9FF'),2))
                    p.drawRoundedRect(QRectF(x-rr,cy-rr*1.15,2*rr,1.7*rr),rr*.4,rr*.4)
                    p.setPen(Qt.NoPen);p.setBrush(QColor('#23134C'))
                    p.drawEllipse(QRectF(x-rr*.46,cy-rr*.70,rr*.30,rr*.34))
                    p.drawEllipse(QRectF(x+rr*.16,cy-rr*.70,rr*.30,rr*.34))
                    p.setPen(QPen(QColor('#362254'),2.3))
                    p.drawArc(QRectF(x-rr*.35,cy-rr*.52,rr*.7,rr*.64),220*16,100*16)
                    p.setPen(QPen(QColor('#B5A4FF'),3*scale,Qt.SolidLine,Qt.RoundCap))
                    arm=math.sin(i*1.9)*rr*.7
                    p.drawLine(int(x-rr*.85),int(cy+rr*.2),int(x-rr*1.45),int(cy-rr*.35-arm))
                    p.drawLine(int(x+rr*.85),int(cy+rr*.2),int(x+rr*1.45),int(cy-rr*.35+arm))
                    p.drawLine(int(x-rr*.35),int(cy+rr*.5),int(x-rr*.5),int(cy+rr*1.25))
                    p.drawLine(int(x+rr*.35),int(cy+rr*.5),int(x+rr*.5),int(cy+rr*1.25))
                p.setPen(Qt.NoPen);p.setBrush(QColor(230,135,255,100))
                p.drawEllipse(QRectF(w*.19,h*.82,w*.64,h*.07))
                p.end()
        note=getattr(dialog,'bot_note',None)
        if note is not None and note.parentWidget() is not None:
            parent=note.parentWidget()
            layout=parent.layout()
            if layout and parent.findChild(QWidget,'LSOPartyBotStage') is None:
                art=BotStage(parent);art.setObjectName('LSOPartyBotStage')
                layout.insertWidget(max(0,layout.count()-1),art,1)
    except Exception as exc:
        print('[UI Patch O] Optional bot stage unavailable:',exc)
