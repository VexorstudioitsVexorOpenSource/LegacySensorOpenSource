"""Standalone synthetic MediaPipe Pose client for your own Legacy Sensor host."""
import argparse, json, math, ssl, time, urllib.request, urllib.error

# MediaPipe Pose 33-point order. World y follows MediaPipe: down is positive.
BASE=[(0,-.70,0),(-.04,-.72,0),(-.06,-.72,0),(-.08,-.71,0),(.04,-.72,0),(.06,-.72,0),(.08,-.71,0),(-.13,-.68,0),(.13,-.68,0),(-.04,-.64,-.08),(.04,-.64,-.08),(-.22,-.44,0),(.22,-.44,0),(-.36,-.17,0),(.36,-.17,0),(-.42,.06,0),(.42,.06,0),(-.44,.08,0),(.44,.08,0),(-.45,.10,0),(.45,.10,0),(-.41,.08,0),(.41,.08,0),(-.13,.02,0),(.13,.02,0),(-.14,.45,0),(.14,.45,0),(-.14,.89,0),(.14,.89,0),(-.14,.94,-.07),(.14,.94,-.07),(-.14,.96,-.14),(.14,.96,-.14)]

def call(host,route,data=None):
    url=f'https://{host}:8766{route}'
    body=None if data is None else json.dumps(data).encode()
    req=urllib.request.Request(url,data=body,headers={'Content-Type':'application/json'},method='POST' if body else 'GET')
    # Localhost only; the app uses a self-signed cert.
    ctx=ssl._create_unverified_context() if host in ('localhost','127.0.0.1') else ssl.create_default_context()
    with urllib.request.urlopen(req,timeout=5,context=ctx) as r: return json.load(r)

def make_pose(t,mode):
    beat=math.sin(t*3.5)
    points=[]
    for i,(x,y,z) in enumerate(BASE):
        if mode in ('dance','wave'):
            if i in (12,14,16,18,20,22):
                y-=.20+.20*math.sin(t*4);x+=.09*math.sin(t*2.5)
            if mode=='dance' and i in (11,13,15,17,19,21):
                y-=.16+.14*math.sin(t*4+math.pi)
            if mode=='dance': x+=.055*beat
        elif mode=='squat':
            if i not in (27,28,29,30,31,32): y+=.12*(1+math.sin(t*2.5))
        else: x+=.012*math.sin(t)
        points.append([round(x,4),round(y,4),round(z,4)])
    norm=[{'x':round(.5+p[0]*.65,4),'y':round(.45+p[1]*.45,4),'visibility':1,'presence':1} for p in points]
    return {'type':'pose','world':points,'norm':norm}

def main():
    ap=argparse.ArgumentParser(description='Legacy Sensor test dancer (P2)')
    ap.add_argument('--code',required=True,help='6-character party code')
    ap.add_argument('--nick',default='DiscoBot')
    ap.add_argument('--avatar',default='112.png',help='Existing WebApp avatar filename, e.g. 112.png')
    ap.add_argument('--motion',choices=['dance','wave','squat','idle'],default='dance')
    ap.add_argument('--seconds',type=int,default=120)
    ap.add_argument('--fps',type=int,default=15)
    ap.add_argument('--host',default='127.0.0.1')
    a=ap.parse_args()
    if not (1<=a.fps<=30 and a.seconds>0): ap.error('fps must be 1..30 and seconds positive')
    try:
        ping=call(a.host,'/status')
        print('Bridge online. Max players:',ping.get('max'))
        joined=call(a.host,'/join',{'nick':a.nick,'avatar':a.avatar,'flag':'🤖','code':a.code})
        if not joined.get('ok'): raise RuntimeError(joined.get('error','join failed'))
        slot=joined['slot']
        print(f"Joined as P{slot+1}: {a.nick} / {a.avatar}")
        if slot!=1:
            print('WARNING: expected P2! Connect your phone as P1 first. Stopping to avoid occupying the wrong slot.')
            return
        token=joined['token']; start=time.monotonic(); count=0
        while time.monotonic()-start<a.seconds:
            tick=time.monotonic(); packet=make_pose(tick-start,a.motion);packet['token']=token
            call(a.host,'/pose',packet);count+=1
            if count%a.fps==0: print(f'P2 dancing: {count} pose frames')
            time.sleep(max(0,1/a.fps-(time.monotonic()-tick)))
        print('Finished. P2 will time out automatically.')
    except (OSError,ValueError,RuntimeError,urllib.error.URLError) as exc:
        print('ERROR:',exc);raise SystemExit(1)
if __name__=='__main__': main()
