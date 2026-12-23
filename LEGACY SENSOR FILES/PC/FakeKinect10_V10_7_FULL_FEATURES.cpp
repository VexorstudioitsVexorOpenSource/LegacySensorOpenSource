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
typedef struct SharedPoseV2 {
    uint32_t magic, version;
    volatile uint32_t seq;
    uint32_t trackedMask;
    uint64_t timestampMs;
    SharedJoint joints[2][20];
} SharedPoseV2;
typedef struct SharedCoachX {
    uint32_t magic, version;
    volatile uint32_t seq;
    uint32_t enabled;
    float x;
    uint64_t timestampMs;
} SharedCoachX;
#pragma pack(pop)

static_assert(sizeof(FakeSkeletonData)==0x1B4,"bad skeleton");
static_assert(sizeof(FakeSkeletonFrame)==0xA68,"bad frame");
static_assert(sizeof(SharedPose)==344,"bad shared");
static_assert(sizeof(SharedPoseV2)==664,"bad multi shared");
static_assert(sizeof(SharedCoachX)==28,"bad coach x shared");

static const uint32_t MAGIC=0x3150444A;
static const wchar_t* MAPNAME=L"Local\\LegacyWebcamKinectPose";
static const uint32_t MULTI_MAGIC=0x3250444A;
static const wchar_t* MULTI_MAPNAME=L"Local\\LegacyWebcamKinectPoseV2";
static const uint32_t COACH_MAGIC=0x3143584A;
static const wchar_t* COACH_MAPNAME=L"Local\\LegacyWebcamKinectCoachX";

static uint64_t UnixTimeMs(){
    FILETIME ft;
    ULARGE_INTEGER value;
    GetSystemTimeAsFileTime(&ft);
    value.LowPart=ft.dwLowDateTime;
    value.HighPart=ft.dwHighDateTime;
    const uint64_t WINDOWS_TO_UNIX_EPOCH=116444736000000000ULL;
    if(value.QuadPart<=WINDOWS_TO_UNIX_EPOCH)return 0;
    return (value.QuadPart-WINDOWS_TO_UNIX_EPOCH)/10000ULL;
}

static bool IsFresh(uint64_t timestampMs){
    const uint64_t now=UnixTimeMs();
    if(timestampMs==0 || now==0)return false;
    if(timestampMs>now+5000ULL)return false;
    return timestampMs>=now || (now-timestampMs)<=2000ULL;
}


#pragma pack(push,4)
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
#pragma pack(pop)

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
static HANDLE g_multiMap=NULL;
static SharedPoseV2* g_multiView=NULL;
static HANDLE g_coachMap=NULL;
static SharedCoachX* g_coachView=NULL;

static const uint32_t IMAGE_MAGIC=0x31494D4A;
static const wchar_t* IMAGE_MAPNAME=L"Local\\LegacyWebcamKinectImage";
static const uint32_t MULTI_IMAGE_MAGIC=0x32494D4A;
static const wchar_t* MULTI_IMAGE_MAPNAME=L"Local\\LegacyWebcamKinectImageV2";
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
static HANDLE g_multiImgMap=NULL;
static BYTE* g_multiImgView=NULL;

static void CloseMultiImageMap(){
    if(g_multiImgView)UnmapViewOfFile(g_multiImgView);
    if(g_multiImgMap)CloseHandle(g_multiImgMap);
    g_multiImgView=NULL;g_multiImgMap=NULL;
}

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

static void OpenMultiImageMap(){
    if(g_multiImgView)return;
    g_multiImgMap=OpenFileMappingW(FILE_MAP_READ,FALSE,MULTI_IMAGE_MAPNAME);
    if(!g_multiImgMap)return;
    g_multiImgView=(BYTE*)MapViewOfFile(
        g_multiImgMap,FILE_MAP_READ,0,0,IMAGE_MAP_BYTES
    );
    if(!g_multiImgView){
        CloseHandle(g_multiImgMap);g_multiImgMap=NULL;return;
    }
    SharedImageHeader*h=(SharedImageHeader*)g_multiImgView;
    if(h->magic!=MULTI_IMAGE_MAGIC || h->version!=2 ||
       h->width!=IMAGE_W || h->height!=IMAGE_H){
        UnmapViewOfFile(g_multiImgView);CloseHandle(g_multiImgMap);
        g_multiImgView=NULL;g_multiImgMap=NULL;
    }
}

static bool SnapshotMultiImage(BYTE* bgraOut,BYTE* playerIndexOut,uint32_t*trackedMask){
    OpenMultiImageMap(); if(!g_multiImgView)return false;
    SharedImageHeader*h=(SharedImageHeader*)g_multiImgView;
    BYTE*srcBGRA=g_multiImgView+sizeof(SharedImageHeader);
    BYTE*srcMask=srcBGRA+IMAGE_BGRA_BYTES;
    for(int i=0;i<3;i++){
        uint32_t s1=h->seq;if(s1&1){Sleep(0);continue;}
        MemoryBarrier();
        if(bgraOut)memcpy(bgraOut,srcBGRA,IMAGE_BGRA_BYTES);
        if(playerIndexOut)memcpy(playerIndexOut,srcMask,IMAGE_MASK_BYTES);
        if(trackedMask)*trackedMask=h->tracked&0x3u;
        MemoryBarrier();
        uint32_t s2=h->seq;
        if(s1==s2 && !(s2&1) && h->magic==MULTI_IMAGE_MAGIC && h->version==2){
            if(IsFresh(h->timestampMs))return true;
            CloseMultiImageMap();
            return false;
        }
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

static void OpenCoachMap(){
    if(g_coachView)return;
    g_coachMap=OpenFileMappingW(FILE_MAP_READ,FALSE,COACH_MAPNAME);
    if(!g_coachMap)return;
    g_coachView=(SharedCoachX*)MapViewOfFile(
        g_coachMap,FILE_MAP_READ,0,0,sizeof(SharedCoachX)
    );
    if(!g_coachView || g_coachView->magic!=COACH_MAGIC ||
       g_coachView->version!=1){
        if(g_coachView)UnmapViewOfFile(g_coachView);
        if(g_coachMap)CloseHandle(g_coachMap);
        g_coachView=NULL;g_coachMap=NULL;
    }
}

static bool SnapshotCoachX(float* xOut){
    if(!xOut)return false;
    OpenCoachMap();
    if(!g_coachView)return false;
    for(int i=0;i<3;i++){
        uint32_t s1=g_coachView->seq;
        if(s1&1){Sleep(0);continue;}
        MemoryBarrier();
        uint32_t magic=g_coachView->magic;
        uint32_t version=g_coachView->version;
        uint32_t enabled=g_coachView->enabled;
        float x=g_coachView->x;
        uint64_t ts=g_coachView->timestampMs;
        MemoryBarrier();
        uint32_t s2=g_coachView->seq;
        if(s1==s2 && !(s2&1) && magic==COACH_MAGIC && version==1){
            if(!enabled || !IsFresh(ts)){
                *xOut=0.0f;
            }else{
                if(x<-1.50f)x=-1.50f;
                if(x>1.50f)x=1.50f;
                *xOut=x;
            }
            return true;
        }
    }
    return false;
}

static void ApplyPhoneCoachX(FakeSkeletonData*s,float coachX){
    if(!s || coachX==0.0f)return;
    for(int i=0;i<20;i++) s->joints[i].x += coachX;
    s->position.x += coachX;
}
static void CloseMultiMap(){
    if(g_multiView)UnmapViewOfFile(g_multiView);
    if(g_multiMap)CloseHandle(g_multiMap);
    g_multiView=NULL;g_multiMap=NULL;
}
static void OpenMultiMap(){
    if(g_multiView)return;
    g_multiMap=OpenFileMappingW(FILE_MAP_READ,FALSE,MULTI_MAPNAME);
    if(!g_multiMap)return;
    g_multiView=(SharedPoseV2*)MapViewOfFile(
        g_multiMap,FILE_MAP_READ,0,0,sizeof(SharedPoseV2)
    );
    if(!g_multiView || g_multiView->magic!=MULTI_MAGIC || g_multiView->version!=2){
        CloseMultiMap();
    }
}
static bool SnapshotMulti(SharedPoseV2* p){
    OpenMultiMap(); if(!g_multiView)return false;
    for(int i=0;i<4;i++){
        uint32_t s1=g_multiView->seq;if(s1&1){Sleep(0);continue;}
        MemoryBarrier();memcpy(p,g_multiView,sizeof(*p));MemoryBarrier();
        uint32_t s2=g_multiView->seq;
        if(s1==s2 && !(s2&1) && p->magic==MULTI_MAGIC && p->version==2){
            if(IsFresh(p->timestampMs))return true;
            CloseMultiMap();
            return false;
        }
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
static void FillFromWebcam(FakeStream*s){
    if(!s||!s->buffer)return;

    static BYTE* bgra=(BYTE*)VirtualAlloc(NULL,IMAGE_BGRA_BYTES,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    static BYTE* mask=(BYTE*)VirtualAlloc(NULL,IMAGE_MASK_BYTES,MEM_COMMIT|MEM_RESERVE,PAGE_READWRITE);
    uint32_t trackedMask=0;
    bool v2=(bgra&&mask&&SnapshotMultiImage(bgra,mask,&trackedMask));
    bool tracked=false;
    bool ok=v2;
    if(!ok){
        ok=(bgra&&mask&&SnapshotImage(bgra,mask,&tracked));
        trackedMask=(ok&&tracked)?1u:0u;
    }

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
            unsigned playerIndex=0;
            if(ok&&v2){
                unsigned candidate=(unsigned)mask[i];
                if(candidate>=1u && candidate<=2u &&
                   (trackedMask&(1u<<(candidate-1u)))){
                    playerIndex=candidate;
                }
            }else if(ok&&tracked&&mask[i]>=64){
                playerIndex=1u;
            }
            bool player=playerIndex!=0;
            unsigned depth=player?2200u:4000u;
            unsigned packedPlayerIndex=(s->imageType==0)?playerIndex:0u;
            px[i]=(USHORT)((depth<<3)|packedPlayerIndex);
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
static void FillSkeletonData(FakeSkeletonData*s,const SharedJoint*joints,DWORD playerId){
    // Proven V10.7 multi-player path. Keep the original Kinect contract intact.
    s->trackingState=2; s->trackingId=playerId; s->userIndex=playerId;
    for(int i=0;i<20;i++){
        s->joints[i]=P(joints[i].x,joints[i].y,joints[i].z);
        float confidence=joints[i].confidence;
        s->jointState[i]=(confidence>=.45f)?2:(confidence>=.20f)?1:0;
    }
    s->position=s->joints[0];
}

static void FillPhoneSkeletonData(FakeSkeletonData*s,const SharedJoint*joints,DWORD playerId){
    // V1 Phone WebApp sends MediaPipe world coordinates. Convert only this
    // V1 fallback path to the Kinect sensor-space scale used by the working
    // scoring bridge. Coach-X is applied later, after this conversion,
    // through the dedicated Local\\LegacyWebcamKinectCoachX side-channel.
    const float TARGET_HEIGHT_M=1.72f, HIP_HEIGHT_M=1.00f;
    const float BASELINE_Z_M=2.20f, DEPTH_GAIN=0.65f;
    float dy=joints[3].y-((joints[14].y+joints[18].y)*0.5f);
    float rawHeight=(dy<0.0f)?-dy:dy; if(rawHeight<0.40f) rawHeight=1.00f;
    float scale=TARGET_HEIGHT_M/rawHeight;
    float hipX=joints[0].x, hipY=joints[0].y, hipZ=joints[0].z;
    float xSign=(joints[4].x<joints[8].x)?1.0f:-1.0f;
    float ySign=(joints[3].y>joints[0].y)?1.0f:-1.0f;
    s->trackingState=2; s->trackingId=playerId; s->userIndex=playerId; s->enrollmentIndex=1;
    for(int i=0;i<20;i++){
        float x=(joints[i].x-hipX)*scale*xSign;
        float y=(joints[i].y-hipY)*scale*ySign+HIP_HEIGHT_M;
        float z=BASELINE_Z_M+(joints[i].z-hipZ)*scale*DEPTH_GAIN;
        if(z<0.5f) z=0.5f; if(z>6.0f) z=6.0f;
        s->joints[i]=P(x,y,z);
        float confidence=joints[i].confidence;
        s->jointState[i]=(confidence>=.45f)?2:(confidence>=.20f)?1:0;
    }
    s->position=s->joints[0];

    // IMPORTANT: apply coach-slot translation AFTER the phone pose is
    // converted to Kinect sensor space. The conversion above recenters all
    // X coordinates around HipCenter, so doing this earlier would cancel it.
    float coachX=0.0f;
    if(SnapshotCoachX(&coachX)){
        ApplyPhoneCoachX(s,coachX);
        static uint32_t coachLogCounter=0;
        if((++coachLogCounter % 30u)==0u){
            LogFmt("[COACH MAP] phone coachX=%.3f", (double)coachX);
        }
    }
}
extern "C" HRESULT __stdcall NuiSkeletonGetNextFrame(DWORD,FakeSkeletonFrame*f){
    if(!f)return E_POINTER;memset(f,0,sizeof(*f));
    LARGE_INTEGER q;QueryPerformanceCounter(&q);f->timestamp=QpcElapsedMs(q);f->frameNumber=InterlockedIncrement(&g_frame);
    f->floorClipPlane=P(0,1,0);f->floorClipPlane.w=0;f->normalToGravity=P(0,-1,0);f->normalToGravity.w=0;
    SharedPoseV2 multi;
    if(SnapshotMulti(&multi)){
        for(int playerIndex=0;playerIndex<2;playerIndex++){
            if(multi.trackedMask&(1u<<playerIndex)){
                FillSkeletonData(
                    &f->skeletons[playerIndex],multi.joints[playerIndex],
                    (DWORD)(playerIndex+1)
                );
            }
        }
    }else{
        SharedPose p;
        if(Snapshot(&p) && p.tracked){
            FillPhoneSkeletonData(&f->skeletons[0],p.joints,1);
        }
    }
    if(g_sensor.skeletonEvent)ResetEvent(g_sensor.skeletonEvent);
    return S_OK;
}
extern "C" HRESULT __stdcall NuiSkeletonSetTrackedSkeletons(const DWORD*){return S_OK;}
extern "C" void __stdcall NuiShutdown(){StopThread();}
extern "C" HRESULT __stdcall NuiImageGetColorPixelCoordinatesFromDepthPixel(DWORD,const void*,LONG x,LONG y,USHORT,LONG*cx,LONG*cy){if(cx)*cx=x;if(cy)*cy=y;return S_OK;}
BOOL WINAPI DllMain(HINSTANCE,DWORD r,LPVOID){if(r==DLL_PROCESS_ATTACH){Setup();LogFmt("[DLL] V10.7 TWO PLAYER TRACKING loaded");}else if(r==DLL_PROCESS_DETACH){StopThread();for(int i=0;i<3;i++)if(g_sensor.streams[i].buffer)VirtualFree(g_sensor.streams[i].buffer,0,MEM_RELEASE);CloseMultiImageMap();if(g_imgView)UnmapViewOfFile(g_imgView);if(g_imgMap)CloseHandle(g_imgMap);CloseMultiMap();if(g_view)UnmapViewOfFile(g_view);if(g_map)CloseHandle(g_map);if(g_coachView)UnmapViewOfFile(g_coachView);if(g_coachMap)CloseHandle(g_coachMap);}return TRUE;}
