#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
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
        "LegacyWebcamKinect_image_probe.log",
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
typedef struct SharedCoachX {
    uint32_t magic, version;
    volatile uint32_t seq;
    uint32_t enabled;
    float x;
    uint64_t timestampMs;
} SharedCoachX;
typedef struct SharedPoseV2 {
    uint32_t magic, version;
    volatile uint32_t seq;
    uint32_t trackedMask;
    uint64_t timestampMs;
    SharedJoint joints[2][20];
} SharedPoseV2;
// V3 = six bodies (Legacy Sensor v1.6.1: real phones + dancing bots). Same header as V2.
typedef struct SharedPoseV3 {
    uint32_t magic, version;
    volatile uint32_t seq;
    uint32_t trackedMask;
    uint64_t timestampMs;
    SharedJoint joints[6][20];
} SharedPoseV3;
#pragma pack(pop)

// How many bodies the game gets. 6 = everything the app can send (real phones + bots).
// Set to 2 or 4 if your Dreyn build only supports that many players.
#ifndef DREYN_MAX_PLAYERS
#define DREYN_MAX_PLAYERS 6
#endif

static_assert(sizeof(FakeSkeletonData)==0x1B4,"bad skeleton");
static_assert(sizeof(FakeSkeletonFrame)==0xA68,"bad frame");
static_assert(sizeof(SharedPose)==344,"bad shared");
static_assert(sizeof(SharedCoachX)==28,"bad coach x shared");
static_assert(sizeof(SharedPoseV2)==664,"bad multi shared");
static_assert(sizeof(SharedPoseV3)==1944,"bad multi6 shared");

static const uint32_t MAGIC=0x3150444A;
static const wchar_t* MAPNAME=L"Local\\LegacyWebcamKinectPose";
static const uint32_t COACH_MAGIC=0x3143584A;
static const wchar_t* COACH_MAPNAME=L"Local\\LegacyWebcamKinectCoachX";
// V6: two-player map written by Legacy Sensor PC app (V1 map stays the WebApp / phone_server path).
static const uint32_t MULTI_MAGIC=0x3250444A;
static const wchar_t* MULTI_MAPNAME=L"Local\\LegacyWebcamKinectPoseV2";
static const uint32_t MULTI3_MAGIC=0x3350444A;
static const wchar_t* MULTI3_MAPNAME=L"Local\\LegacyWebcamKinectPoseV3";

static uint64_t UnixTimeMs(){
    FILETIME ft; ULARGE_INTEGER u;
    GetSystemTimeAsFileTime(&ft);
    u.LowPart=ft.dwLowDateTime; u.HighPart=ft.dwHighDateTime;
    return (u.QuadPart>116444736000000000ULL)?(u.QuadPart-116444736000000000ULL)/10000ULL:0ULL;
}
// A writer (PC app, phone_server.py, motion_bridge.py) that stopped or crashed must not freeze
// the last pose forever: anything older than 2 s counts as "no player".
static bool IsFresh(uint64_t timestampMs){
    const uint64_t now=UnixTimeMs();
    if(timestampMs==0 || now==0)return false;
    if(timestampMs>now+5000ULL)return false;
    return timestampMs>=now || (now-timestampMs)<=2000ULL;
}


struct FakeLockedRect { int Pitch; int size; BYTE* pBits; };
struct FakeImageFrame {
    int64_t liTimeStamp;
    DWORD dwFrameNumber;
    DWORD eImageType;
    DWORD eResolution;
    void* pFrameTexture;
    DWORD dwFrameFlags;
    DWORD dwViewArea[3];
};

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
static HANDLE g_coachMap=NULL;
static SharedCoachX* g_coachView=NULL;

static SRWLOCK g_poseCacheLock = SRWLOCK_INIT;
static SharedJoint g_slotPose[6][20] = {};
static ULONGLONG g_slotTick[6] = {0,0,0,0,0,0};
static bool g_slotHave[6] = {false,false,false,false,false,false};
static const ULONGLONG SKELETON_HOLD_MS = 220;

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
        if(s1==s2 && !(s2&1) && p->magic==MAGIC && p->version==1){
            if(!IsFresh(p->timestampMs)) p->tracked=0;   // stale WebApp / phone writer
            return true;
        }
    }
    return false;
}

static HANDLE g_multiMap=NULL;
static SharedPoseV2* g_multiView=NULL;
static void CloseMultiMap(){
    if(g_multiView)UnmapViewOfFile(g_multiView);
    if(g_multiMap)CloseHandle(g_multiMap);
    g_multiView=NULL;g_multiMap=NULL;
}
static void OpenMultiMap(){
    if(g_multiView)return;
    g_multiMap=OpenFileMappingW(FILE_MAP_READ,FALSE,MULTI_MAPNAME);
    if(!g_multiMap)return;
    g_multiView=(SharedPoseV2*)MapViewOfFile(g_multiMap,FILE_MAP_READ,0,0,sizeof(SharedPoseV2));
    if(!g_multiView || g_multiView->magic!=MULTI_MAGIC || g_multiView->version!=2) CloseMultiMap();
}
static HANDLE g_multi3Map=NULL;
static SharedPoseV3* g_multi3View=NULL;
static void CloseMulti3Map(){
    if(g_multi3View)UnmapViewOfFile(g_multi3View);
    if(g_multi3Map)CloseHandle(g_multi3Map);
    g_multi3View=NULL;g_multi3Map=NULL;
}
static void OpenMulti3Map(){
    if(g_multi3View)return;
    g_multi3Map=OpenFileMappingW(FILE_MAP_READ,FALSE,MULTI3_MAPNAME);
    if(!g_multi3Map)return;
    g_multi3View=(SharedPoseV3*)MapViewOfFile(g_multi3Map,FILE_MAP_READ,0,0,sizeof(SharedPoseV3));
    if(!g_multi3View || g_multi3View->magic!=MULTI3_MAGIC || g_multi3View->version!=3) CloseMulti3Map();
}
static bool SnapshotMulti3(SharedPoseV3* p){
    OpenMulti3Map(); if(!g_multi3View)return false;
    for(int i=0;i<4;i++){
        uint32_t s1=g_multi3View->seq; if(s1&1){Sleep(0);continue;}
        MemoryBarrier(); memcpy(p,g_multi3View,sizeof(*p)); MemoryBarrier();
        uint32_t s2=g_multi3View->seq;
        if(s1==s2 && !(s2&1) && p->magic==MULTI3_MAGIC && p->version==3)
            return IsFresh(p->timestampMs);
    }
    return false;
}
static bool SnapshotMulti(SharedPoseV2* p){
    OpenMultiMap(); if(!g_multiView)return false;
    for(int i=0;i<4;i++){
        uint32_t s1=g_multiView->seq; if(s1&1){Sleep(0);continue;}
        MemoryBarrier(); memcpy(p,g_multiView,sizeof(*p)); MemoryBarrier();
        uint32_t s2=g_multiView->seq;
        if(s1==s2 && !(s2&1) && p->magic==MULTI_MAGIC && p->version==2){
            if(IsFresh(p->timestampMs)) return true;
            return false;           // stale: keep the map open, the writer may resume
        }
    }
    return false;
}

static void OpenCoachMap(){
    if(g_coachView)return;
    g_coachMap=OpenFileMappingW(FILE_MAP_READ,FALSE,COACH_MAPNAME);
    if(!g_coachMap)return;
    g_coachView=(SharedCoachX*)MapViewOfFile(g_coachMap,FILE_MAP_READ,0,0,sizeof(SharedCoachX));
    if(!g_coachView || g_coachView->magic!=COACH_MAGIC || g_coachView->version!=1){
        if(g_coachView)UnmapViewOfFile(g_coachView);
        if(g_coachMap)CloseHandle(g_coachMap);
        g_coachView=NULL; g_coachMap=NULL;
    }
}
static bool SnapshotCoachX(float* out){
    if(!out)return false;
    OpenCoachMap(); if(!g_coachView)return false;
    for(int i=0;i<3;i++){
        uint32_t s1=g_coachView->seq; if(s1&1){Sleep(0);continue;}
        MemoryBarrier();
        uint32_t magic=g_coachView->magic, version=g_coachView->version, enabled=g_coachView->enabled;
        float x=g_coachView->x;
        uint64_t ts=g_coachView->timestampMs;
        MemoryBarrier();
        uint32_t s2=g_coachView->seq;
        if(s1==s2 && !(s2&1) && magic==COACH_MAGIC && version==1){
            uint64_t now=(uint64_t)GetTickCount64();
            // Coach writer uses Unix milliseconds; compare via FILETIME below.
            FILETIME ft; ULARGE_INTEGER u; GetSystemTimeAsFileTime(&ft); u.LowPart=ft.dwLowDateTime; u.HighPart=ft.dwHighDateTime;
            uint64_t unixMs=(u.QuadPart>116444736000000000ULL)?(u.QuadPart-116444736000000000ULL)/10000ULL:0ULL;
            if(!enabled || ts==0 || unixMs==0 || (unixMs>ts && unixMs-ts>2000ULL) || (ts>unixMs+5000ULL)) *out=0.0f;
            else { if(x<-1.50f)x=-1.50f; if(x>1.50f)x=1.50f; *out=x; }
            return true;
        }
    }
    return false;
}
static void ApplyCoachX(FakeSkeletonData* s,float x){
    if(!s || x==0.0f)return;
    for(int i=0;i<20;i++)s->joints[i].x+=x;
    s->position.x+=x;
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



static HRESULT __stdcall TexQI(FakeTexture*t,const void*,void**p){if(!p)return E_POINTER;*p=t;InterlockedIncrement(&t->refs);return S_OK;}
static ULONG __stdcall TexAddRef(FakeTexture*t){return InterlockedIncrement(&t->refs);}
static ULONG __stdcall TexRelease(FakeTexture*t){LONG n=InterlockedDecrement(&t->refs);if(n<1){InterlockedExchange(&t->refs,1);n=1;}return n;}
static HRESULT __stdcall TexBufferLen(FakeTexture*t,UINT*len){if(!len)return E_POINTER;*len=t->bytes;return S_OK;}
static HRESULT __stdcall TexPitch(FakeTexture*t,UINT*p){if(!p)return E_POINTER;*p=(UINT)t->pitch;return S_OK;}
static HRESULT __stdcall TexLockRect(FakeTexture*t,UINT,FakeLockedRect*r,void*,DWORD){
    if(!r)return E_POINTER;
    r->Pitch=t->pitch; r->size=(int)t->bytes; r->pBits=t->bits; return S_OK;
}
static HRESULT __stdcall TexGetLevelDesc(FakeTexture*,UINT,DWORD*desc){if(desc)memset(desc,0,32);return S_OK;}
static HRESULT __stdcall TexUnlockRect(FakeTexture*,UINT){return S_OK;}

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
static SRWLOCK g_imageCacheLock = SRWLOCK_INIT;
static BYTE* g_cachedBGRA = NULL;
static BYTE* g_cachedMask = NULL;
static BYTE* g_cachedDepthPlayer = NULL;
static BYTE* g_cachedDepth = NULL;
static ULONGLONG g_cachedImageTick = 0;
static bool g_cachedTracked = false;
static bool g_cachedImageValid = false;

static void EnsureImageCache(){
    if(!g_cachedBGRA)
        g_cachedBGRA=(BYTE*)VirtualAlloc(NULL,IMAGE_BGRA_BYTES,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!g_cachedMask)
        g_cachedMask=(BYTE*)VirtualAlloc(NULL,IMAGE_MASK_BYTES,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!g_cachedDepthPlayer)
        g_cachedDepthPlayer=(BYTE*)VirtualAlloc(NULL,MASK_W*MASK_H*2,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    if(!g_cachedDepth)
        g_cachedDepth=(BYTE*)VirtualAlloc(NULL,MASK_W*MASK_H*2,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
}

static void RefreshImageCacheIfNeeded(){
    EnsureImageCache();
    if(!g_cachedBGRA || !g_cachedMask || !g_cachedDepthPlayer || !g_cachedDepth) return;

    ULONGLONG now=GetTickCount64();

    AcquireSRWLockShared(&g_imageCacheLock);
    bool fresh = g_cachedImageValid && (now - g_cachedImageTick < 33);
    ReleaseSRWLockShared(&g_imageCacheLock);
    if(fresh) return;

    AcquireSRWLockExclusive(&g_imageCacheLock);

    now=GetTickCount64();
    if(g_cachedImageValid && (now - g_cachedImageTick < 33)){
        ReleaseSRWLockExclusive(&g_imageCacheLock);
        return;
    }

    bool tracked=false;
    bool ok=SnapshotImage(g_cachedBGRA,g_cachedMask,&tracked);

    if(!ok){
        memset(g_cachedBGRA,0,IMAGE_BGRA_BYTES);
        memset(g_cachedMask,0,IMAGE_MASK_BYTES);
        tracked=false;
    }

    USHORT* dp=(USHORT*)g_cachedDepthPlayer;
    USHORT* d=(USHORT*)g_cachedDepth;
    for(int i=0;i<MASK_W*MASK_H;i++){
        bool player=ok && tracked && g_cachedMask[i]>=64;
        unsigned depth=player?2200u:4000u;
        dp[i]=(USHORT)((depth<<3)|(player?1u:0u));
        d[i]=(USHORT)(depth<<3);
    }

    g_cachedTracked=tracked;
    g_cachedImageValid=true;
    g_cachedImageTick=now;

    ReleaseSRWLockExclusive(&g_imageCacheLock);
}

static void FillFromWebcam(FakeStream*s){
    if(!s || !s->buffer) return;

    RefreshImageCacheIfNeeded();

    AcquireSRWLockShared(&g_imageCacheLock);

    if(!g_cachedImageValid){
        memset(s->buffer,0,s->bufferBytes);
        ReleaseSRWLockShared(&g_imageCacheLock);
        return;
    }

    if(s->imageType==1){
        DWORD n=(s->bufferBytes<IMAGE_BGRA_BYTES)?s->bufferBytes:IMAGE_BGRA_BYTES;
        memcpy(s->buffer,g_cachedBGRA,n);
    }else if(s->imageType==0){
        DWORD bytes=MASK_W*MASK_H*2;
        DWORD n=(s->bufferBytes<bytes)?s->bufferBytes:bytes;
        memcpy(s->buffer,g_cachedDepthPlayer,n);
    }else{
        DWORD bytes=MASK_W*MASK_H*2;
        DWORD n=(s->bufferBytes<bytes)?s->bufferBytes:bytes;
        memcpy(s->buffer,g_cachedDepth,n);
    }

    ReleaseSRWLockShared(&g_imageCacheLock);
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
static HRESULT __stdcall ImgNext(FakeSensor*,HANDLE stream,DWORD,void* frame){
    FakeStream*s=FindStream(stream);if(!s)return E_INVALIDARG;if(!frame)return E_POINTER;
    FillFromWebcam(s);
    FakeImageFrame*f=(FakeImageFrame*)frame;memset(f,0,sizeof(*f));
    LARGE_INTEGER q;QueryPerformanceCounter(&q);f->liTimeStamp=QpcElapsedMs(q);
    f->dwFrameNumber=(DWORD)InterlockedIncrement(&s->frameNo);f->eImageType=s->imageType;f->eResolution=s->resolution;
    f->pFrameTexture=&s->tex;f->dwFrameFlags=s->flags;
    if(s->eventHandle)ResetEvent(s->eventHandle);
    return S_OK;
}
static HRESULT __stdcall ImgRel(FakeSensor*,HANDLE stream,void*){
    FakeStream*s=FindStream(stream);if(!s)return E_INVALIDARG;if(s->eventHandle)SetEvent(s->eventHandle);return S_OK;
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
extern "C" HRESULT __stdcall NuiGetSensorCount(int*c){Setup();if(!c)return E_POINTER;*c=1;return S_OK;}
extern "C" HRESULT __stdcall NuiCreateSensorByIndex(int i,void**s){Setup();if(!s)return E_POINTER;if(i){*s=NULL;return E_INVALIDARG;}InterlockedIncrement(&g_sensor.refs);*s=&g_sensor;return S_OK;}
extern "C" HRESULT __stdcall NuiCreateSensorById(const wchar_t*,void**s){Setup();if(!s)return E_POINTER;InterlockedIncrement(&g_sensor.refs);*s=&g_sensor;return S_OK;}
typedef void (__stdcall *CB)(HRESULT,const wchar_t*,const wchar_t*,void*);
extern "C" HRESULT __stdcall NuiSetDeviceStatusCallback(CB,void*){return S_OK;}
extern "C" HRESULT __stdcall NuiSkeletonGetNextFrame(DWORD,FakeSkeletonFrame*f){
    if(!f)return E_POINTER;
    memset(f,0,sizeof(*f));

    LARGE_INTEGER q;
    QueryPerformanceCounter(&q);
    f->timestamp=QpcElapsedMs(q);
    f->frameNumber=InterlockedIncrement(&g_frame);
    f->floorClipPlane=P(0,1,0);f->floorClipPlane.w=0;
    f->normalToGravity=P(0,-1,0);f->normalToGravity.w=0;

    // Source selection (V6):
    //  1) PoseV2 (Legacy Sensor PC app, 1-2 players, slots 0/1)
    //  2) Pose V1 (WebApp phone_server.py / motion_bridge.py / old PC app) -> slot 0
    SharedJoint cand[6][20];
    bool candOk[6]={false,false,false,false,false,false};
    SharedPoseV3 multi3;
    SharedPoseV2 multi;
    if(SnapshotMulti3(&multi3) && multi3.trackedMask){
        for(int k=0;k<6 && k<DREYN_MAX_PLAYERS;k++)
            if(multi3.trackedMask&(1u<<k)){ memcpy(cand[k],multi3.joints[k],sizeof(cand[k])); candOk[k]=true; }
    }else if(SnapshotMulti(&multi) && multi.trackedMask){
        for(int k=0;k<2 && k<DREYN_MAX_PLAYERS;k++)
            if(multi.trackedMask&(1u<<k)){ memcpy(cand[k],multi.joints[k],sizeof(cand[k])); candOk[k]=true; }
    }else{
        SharedPose p1 = {};
        if(Snapshot(&p1) && p1.tracked){ memcpy(cand[0],p1.joints,sizeof(cand[0])); candOk[0]=true; }
    }

    ULONGLONG now=GetTickCount64();
    for(int k=0;k<6 && k<DREYN_MAX_PLAYERS;k++){
        bool have=false;
        AcquireSRWLockExclusive(&g_poseCacheLock);
        if(candOk[k]){
            memcpy(g_slotPose[k],cand[k],sizeof(g_slotPose[k]));
            g_slotTick[k]=now; g_slotHave[k]=true; have=true;
        }else if(g_slotHave[k] && (now-g_slotTick[k])<=SKELETON_HOLD_MS){
            have=true;      // short hold against single dropped frames
        }
        SharedJoint local[20];
        if(have) memcpy(local,g_slotPose[k],sizeof(local));
        ReleaseSRWLockExclusive(&g_poseCacheLock);
        if(!have) continue;

        FakeSkeletonData*s=&f->skeletons[k];
        // Slot 0 keeps the exact V3/V5 Dreyn JD2021 contract: state=2 id=1 user=1 enrollment=0.
        s->trackingState=2;
        s->trackingId=(uint32_t)(k+1);
        s->userIndex=(uint32_t)(k+1);
        for(int i=0;i<20;i++){
            s->joints[i]=P(local[i].x,local[i].y,local[i].z);
            float c=local[i].confidence;
            s->jointState[i]=(c>=.45f)?2:(c>=.20f)?1:0;
        }
        s->position=s->joints[0];

        if(k==0){
            float coachX=0.0f;
            if(SnapshotCoachX(&coachX)){
                ApplyCoachX(s,coachX);
                static uint32_t coachLog=0;
                if((++coachLog%30u)==0u)
                    LogFmt("[COACH MAP] x=%.3f finalHipX=%.3f",(double)coachX,(double)s->joints[0].x);
            }
        }
    }

    if(g_sensor.skeletonEvent)ResetEvent(g_sensor.skeletonEvent);
    return S_OK;
}
extern "C" HRESULT __stdcall NuiSkeletonSetTrackedSkeletons(const DWORD*){return S_OK;}
extern "C" void __stdcall NuiShutdown(){StopThread();}
extern "C" HRESULT __stdcall NuiImageGetColorPixelCoordinatesFromDepthPixel(DWORD,const void*,LONG x,LONG y,USHORT,LONG*cx,LONG*cy){if(cx)*cx=x;if(cy)*cy=y;return S_OK;}
BOOL WINAPI DllMain(HINSTANCE,DWORD r,LPVOID){if(r==DLL_PROCESS_ATTACH){Setup();LogFmt("[DLL] x64 JD2021 V6 WEBAPP + BOTS (6P) loaded");}else if(r==DLL_PROCESS_DETACH){StopThread();for(int i=0;i<3;i++)if(g_sensor.streams[i].buffer)VirtualFree(g_sensor.streams[i].buffer,0,MEM_RELEASE);if(g_imgView)UnmapViewOfFile(g_imgView);if(g_imgMap)CloseHandle(g_imgMap);CloseMultiMap();CloseMulti3Map();if(g_view)UnmapViewOfFile(g_view);if(g_map)CloseHandle(g_map);
if(g_coachView)UnmapViewOfFile(g_coachView);if(g_coachMap)CloseHandle(g_coachMap);
if(g_cachedBGRA)VirtualFree(g_cachedBGRA,0,MEM_RELEASE);
if(g_cachedMask)VirtualFree(g_cachedMask,0,MEM_RELEASE);
if(g_cachedDepthPlayer)VirtualFree(g_cachedDepthPlayer,0,MEM_RELEASE);
if(g_cachedDepth)VirtualFree(g_cachedDepth,0,MEM_RELEASE);
}return TRUE;}
