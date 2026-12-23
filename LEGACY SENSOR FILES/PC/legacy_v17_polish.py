"""Patch T - limited visual refresh for unfinished Legacy Sensor sections.

Explicitly does NOT restyle Player Card, Locker Room, Challenges, Results,
WebApp pairing, Party Master, sensor/stream views, or games.
"""
from __future__ import annotations

# Page-specific colors only. Existing actions and widget geometry are preserved.
PAGE_CSS = r'''
QWidget#LP_Settings QFrame#Card,
QWidget#LP_Settings QFrame#SoftCard,
QWidget#LP_Camera QFrame#Card,
QWidget#LP_Tracking QFrame#Card,
QWidget#LP_PhotoBooth QFrame#Card,
QWidget#LP_GiftMachine QFrame#Card,
QWidget#LP_CollectionBook QFrame#Card {
 background:qlineargradient(x1:0,y1:0,x2:1,y2:1,
 stop:0 rgba(255,248,255,250),stop:0.62 rgba(240,228,253,246),
 stop:1 rgba(224,209,248,248));
 border:1px solid rgba(214,157,249,211); border-radius:26px;
}
QWidget#LP_Settings QLabel#CardTitle,
QWidget#LP_Camera QLabel#CardTitle,
QWidget#LP_Tracking QLabel#CardTitle,
QWidget#LP_PhotoBooth QLabel#CardTitle,
QWidget#LP_GiftMachine QLabel#CardTitle,
QWidget#LP_CollectionBook QLabel#CardTitle {
 color:#36165D;font-family:'Bahnschrift','Segoe UI Semibold','Segoe UI';
 font-weight:850;font-size:17px;
}
QWidget#LP_Settings QLabel#CardDesc,
QWidget#LP_Camera QLabel#CardDesc,
QWidget#LP_Tracking QLabel#CardDesc,
QWidget#LP_PhotoBooth QLabel#CardDesc,
QWidget#LP_GiftMachine QLabel#CardDesc,
QWidget#LP_CollectionBook QLabel#CardDesc {color:#604877;font-size:12px;}
QWidget#LP_Settings QPushButton#Action,
QWidget#LP_Camera QPushButton#Action,
QWidget#LP_Tracking QPushButton#Action,
QWidget#LP_PhotoBooth QPushButton#Action,
QWidget#LP_GiftMachine QPushButton#Action,
QWidget#LP_CollectionBook QPushButton#Action {
 color:white;font-weight:850;border:1px solid #FFB6EB;border-radius:14px;
 background:qlineargradient(x1:0,y1:0,x2:1,y2:0,
 stop:0 #FD489F,stop:1 #BA48E3);
}
QWidget#LP_Settings QPushButton#Secondary,
QWidget#LP_Camera QPushButton#Secondary,
QWidget#LP_Tracking QPushButton#Secondary,
QWidget#LP_PhotoBooth QPushButton#Secondary,
QWidget#LP_GiftMachine QPushButton#Secondary,
QWidget#LP_CollectionBook QPushButton#Secondary {
 background:rgba(252,245,255,245);color:#4A2776;
 border:1px solid #CAA2EB;border-radius:13px;font-weight:800;
}
QWidget#LP_Settings QPushButton#Secondary:hover,
QWidget#LP_Camera QPushButton#Secondary:hover,
QWidget#LP_Tracking QPushButton#Secondary:hover,
QWidget#LP_PhotoBooth QPushButton#Secondary:hover,
QWidget#LP_GiftMachine QPushButton#Secondary:hover,
QWidget#LP_CollectionBook QPushButton#Secondary:hover {
 background:#F9E6FF;border-color:#F59BEB;
}
QWidget#LP_Settings QComboBox,
QWidget#LP_Camera QComboBox,
QWidget#LP_PhotoBooth QComboBox {
 background:#FFF9FF;color:#301C47;border:1px solid #C5A0E2;
 border-radius:12px;padding:6px 10px;min-height:24px;
}
QWidget#LP_Settings QComboBox:hover,
QWidget#LP_Camera QComboBox:hover,
QWidget#LP_PhotoBooth QComboBox:hover {border-color:#DB7DF1;background:#FFFFFF;}
QWidget#LP_PhotoBooth QPushButton#PhotoTool {
 background:#FFF8FF;color:#512B82;border:1px solid #D9B2EE;
 border-radius:13px;padding:6px 9px;font-weight:800;
}
QWidget#LP_PhotoBooth QPushButton#PhotoTool:hover {background:#FDEBFF;border-color:#ED92E3;}
QWidget#LP_PhotoBooth QFrame#PhotoDrawer {
 background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FCF5FF,stop:1 #E5D5FA);
 border:1px solid #DBB0F4;border-radius:20px;
}
QWidget#LP_CollectionBook QPushButton#Preset,
QWidget#LP_Settings QPushButton#Preset {
 border:1px solid #D1A6F0;border-radius:15px;background:#FFFAFF;color:#4D2B6D;
 font-weight:850;
}
QWidget#LP_CollectionBook QPushButton#Preset[active="true"],
QWidget#LP_Settings QPushButton#Preset[active="true"] {
 background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FA4AA8,stop:1 #A64CE1);
 color:#FFFFFF;border-color:#FFB3DD;
}
'''

SECTIONS={
 "Settings":"LP_Settings", "Camera":"LP_Camera", "Tracking":"LP_Tracking",
 "Photo Booth":"LP_PhotoBooth", "Gift Machine":"LP_GiftMachine",
 "Collection Book":"LP_CollectionBook",
}

def apply_polish(host):
    for key, obj in SECTIONS.items():
        page=host.pages.get(key)
        if page is not None and page.objectName()!=obj:
            page.setObjectName(obj)
    if not getattr(host,"_legacy_t_page_theme_applied",False):
        host._legacy_t_page_theme_applied=True
        host.setStyleSheet(host.styleSheet()+"\n"+PAGE_CSS)
