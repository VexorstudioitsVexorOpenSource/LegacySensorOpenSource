#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stddef.h>
#include <string.h>

#include <stdio.h>
#include <stdarg.h>

static void LogFmt(const char* fmt, ...){
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    _vsnprintf_s(buf, sizeof(buf), _TRUNCATE, fmt, ap);
    va_end(ap);

    HANDLE h = CreateFileA(
        "Kinect10_debug_v2.log",
        FILE_APPEND_DATA,
        FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL,
        OPEN_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL
    );
    if(h != INVALID_HANDLE_VALUE){
        DWORD w = 0;
        WriteFile(h, buf, (DWORD)strlen(buf), &w, NULL);
        WriteFile(h, "\r\n", 2, &w, NULL);
        CloseHandle(h);
    }
}

typedef struct Vec4 { float x,y,z,w; } Vec4;
#pragma pack(push,4)
typedef struct FakeSkeletonData {
    uint32_t trackingState, trackingId, enrollmentIndex, userIndex;
    Vec4 position;
    Vec4 joints[20];
    uint32_t jointState[20];
    uint32_t qualityFlags;
} FakeSkeletonData;
typedef struct FakeSkeletonFrame {
    int64_t timestamp;
    uint32_t frameNumber, flags;
    Vec4 floorClipPlane, normalToGravity;
    FakeSkeletonData skeletons[6];
} FakeSkeletonFrame;
typedef struct SharedJoint { float x,y,z,confidence; } SharedJoint;
typedef struct SharedPose {
    uint32_t magic, version;
    volatile uint32_t seq;
    uint32_t tracked;
    uint64_t timestampMs;
    SharedJoint joints[20];
} SharedPose;
#pragma pack(pop)

static_assert(sizeof(FakeSkeletonData)==0x1B4,"bad skeleton");
static_assert(sizeof(FakeSkeletonFrame)==0xA68,"bad frame");
static_assert(sizeof(SharedPose)==344,"bad shared");

static const uint32_t MAGIC=0x3150444A;
static const wchar_t* MAPNAME=L"Local\\LegacyWebcamKinectPose";


struct FakeLockedRect {
    int Pitch;
    int size;
    BYTE* pBits;
};

// IMPORTANT for x64:
// NUI_IMAGE_FRAME contains a pointer, so pFrameTexture must be 8-byte aligned.
// The old x86-oriented #pragma pack(4) placed it at offset 20.
// On x64 the game expects it at offset 24.
struct FakeImageFrame {
    int64_t liTimeStamp;
    DWORD dwFrameNumber;
    DWORD eImageType;
    DWORD eResolution;
    void* pFrameTexture;
    DWORD dwFrameFlags;
    DWORD dwViewArea[3];
};

#if defined(_WIN64)
static_assert(offsetof(FakeImageFrame, pFrameTexture) == 24, "x64 pFrameTexture offset must be 24");
static_assert(sizeof(FakeImageFrame) == 48, "x64 FakeImageFrame size must be 48");
#else
static_assert(offsetof(FakeImageFrame, pFrameTexture) == 20, "x86 pFrameTexture offset must be 20");
static_assert(sizeof(FakeImageFrame) == 44, "x86 FakeImageFrame size must be 44");
#endif

struct FakeTexture {
    void** vtbl;
    volatile LONG refs;
    BYTE* bits;
    DWORD bytes;
    int pitch;
};
static void* g_texVt[8]={};

struct FakeStream {
    DWORD magic;
    DWORD imageType;
    DWORD resolution;
    DWORD flags;
    HANDLE eventHandle;
    FakeTexture tex;
    BYTE* buffer;
    DWORD bufferBytes;
    int width,height,bpp,pitch;
    volatile LONG frameNo;
};

struct FakeSensor {
    void** vtbl;
    volatile LONG refs;
    DWORD initFlags;
    HANDLE skeletonEvent;
    FakeStream streams[3];
};

static FakeSensor g_sensor={};
static void* g_vt[27]={};
static volatile LONG g_running=0,g_frame=0;
static HANDLE g_thread=NULL,g_map=NULL;
static SharedPose* g_view=NULL;

static const uint32_t IMAGE_MAGIC=0x31494D4A;
static const wchar_t* IMAGE_MAPNAME=L"Local\\LegacyWebcamKinectImage";
static const int IMAGE_W=640, IMAGE_H=480, MASK_W=320, MASK_H=240;
#pragma pack(push,4)
struct SharedImageHeader {
    uint32_t magic,version;
    volatile uint32_t seq;
    uint32_t tracked,width,height;
    uint64_t timestampMs;
};
#pragma pack(pop)
static const DWORD IMAGE_BGRA_BYTES=IMAGE_W*IMAGE_H*4;
static const DWORD IMAGE_MASK_BYTES=MASK_W*MASK_H;
static const DWORD IMAGE_MAP_BYTES=sizeof(SharedImageHeader)+IMAGE_BGRA_BYTES+IMAGE_MASK_BYTES;
static HANDLE g_imgMap=NULL;
static BYTE* g_imgView=NULL;

static void OpenImageMap(){
    if(g_imgView)return;
    g_imgMap=OpenFileMappingW(FILE_MAP_READ,FALSE,IMAGE_MAPNAME);
    if(!g_imgMap)return;
    g_imgView=(BYTE*)MapViewOfFile(g_imgMap,FILE_MAP_READ,0,0,IMAGE_MAP_BYTES);
    if(!g_imgView){
        CloseHandle(g_imgMap);g_imgMap=NULL;return;
    }
    SharedImageHeader*h=(SharedImageHeader*)g_imgView;
    if(h->magic!=IMAGE_MAGIC || h->version!=1 || h->width!=IMAGE_W || h->height!=IMAGE_H){
        UnmapViewOfFile(g_imgView);CloseHandle(g_imgMap);g_imgView=NULL;g_imgMap=NULL;
    }
}

static bool SnapshotImage(BYTE* bgraOut,BYTE* maskOut,bool*tracked){
    OpenImageMap(); if(!g_imgView)return false;
    SharedImageHeader*h=(SharedImageHeader*)g_imgView;
    BYTE*srcBGRA=g_imgView+sizeof(SharedImageHeader);
    BYTE*srcMask=srcBGRA+IMAGE_BGRA_BYTES;
    for(int i=0;i<3;i++){
        uint32_t s1=h->seq;if(s1&1){Sleep(0);continue;}
        MemoryBarrier();
        if(bgraOut)memcpy(bgraOut,srcBGRA,IMAGE_BGRA_BYTES);
        if(maskOut)memcpy(maskOut,srcMask,IMAGE_MASK_BYTES);
        if(tracked)*tracked=(h->tracked!=0);
        MemoryBarrier();
        uint32_t s2=h->seq;
        if(s1==s2 && !(s2&1) && h->magic==IMAGE_MAGIC)return true;
    }
    return false;
}

static DWORD WINAPI ThreadProc(LPVOID){
    while(InterlockedCompareExchange(&g_running,1,1)==1){
        Sleep(33); if(g_sensor.skeletonEvent) SetEvent(g_sensor.skeletonEvent); for(int i=0;i<3;i++) if(g_sensor.streams[i].magic==0x5354524D && g_sensor.streams[i].eventHandle) SetEvent(g_sensor.streams[i].eventHandle);
    }
    return 0;
}
static void StartThread(){
    if(InterlockedCompareExchange(&g_running,1,0)==0)
        g_thread=CreateThread(NULL,0,ThreadProc,NULL,0,NULL);
}
static void StopThread(){
    InterlockedExchange(&g_running,0);
    if(g_thread){WaitForSingleObject(g_thread,500);CloseHandle(g_thread);g_thread=NULL;}
}
static void OpenMap(){
    if(g_view) return;
    g_map=OpenFileMappingW(FILE_MAP_READ,FALSE,MAPNAME);
    if(!g_map) return;
    g_view=(SharedPose*)MapViewOfFile(g_map,FILE_MAP_READ,0,0,sizeof(SharedPose));
    if(!g_view || g_view->magic!=MAGIC || g_view->version!=1){
        if(g_view) UnmapViewOfFile(g_view);
        if(g_map) CloseHandle(g_map);
        g_view=NULL; g_map=NULL;
    }
}
static bool Snapshot(SharedPose* p){
    OpenMap(); if(!g_view) return false;
    for(int i=0;i<4;i++){
        uint32_t s1=g_view->seq; if(s1&1){Sleep(0);continue;}
        MemoryBarrier(); memcpy(p,g_view,sizeof(*p)); MemoryBarrier();
        uint32_t s2=g_view->seq;
        if(s1==s2 && !(s2&1) && p->magic==MAGIC && p->version==1) return true;
    }
    return false;
}
static Vec4 P(float x,float y,float z){Vec4 v={x,y,z,1.0f};return v;}


static LARGE_INTEGER g_qpcFreq = {};
static LARGE_INTEGER g_qpcStart = {};
static LONG g_qpcInit = 0;

static int64_t QpcElapsedMs(LARGE_INTEGER now){
    if(InterlockedCompareExchange(&g_qpcInit,1,0)==0){
        QueryPerformanceFrequency(&g_qpcFreq);
        g_qpcStart = now;
    }
    if(g_qpcFreq.QuadPart <= 0) return 0;
    const int64_t ticks = now.QuadPart - g_qpcStart.QuadPart;
    return (ticks * 1000LL) / g_qpcFreq.QuadPart;
}



static HRESULT __stdcall TexQI(FakeTexture*t,const void* iid,void**p){
    LogFmt("[TexQI] ENTER tex=%p iid=%p out=%p", t, iid, p);
    if(!p){ LogFmt("[TexQI] EXIT E_POINTER"); return E_POINTER; }
    *p=t;
    LONG r=InterlockedIncrement(&t->refs);
    LogFmt("[TexQI] EXIT S_OK out=%p refs=%ld", *p, r);
    return S_OK;
}
static ULONG __stdcall TexAddRef(FakeTexture*t){
    ULONG r=(ULONG)InterlockedIncrement(&t->refs);
    LogFmt("[TexAddRef] tex=%p refs=%lu", t, (unsigned long)r);
    return r;
}
static ULONG __stdcall TexRelease(FakeTexture*t){
    LONG n=InterlockedDecrement(&t->refs);
    if(n<1){ InterlockedExchange(&t->refs,1); n=1; }
    LogFmt("[TexRelease] tex=%p refs=%ld", t, n);
    return (ULONG)n;
}
static HRESULT __stdcall TexBufferLen(FakeTexture*t,UINT*len){
    LogFmt("[TexBufferLen] ENTER tex=%p out=%p", t, len);
    if(!len){ LogFmt("[TexBufferLen] EXIT E_POINTER"); return E_POINTER; }
    *len=t->bytes;
    LogFmt("[TexBufferLen] EXIT S_OK len=%u", *len);
    return S_OK;
}
static HRESULT __stdcall TexPitch(FakeTexture*t,UINT*p){
    LogFmt("[TexPitch] ENTER tex=%p out=%p", t, p);
    if(!p){ LogFmt("[TexPitch] EXIT E_POINTER"); return E_POINTER; }
    *p=(UINT)t->pitch;
    LogFmt("[TexPitch] EXIT S_OK pitch=%u", *p);
    return S_OK;
}
static HRESULT __stdcall TexLockRect(FakeTexture*t,UINT level,FakeLockedRect*r,void* rect,DWORD flags){
    LogFmt("[TexLockRect] ENTER tex=%p level=%u out=%p rect=%p flags=0x%08lX", t, level, r, rect, (unsigned long)flags);
    if(!r){ LogFmt("[TexLockRect] EXIT E_POINTER"); return E_POINTER; }
    r->Pitch=t->pitch;
    r->size=(int)t->bytes;
    r->pBits=t->bits;
    LogFmt("[TexLockRect] EXIT S_OK pitch=%d size=%d bits=%p", r->Pitch, r->size, r->pBits);
    return S_OK;
}
static HRESULT __stdcall TexGetLevelDesc(FakeTexture*t,UINT level,DWORD*desc){
    LogFmt("[TexGetLevelDesc] ENTER tex=%p level=%u desc=%p", t, level, desc);
    if(!desc){ LogFmt("[TexGetLevelDesc] EXIT E_POINTER"); return E_POINTER; }
    memset(desc,0,32);
    LogFmt("[TexGetLevelDesc] EXIT S_OK");
    return S_OK;
}
static HRESULT __stdcall TexUnlockRect(FakeTexture*t,UINT level){
    LogFmt("[TexUnlockRect] tex=%p level=%u -> S_OK", t, level);
    return S_OK;
}

static void SetupTextureVtable(){
    static LONG once=0;if(InterlockedCompareExchange(&once,1,0)!=0)return;
    g_texVt[0]=&TexQI;g_texVt[1]=&TexAddRef;g_texVt[2]=&TexRelease;
    g_texVt[3]=&TexBufferLen;g_texVt[4]=&TexPitch;g_texVt[5]=&TexLockRect;
    g_texVt[6]=&TexGetLevelDesc;g_texVt[7]=&TexUnlockRect;
}

static bool StreamFormat(DWORD type,DWORD res,int*w,int*h,int*bpp){
    // NUI_IMAGE_RESOLUTION: 1=320x240, 2=640x480.
    if(res==2){*w=640;*h=480;} else if(res==1){*w=320;*h=240;} else return false;
    // Color is 32-bit BGRA. Depth / depth+player-index are 16-bit packed pixels.
    *bpp=(type==1)?4:2;
    return true;
}
static FakeStream* FindStream(HANDLE h){
    for(int i=0;i<3;i++) if((HANDLE)&g_sensor.streams[i]==h && g_sensor.streams[i].magic==0x5354524D) return &g_sensor.streams[i];
    return NULL;
}
static FakeStream* AllocStream(){
    for(int i=0;i<3;i++) if(g_sensor.streams[i].magic!=0x5354524D) return &g_sensor.streams[i];
    return NULL;
}
static void FillFromWebcam(FakeStream*s){
    if(!s||!s->buffer)return;

    static BYTE* bgra=(BYTE*)VirtualAlloc(NULL,IMAGE_BGRA_BYTES,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    static BYTE* mask=(BYTE*)VirtualAlloc(NULL,IMAGE_MASK_BYTES,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    bool tracked=false;
    bool ok=(bgra&&mask&&SnapshotImage(bgra,mask,&tracked));

    if(s->imageType==1){
        if(ok){
            memcpy(s->buffer,bgra,IMAGE_BGRA_BYTES);
        }else{
            memset(s->buffer,0,s->bufferBytes);
        }
        return;
    }

    USHORT* px=(USHORT*)s->buffer;
    for(int y=0;y<MASK_H;y++){
        for(int x=0;x<MASK_W;x++){
            int i=y*MASK_W+x;
            bool player=ok && tracked && mask[i]>=64;
            unsigned depth=player?2200u:4000u;
            unsigned playerIndex=(s->imageType==0 && player)?1u:0u;
            px[i]=(USHORT)((depth<<3)|playerIndex);
        }
    }
}
static HRESULT __stdcall QI(FakeSensor* s,const void*,void**p){if(!p)return E_POINTER;*p=s;InterlockedIncrement(&s->refs);return S_OK;}
static ULONG __stdcall AddRef(FakeSensor*s){return InterlockedIncrement(&s->refs);}
static ULONG __stdcall Release(FakeSensor*s){LONG n=InterlockedDecrement(&s->refs);if(n<1){InterlockedExchange(&s->refs,1);n=1;}return n;}
static HRESULT __stdcall Init(FakeSensor*s,DWORD f){
    s->initFlags=f;
    LogFmt("[Init] flags=0x%08lX", (unsigned long)f);
    return S_OK;
}
static void __stdcall Shut(FakeSensor*){ LogFmt("[Shutdown]"); StopThread(); }
static HRESULT __stdcall EndEvt(FakeSensor*,HANDLE h,DWORD flags){
    LogFmt("[NuiSetFrameEndEvent] event=%p flags=0x%08lX", h, (unsigned long)flags);
    return S_OK;
}
static HRESULT __stdcall ImgOpen(
    FakeSensor*, DWORD imageType, DWORD resolution, DWORD imageFrameFlags,
    DWORD frameLimit, HANDLE nextFrameEvent, HANDLE* out)
{
    if(!out)return E_POINTER;
    *out=NULL;
    int w=0,h=0,bpp=0;
    if(!StreamFormat(imageType,resolution,&w,&h,&bpp)) return E_INVALIDARG;
    FakeStream*s=AllocStream(); if(!s)return E_FAIL;
    memset(s,0,sizeof(*s));
    s->magic=0x5354524D;s->imageType=imageType;s->resolution=resolution;s->flags=imageFrameFlags;
    s->eventHandle=nextFrameEvent;s->width=w;s->height=h;s->bpp=bpp;s->pitch=w*bpp;
    s->bufferBytes=s->pitch*h;s->buffer=(BYTE*)VirtualAlloc(NULL,s->bufferBytes,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!s->buffer){memset(s,0,sizeof(*s));return E_OUTOFMEMORY;}
    SetupTextureVtable();s->tex.vtbl=g_texVt;s->tex.refs=1;s->tex.bits=s->buffer;s->tex.bytes=s->bufferBytes;s->tex.pitch=s->pitch;
    FillFromWebcam(s);*out=(HANDLE)s;if(nextFrameEvent)SetEvent(nextFrameEvent);
    LogFmt("[OPEN OK] type=%lu res=%lu %dx%d bpp=%d handle=%p",(unsigned long)imageType,(unsigned long)resolution,w,h,bpp,*out);
    return S_OK;
}
static HRESULT __stdcall ImgSet(FakeSensor*,HANDLE stream,DWORD flags){
    FakeStream*s=FindStream(stream);if(!s)return E_INVALIDARG;s->flags=flags;return S_OK;
}
static HRESULT __stdcall ImgGet(FakeSensor*,HANDLE stream,DWORD*f){
    FakeStream*s=FindStream(stream);if(!s)return E_INVALIDARG;if(!f)return E_POINTER;*f=s->flags;return S_OK;
}
static HRESULT __stdcall ImgNext(FakeSensor*,HANDLE stream,DWORD wait,void* frame){
    LogFmt("[NuiImageStreamGetNextFrame] ENTER stream=%p wait=%lu frame=%p", stream, (unsigned long)wait, frame);
    FakeStream*s=FindStream(stream);if(!s){LogFmt("[NuiImageStreamGetNextFrame] EXIT E_INVALIDARG");return E_INVALIDARG;}if(!frame){LogFmt("[NuiImageStreamGetNextFrame] EXIT E_POINTER");return E_POINTER;}
    FillFromWebcam(s);
    FakeImageFrame*f=(FakeImageFrame*)frame;memset(f,0,sizeof(*f));
    LARGE_INTEGER q;QueryPerformanceCounter(&q);f->liTimeStamp=QpcElapsedMs(q);
    f->dwFrameNumber=(DWORD)InterlockedIncrement(&s->frameNo);f->eImageType=s->imageType;f->eResolution=s->resolution;
    f->pFrameTexture=&s->tex;f->dwFrameFlags=s->flags;
    if(s->eventHandle)ResetEvent(s->eventHandle);
    LogFmt("[NuiImageStreamGetNextFrame] EXIT S_OK frameNo=%lu texture=%p", (unsigned long)f->dwFrameNumber, f->pFrameTexture);
    return S_OK;
}
static HRESULT __stdcall ImgRel(FakeSensor*,HANDLE stream,void* frame){
    LogFmt("[NuiImageStreamReleaseFrame] ENTER stream=%p frame=%p", stream, frame);
    FakeStream*s=FindStream(stream);
    if(!s){ LogFmt("[NuiImageStreamReleaseFrame] EXIT E_INVALIDARG"); return E_INVALIDARG; }
    if(s->eventHandle)SetEvent(s->eventHandle);
    LogFmt("[NuiImageStreamReleaseFrame] EXIT S_OK");
    return S_OK;
}
static HRESULT __stdcall SkelOn(FakeSensor*s,HANDLE e,DWORD flags){
    LogFmt("[NuiSkeletonTrackingEnable] event=%p flags=0x%08lX",e,(unsigned long)flags);
    s->skeletonEvent=e;StartThread();if(e)SetEvent(e);return S_OK;
}
static HRESULT __stdcall SkelOff(FakeSensor*s){if(s->skeletonEvent)ResetEvent(s->skeletonEvent);s->skeletonEvent=NULL;StopThread();return S_OK;}
static HRESULT __stdcall Status(FakeSensor*){return S_OK;}
static void Setup(){
    static LONG once=0;if(InterlockedCompareExchange(&once,1,0)!=0)return;
    g_vt[0]=&QI;g_vt[1]=&AddRef;g_vt[2]=&Release;g_vt[3]=&Init;g_vt[4]=&Shut;
    g_vt[5]=&EndEvt;g_vt[6]=&ImgOpen;g_vt[7]=&ImgSet;g_vt[8]=&ImgGet;g_vt[9]=&ImgNext;g_vt[10]=&ImgRel;
    g_vt[0x40/4]=&SkelOn;g_vt[0x44/4]=&SkelOff;g_vt[0x68/4]=&Status;
    g_sensor.vtbl=g_vt;g_sensor.refs=1;
}
extern "C" HRESULT __stdcall NuiGetSensorCount(int*c){
    LogFmt("[NuiGetSensorCount] ENTER c=%p", c);
    Setup();
    if(!c){ LogFmt("[NuiGetSensorCount] EXIT E_POINTER"); return E_POINTER; }
    *c=1;
    LogFmt("[NuiGetSensorCount] EXIT S_OK count=1");
    return S_OK;
}
extern "C" HRESULT __stdcall NuiCreateSensorByIndex(int i,void**s){
    LogFmt("[NuiCreateSensorByIndex] ENTER i=%d out=%p", i, s);
    Setup();
    if(!s){ LogFmt("[NuiCreateSensorByIndex] EXIT E_POINTER"); return E_POINTER; }
    if(i){ *s=NULL; LogFmt("[NuiCreateSensorByIndex] EXIT E_INVALIDARG"); return E_INVALIDARG; }
    InterlockedIncrement(&g_sensor.refs);
    *s=&g_sensor;
    LogFmt("[NuiCreateSensorByIndex] EXIT S_OK sensor=%p", *s);
    return S_OK;
}
extern "C" HRESULT __stdcall NuiCreateSensorById(const wchar_t* id,void**s){
    LogFmt("[NuiCreateSensorById] ENTER id=%p out=%p", id, s);
    Setup();
    if(!s){ LogFmt("[NuiCreateSensorById] EXIT E_POINTER"); return E_POINTER; }
    InterlockedIncrement(&g_sensor.refs);
    *s=&g_sensor;
    LogFmt("[NuiCreateSensorById] EXIT S_OK sensor=%p", *s);
    return S_OK;
}
typedef void (__stdcall *CB)(HRESULT,const wchar_t*,const wchar_t*,void*);
extern "C" HRESULT __stdcall NuiSetDeviceStatusCallback(CB cb,void* user){
    LogFmt("[NuiSetDeviceStatusCallback] cb=%p user=%p -> S_OK", cb, user);
    return S_OK;
}
extern "C" HRESULT __stdcall NuiSkeletonGetNextFrame(DWORD timeout,FakeSkeletonFrame*f){
    static volatile LONG callNo=0;
    LONG n=InterlockedIncrement(&callNo);
    LogFmt("[NuiSkeletonGetNextFrame #%ld] ENTER timeout=%lu frame=%p", n, (unsigned long)timeout, f);
    if(!f){ LogFmt("[NuiSkeletonGetNextFrame #%ld] EXIT E_POINTER", n); return E_POINTER; }
    memset(f,0,sizeof(*f));
    LARGE_INTEGER q;QueryPerformanceCounter(&q);
    f->timestamp=QpcElapsedMs(q);
    f->frameNumber=InterlockedIncrement(&g_frame);
    f->floorClipPlane=P(0,1,0);f->floorClipPlane.w=0;
    f->normalToGravity=P(0,-1,0);f->normalToGravity.w=0;
    SharedPose p;
    bool snap=Snapshot(&p);
    LogFmt("[NuiSkeletonGetNextFrame #%ld] Snapshot=%d tracked=%lu", n, snap?1:0, snap?(unsigned long)p.tracked:0ul);
    if(snap && p.tracked){
        FakeSkeletonData*s=&f->skeletons[0];
        s->trackingState=2;s->trackingId=1;s->userIndex=1;
        for(int i=0;i<20;i++){
            s->joints[i]=P(p.joints[i].x,p.joints[i].y,p.joints[i].z);
            float c=p.joints[i].confidence;
            s->jointState[i]=(c>=.45f)?2:(c>=.20f)?1:0;
        }
        s->position=s->joints[0];
    }
    if(g_sensor.skeletonEvent)ResetEvent(g_sensor.skeletonEvent);
    LogFmt("[NuiSkeletonGetNextFrame #%ld] EXIT S_OK frameNo=%lu", n, (unsigned long)f->frameNumber);
    return S_OK;
}
extern "C" HRESULT __stdcall NuiSkeletonSetTrackedSkeletons(const DWORD* ids){
    LogFmt("[NuiSkeletonSetTrackedSkeletons] ids=%p -> S_OK", ids);
    return S_OK;
}
extern "C" void __stdcall NuiShutdown(){
    LogFmt("[NuiShutdown] ENTER");
    StopThread();
    LogFmt("[NuiShutdown] EXIT");
}
extern "C" HRESULT __stdcall NuiImageGetColorPixelCoordinatesFromDepthPixel(DWORD,const void*,LONG x,LONG y,USHORT,LONG*cx,LONG*cy){if(cx)*cx=x;if(cy)*cy=y;return S_OK;}
BOOL WINAPI DllMain(HINSTANCE,DWORD r,LPVOID){if(r==DLL_PROCESS_ATTACH){Setup();LogFmt("[DLL] x64 DEBUG V2 loaded");}else if(r==DLL_PROCESS_DETACH){StopThread();for(int i=0;i<3;i++)if(g_sensor.streams[i].buffer)VirtualFree(g_sensor.streams[i].buffer,0,MEM_RELEASE);if(g_imgView)UnmapViewOfFile(g_imgView);if(g_imgMap)CloseHandle(g_imgMap);if(g_view)UnmapViewOfFile(g_view);if(g_map)CloseHandle(g_map);}return TRUE;}
