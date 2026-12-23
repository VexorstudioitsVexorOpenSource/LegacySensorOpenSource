"""Legacy Sensor 1.7 — original, sound-free Qt cosmetic FX renderer (Patch M).

23 DISTINCT Qt/QPainter looks inspired by the supplied FX names, not a port
of proprietary Unity particle systems. Input is the existing `fx:VVFX_*` key.
Only selected cards animate (the caller owns the visible-widget timer), while
gallery thumbnails call render_fx(..., thumbnail=True) and remain static.

No audio, file IO, network access, WebEngine or sensors. QPainter state is
always restored, so effects cannot corrupt the underlying card artwork.
"""
from __future__ import annotations
import math
from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QPen, QBrush, QPainter, QPainterPath, QRadialGradient, QLinearGradient

TWO_PI=2*math.pi
COLORS=('#FF6FB5','#D36BFF','#61DFFF','#FFDA78','#92FFCA','#FF826C')


def frac(x): return x-math.floor(x)
def rnd(seed): return frac(math.sin(seed*127.1 + 11.7)*43758.5453)
def color(h, alpha=255):
    c=QColor(h);c.setAlpha(max(0,min(255,int(alpha))));return c

def line(p,x1,y1,x2,y2,h='#fff',a=210,width=2):
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(color(h,a),width,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    p.drawLine(QPointF(x1,y1),QPointF(x2,y2))

def glow(p,x,y,r,h,a=95):
    if r<=0:return
    g=QRadialGradient(QPointF(x,y),r)
    g.setColorAt(0,color(h,a));g.setColorAt(.30,color(h,int(a*.46)))
    g.setColorAt(1,color(h,0))
    p.setPen(Qt.NoPen);p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(x,y),r,r)

def dot(p,x,y,r,h,a=210):
    p.setPen(Qt.NoPen);p.setBrush(color(h,a))
    p.drawEllipse(QPointF(x,y),max(.4,r),max(.4,r))

def star(p,x,y,r,h='#fff',a=220,points=4):
    path=QPainterPath()
    for i in range(2*points):
        angle=-math.pi/2+i*math.pi/points
        radius=r if i%2==0 else r*.23
        xx=x+radius*math.cos(angle);yy=y+radius*math.sin(angle)
        if i==0:path.moveTo(xx,yy)
        else:path.lineTo(xx,yy)
    path.closeSubpath();p.setPen(Qt.NoPen);p.setBrush(color(h,a));p.drawPath(path)

def heart(p,x,y,r,h,a=230,rotation=0):
    p.save();p.translate(x,y);p.rotate(rotation)
    path=QPainterPath();path.moveTo(0,.88*r)
    path.cubicTo(-1.75*r,-.05*r,-1.1*r,-1.0*r,0,-.38*r)
    path.cubicTo(1.1*r,-1.0*r,1.75*r,-.05*r,0,.88*r)
    p.setPen(Qt.NoPen);p.setBrush(color(h,a));p.drawPath(path)
    p.restore()

def leaf(p,x,y,r,h,angle=0,a=210):
    p.save();p.translate(x,y);p.rotate(angle)
    path=QPainterPath();path.moveTo(0,0)
    path.cubicTo(-r*.65,-r*.2,-r*.9,-r*1.3,0,-r*2)
    path.cubicTo(r*.85,-r*1.3,r*.7,-r*.3,0,0)
    p.setPen(Qt.NoPen);p.setBrush(color(h,a));p.drawPath(path)
    line(p,0,0,0,-r*1.65,'#FFE6F7',a//2,.75)
    p.restore()

def butterfly(p,x,y,r,phase,h='#FF8EF1',a=220):
    wing=max(.42,abs(math.cos(phase)))
    p.save();p.translate(x,y)
    p.setPen(QPen(color('#FFE9FC',a//2),.8))
    for side in (-1,1):
        for yy,rx,ry in ((-r*.63,r*1.15,r*.89),(r*.37,r*.78,r*.57)):
            p.setBrush(color(h,a if yy<0 else int(a*.8)))
            p.drawEllipse(QRectF(side*wing*r*.22+(0 if side>0 else -rx*wing),yy-r*.12,rx*wing,ry))
    line(p,0,-r*.82,0,r*.87,'#FFE1F7',a,1.6)
    line(p,-1,-r*.65,-r*.4,-r*1.25,'#FFE1F7',a//2,.8)
    line(p,1,-r*.65,r*.4,-r*1.25,'#FFE1F7',a//2,.8)
    p.restore()

def flower(p,x,y,r,h,phase=0,a=230):
    p.save();p.translate(x,y);p.rotate(phase)
    for j in range(6):
        p.save();p.rotate(j*60)
        p.setPen(Qt.NoPen);p.setBrush(color(h,a))
        p.drawEllipse(QRectF(-r*.42,-r*1.6,r*.84,r*1.28));p.restore()
    dot(p,0,0,r*.41,'#FFF5B4',a)
    p.restore()

def snowflake(p,x,y,r,h,a=205,phase=0):
    for k in range(6):
        ang=phase+k*math.pi/3;ux,uy=math.cos(ang),math.sin(ang)
        line(p,x,y,x+ux*r,y+uy*r,h,a,1.25)
        for j in (.48,.76):
            bx,by=x+ux*r*j,y+uy*r*j
            for d in (-1,1):
                th=ang + d*.65
                line(p,bx,by,bx-math.cos(th)*r*.19,by-math.sin(th)*r*.19,h,a*.8,1)

def arc(p,x,y,rx,ry,start,span,h,a=220,width=2):
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(color(h,a),width,Qt.SolidLine,Qt.RoundCap))
    p.drawArc(QRectF(x-rx,y-ry,2*rx,2*ry),int(start*16),int(span*16))

def polyline(p,pts,h='#FFF',a=210,width=2):
    for k in range(len(pts)-1):line(p,*pts[k],*pts[k+1],h,a,width)

def pct(t,period):return (t%period)/period

def _fireworks(p,t,thumb):
    # Large staggered rockets: ascend, open, bloom, gravity, glitter, fade.
    locations=[(61,119,'#FF63D2',0),(253,104,'#FFDE64',1.15),
               (67,301,'#74DDFF',2.4),(250,306,'#C49BFF',3.65),
               (146,49,'#85FFBA',4.8),(170,245,'#FF8E75',5.85)]
    loop=7.35
    for idx,(cx,cy,h,offset) in enumerate(locations):
        age=(t-offset)%loop
        if thumb:age=.80+idx*.12
        if age<.48:
            u=age/.48;from_y=408 if cy>200 else 275
            yy=from_y+(cy-from_y)*(u*u*(3-2*u))
            glow(p,cx,yy,12,h,110)
            line(p,cx,yy+29,cx,yy,h,180*u,2.8)
            dot(p,cx,yy,3,'#FFF9E9',245)
            continue
        burst=(age-.48)/1.80
        if burst>1:continue
        fade=(1-burst)**1.35
        radius=(8+70*min(1,burst*2.1))*(.79 if idx>=4 else 1.0)
        glow(p,cx,cy,25+radius*.7,h,88*fade)
        for j in range(29):
            theta=TWO_PI*j/29+idx*.37
            variation=.75+.27*rnd(100*idx+j)
            d=radius*variation
            ux,uy=math.cos(theta),math.sin(theta)
            drop=burst*burst*26
            ex,ey=cx+ux*d,cy+uy*d+drop
            sx,sy=cx+ux*d*.66,cy+uy*d*.65+drop*.68
            line(p,sx,sy,ex,ey,h,190*fade,1.9 if j%3 else 2.55)
            if j%2==0:dot(p,ex,ey,1.8 if j%3 else 2.5,'#FFF9DE',225*fade)
        flash=max(0,1-burst*8)
        glow(p,cx,cy,29,h,145*flash)
        star(p,cx,cy,9+5*flash,'#FFFAEA',255*flash)
        # Smaller trailing sparks peel off and wink out.
        for j in range(10):
            th=(j*.63+idx);d=radius*(.65+.5*rnd(41*j+idx))
            dot(p,cx+math.cos(th)*d,cy+math.sin(th)*d+burst*burst*38,
                1.1+1.1*rnd(j*23+idx),h,140*fade)


def _distinct(p,key,t):
    # Painter coordinates match the card's 318 × 448 reference space.
    if key.endswith('Firework_Rare'):
        _fireworks(p,t,False);return
    if key.endswith('CelebrationSpotlight'):
        # Two theatrical moving spotlights and a softly lit stage floor.
        for i in range(2):
            sx=55+i*208;ex=158+95*math.sin(t*.45+i*2)
            g=QLinearGradient(sx,0,ex,375)
            g.setColorAt(0,color('#FFF6FF',135));g.setColorAt(1,color('#B66CFF',0))
            beam=QPainterPath();beam.moveTo(sx-8,-5);beam.lineTo(sx+8,-5)
            beam.lineTo(ex+102,385);beam.lineTo(ex-102,385);beam.closeSubpath()
            p.setPen(Qt.NoPen);p.fillPath(beam,QBrush(g))
            glow(p,ex,367,80,'#FF99EB',55)
            arc(p,ex,375,80,18,0,360,'#FFDAF6',140,2.6)
        return
    if key.endswith('BurningHearts_Rare'):
        for i in range(13):
            x=35+245*rnd(i+9);u=pct(t*.20+i*.147,1)
            y=443-u*510;r=6+5*rnd(i*7)
            a=220*(min(1,u*5))*(min(1,(1-u)*5))
            glow(p,x,y,18,'#FF6A58',42*a/255)
            heart(p,x+7*math.sin(t*1.4+i),y,r,'#FF568F',a)
            star(p,x+5,y+r*1.3,3,'#FFCC66',a*.8)
        return
    if key.endswith('Buterfly_Rare'):
        for i in range(9):
            x=30+250*rnd(i*11+2)+9*math.sin(t*.8+i)
            y=60+350*rnd(i*7+20)+17*math.cos(t*.55+i*.4)
            r=5+4*rnd(i*12);a=120+100*(.5+.5*math.sin(t*.8+i))
            glow(p,x,y,20,'#FF9EFF',36)
            butterfly(p,x,y,r,t*6+i*1.1,COLORS[i%3],a)
        return
    if key.endswith('FestiveConfetti') or key.endswith('AbstractCartoonShapes_Common'):
        cartoon='Abstract' in key
        for i in range(27 if not cartoon else 19):
            x=24+275*rnd(i*12+3);u=pct(t*(.16+.016*(i%4))+rnd(i*29),1)
            y=-35+u*525;a=180*(min(1,u*7))*(min(1,(1-u)*5))
            c=COLORS[i%6]
            p.save();p.translate(x+15*math.sin(t*1.4+i),y);p.rotate(t*86+i*46)
            if cartoon and i%3==0:
                p.setBrush(Qt.NoBrush);p.setPen(QPen(color(c,a),2));p.drawEllipse(QPointF(0,0),6,6)
            elif cartoon and i%4==1:
                star(p,0,0,8,c,a)
            else:
                p.setPen(Qt.NoPen);p.setBrush(color(c,a));p.drawRoundedRect(QRectF(-4,-3,8,6),1.4,1.4)
            p.restore()
        return
    if key.endswith('EDM_Legendary'):
        for i in range(13):
            x=17+i*24
            h=15+42*(.5+.5*math.sin(t*4.7+i*.92))
            rect=QRectF(x,431-h,12,h)
            g=QLinearGradient(x,431-h,x,431)
            g.setColorAt(0,color(COLORS[i%6],205));g.setColorAt(1,color('#7529D7',20))
            p.setPen(Qt.NoPen);p.setBrush(QBrush(g));p.drawRoundedRect(rect,3,3)
            glow(p,x+6,431-h,12,COLORS[i%6],50)
        for j in range(5):
            k=pct(t*.35+j*.2,1)
            x=320*k
            line(p,x,5,x-72,136,COLORS[j%6],135*(1-k),2.3)
        return
    if key.endswith('Flower_Common') or key.endswith('RosesAndThorns_Legendary'):
        rose='Roses' in key
        if rose:
            # Draw intertwined climbing vines with thorn dots.
            for s in (-1,1):
                pts=[(159+s*(110+12*math.sin(y*.045+t*.2)),y) for y in range(15,445,20)]
                polyline(p,pts,'#71CD8F',140,2)
                for y in range(55,435,64):
                    x=159+s*(110+12*math.sin(y*.045+t*.2))
                    leaf(p,x,y,7,'#8FD6AB',s*40,175)
        for i in range(13):
            x=18+285*rnd(i*19+20)
            u=pct(t*.10+i*.12,1);y=450-u*490
            fade=min(1,u*8,(1-u)*8)
            r=6+4*rnd(i*3);h='#FF6F95' if rose else COLORS[(i+3)%6]
            if (i%3)!=0:leaf(p,x+12*math.sin(u*9+i),y,r,h,20*math.sin(t+i),200*fade)
            else:flower(p,x,y,r,h,t*24+i*31,215*fade)
        return
    if key.endswith('Ghost_Common'):
        for i in range(8):
            x=24+270*rnd(i*3+9);y=40+390*rnd(i*5+17)+10*math.sin(t*.75+i)
            a=85+56*math.sin(t*.7+i);r=9+5*rnd(i*12)
            glow(p,x,y,r*3,'#A7B3FF',70)
            path=QPainterPath();path.moveTo(x-r,y+r)
            path.lineTo(x-r,y-r*.25)
            path.cubicTo(x-r,y-r*2,x+r,y-r*2,x+r,y-r*.25)
            path.lineTo(x+r,y+r)
            for j in range(3):path.lineTo(x+r-j*r*.66-r*.4,y+r*(.6 if j%2 else 1.05))
            path.closeSubpath();p.setPen(Qt.NoPen);p.setBrush(color('#DDD3FF',a));p.drawPath(path)
            dot(p,x-r*.35,y-r*.3,1.4,'#352264',a)
            dot(p,x+r*.35,y-r*.3,1.4,'#352264',a)
        return
    if key.endswith('Ice_Common'):
        for i in range(10):
            x=30+250*rnd(i*17);y=50+350*rnd(i*13)+6*math.sin(t*.6+i)
            glow(p,x,y,20,'#7DE9FF',44)
            snowflake(p,x,y,6+7*rnd(i+7),'#D5FAFF',175+.5*70*math.sin(t+i),phase=t*.07)
        for i in range(8):
            x=25+i*40
            polyline(p,[(x,-3),(x+10,12+rnd(i)*25),(x+22,-3)],'#A1E7FF',110,1.6)
        return
    if key.endswith('Lantern_Rare'):
        for i in range(8):
            x=36+243*rnd(i*15+1)
            u=pct(t*.075+rnd(i*6),1);y=450-u*520
            glow(p,x,y,28,'#FFD588',90)
            p.setPen(QPen(color('#FFDEAA',200),1.2));p.setBrush(color('#FFB15F',190))
            p.drawRoundedRect(QRectF(x-8,y-12,16,24),6,7)
            line(p,x-5,y-14,x+5,y-14,'#FFEDD1',200,1.5)
            line(p,x,y+13,x,y+20,'#FFE0A3',200,1.1)
        return
    if key.endswith('MagicLight_Legendary'):
        # Luminous gold ribbon tracing an infinity-like path across the card.
        for ribbon in range(3):
            pts=[]
            for j in range(34):
                v=j/33;y=48+v*340
                x=159+95*math.sin(v*2*math.pi*1.4+t*.38+ribbon*.29)
                pts.append((x,y))
            polyline(p,pts,'#FFCA70',88 if ribbon else 160,4.1 if ribbon==0 else 1.8)
        for i in range(15):
            y=28+398*rnd(i*15);x=159+95*math.sin((y-48)/340*2*math.pi*1.4+t*.38)
            glow(p,x,y,17,'#FFDDA4',54)
            star(p,x,y,4+3*rnd(i*4),'#FFF5CB',180+45*math.sin(t+i))
        return
    if key.endswith('Magic_Rare'):
        # Arcane orbit rings and constellated magical glyph strokes.
        cx,cy=157,225
        for i in range(3):
            rad=53+i*33
            arc(p,cx,cy,rad,rad, math.degrees(t*.26)+i*65,200+i*22,'#CDA6FF',130+i*20,2)
        for i in range(12):
            th=TWO_PI*i/12+t*.15;x=cx+103*math.cos(th);y=cy+103*math.sin(th)
            star(p,x,y,3.5,'#F2DDFF',175)
        glow(p,cx,cy,70,'#C669FF',46)
        return
    if key.endswith('Neon_Common'):
        for i in range(4):
            pulse=(t*.18+i*.22)%1
            rr=22+pulse*140
            a=220*(1-pulse)
            arc(p,159,214,rr,rr,20,320,COLORS[(i+2)%6],a,3.5)
            glow(p,159,214,35,'#67EFFF',24)
        for corner in ((12,15),(306,15),(12,429),(306,429)):
            x,y=corner
            line(p,x-10,y,x+10,y,'#55EAF9',150,3)
        return
    if key.endswith('Rainbow_Common'):
        for layer in range(6):
            arc(p,160,240,117-layer*7,137-layer*7,28+t*7,238,
                ('#FF6189','#FFB96D','#FFF078','#8FF2B0','#6DC9FF','#CC82FF')[layer],200,4.5)
        for i in range(8):
            x=60+200*rnd(i*8);y=45+370*rnd(i*4)
            star(p,x,y,4,COLORS[i%6],180)
        return
    if key.endswith('Pixelate_Rare'):
        for i in range(39):
            x=12+(i*37%295);y=12+(i*71%414)
            on=((t*1.8+i*.37)%3.2)<1.8
            if on:
                sz=3+4*(i%3);p.setPen(Qt.NoPen)
                p.setBrush(color(COLORS[i%6],115+70*rnd(i*7)))
                p.drawRect(QRectF(x,y,sz,sz))
        for j in range(3):
            y=(t*31+j*157)%448
            line(p,18,y,302,y,'#8BE6FF',48,1)
        return
    if key.endswith('Space_Common'):
        cx,cy=158,228
        glow(p,cx,cy,72,'#6F8CFF',49)
        dot(p,cx,cy,36,'#7B59C6',80)
        for i in range(4):arc(p,cx,cy,88+i*18,42+i*9,t*23+i*35,265,'#A8BDFF',130,1.5)
        for i in range(22):
            x=rnd(i*19)*318;y=rnd(i*13+6)*448
            star(p,x,y,2.8+3*rnd(i),'#D7DBFF',120+100*(.5+.5*math.sin(t+i)))
        return
    if key.endswith('Zodiac_Rare'):
        cx,cy=159,225
        for rad in (65,89,104):arc(p,cx,cy,rad,rad,t*8,360,'#CDAFFF',110,1.3)
        pts=[]
        for i in range(12):
            th=i*TWO_PI/12+t*.03;x=cx+90*math.sin(th);y=cy-90*math.cos(th)
            pts.append((x,y));star(p,x,y,4,'#FFD4E8',200)
        for i in range(12):
            if i%2==0:line(p,*pts[i],*pts[(i+5)%12],'#B3A8FF',57,1)
        glow(p,cx,cy,60,'#C6A0FF',40)
        return
    if key.endswith('DoveLaurel'):
        for s in (-1,1):
            # Laurel branches curling up both sides of the dancer.
            pts=[(159+s*(112+10*math.sin(y*.014)),y) for y in range(80,420,27)]
            polyline(p,pts,'#B9F9BC',115,1.4)
            for y in range(100,408,30):
                x=159+s*(112+10*math.sin(y*.014))
                leaf(p,x,y,6,'#C1F1CA',s*33,190)
        for x,y in ((71,81),(250,115)):
            # A dove in simplified white flight silhouette.
            polyline(p,[(x-20,y+2),(x-5,y-9),(x,y),(x+16,y-15),(x+11,y+5),(x,y+10),(x-14,y+7)],'#F5FFF7',200,2.2)
        return
    if key.endswith('Handdraw_Common'):
        # Animated pen-stroke scribbles and little hand-drawn stars.
        for i in range(8):
            x=35+250*rnd(i*4);y=60+340*rnd(i*8)
            rr=11+7*rnd(i+2)
            for k in range(4):
                arc(p,x,y,rr+k*1.7,rr*.63+k,20+50*k+t*8,96,'#FFC6FF',100+k*15,1.4)
            star(p,x+rr+7,y-rr,4,'#FFEDFA',145)
        return
    if key.endswith('Wildwest_Common'):
        # Copper dust gusts, horseshoe arcs and shooting-star trails.
        for i in range(17):
            x=(t*21+i*46)%340-15;y=20+410*rnd(i*7+3)
            glow(p,x,y,9,'#FFC079',37)
            dot(p,x,y,2.1,'#FFC47B',130)
        for i in range(4):
            x=40+245*rnd(i*9);y=85+310*rnd(i*8)
            arc(p,x,y,15,20,0,180,'#FFD296',200,3)
            star(p,x+18,y-25,6,'#FFD296',160)
        return
    if key.endswith('CoolTraveler'):
        # Wind streamlines, compass rose and drifting blue bubbles.
        for row in range(4):
            cy=80+row*88
            for j in range(3):
                x=(j*122+t*19+row*34)%370-20
                arc(p,x,cy,30,13,40,170,'#9ADFFF',135,2.4)
        for x,y in ((65,95),(261,340)):
            arc(p,x,y,20,20,0,360,'#86DDF7',180,1.8)
            star(p,x,y,12,'#DAFCFF',170,4)
        return
    # If upstream adds a new effect, never crash the UI.
    for i in range(14):
        x=20+280*rnd(i*3);y=30+380*rnd(i*9)
        star(p,x,y,3+2*rnd(i+10),COLORS[i%6],170)


def render_fx(p,effect,t=0.0,thumbnail=False):
    """Draw a named effect without touching the image, QR, audio or sensor.

    Coordinates are 318x448 for cards or 100x70 for static thumbnails.
    Animation is frame-driven by the existing card timer; no QTimer is created.
    """
    if not isinstance(effect,str) or not effect.startswith('fx:VVFX_'):return
    name=effect[len('fx:VVFX_'):]
    p.save()
    try:
        p.setRenderHint(QPainter.Antialiasing,True)
        if thumbnail:
            # Render the upper/central part of each scene into the static tile.
            # No timers or animations are created for gallery icons.
            p.scale(100/318,70/275)
            p.translate(0,-65)
            if name=='Firework_Rare':
                _fireworks(p,.98,True)
            else:
                _distinct(p,name,0.85)
        else:
            _distinct(p,name,float(t))
    finally:
        p.restore()
