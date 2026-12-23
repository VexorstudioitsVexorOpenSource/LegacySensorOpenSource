#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>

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

struct FakeSensor { void** vtbl; volatile LONG refs; DWORD initFlags; HANDLE skeletonEvent; };
static FakeSensor g_sensor={};
static void* g_vt[27]={};
static volatile LONG g_running=0,g_frame=0;
static HANDLE g_thread=NULL,g_map=NULL;
static SharedPose* g_view=NULL;

static DWORD WINAPI ThreadProc(LPVOID){
    while(InterlockedCompareExchange(&g_running,1,1)==1){
        Sleep(33); if(g_sensor.skeletonEvent) SetEvent(g_sensor.skeletonEvent);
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

static HRESULT __stdcall QI(FakeSensor* s,const void*,void**p){if(!p)return E_POINTER;*p=s;InterlockedIncrement(&s->refs);return S_OK;}
static ULONG __stdcall AddRef(FakeSensor*s){return InterlockedIncrement(&s->refs);}
static ULONG __stdcall Release(FakeSensor*s){LONG n=InterlockedDecrement(&s->refs);if(n<1){InterlockedExchange(&s->refs,1);n=1;}return n;}
static HRESULT __stdcall Init(FakeSensor*s,DWORD f){s->initFlags=f;return S_OK;}
static void __stdcall Shut(FakeSensor*){StopThread();}
static HRESULT __stdcall EndEvt(FakeSensor*,HANDLE,DWORD){return S_OK;}
static HRESULT __stdcall ImgOpen(FakeSensor*,DWORD,DWORD,DWORD,DWORD,HANDLE,HANDLE*out){if(out)*out=NULL;return E_NOTIMPL;}
static HRESULT __stdcall ImgSet(FakeSensor*,HANDLE,DWORD){return E_NOTIMPL;}
static HRESULT __stdcall ImgGet(FakeSensor*,HANDLE,DWORD*f){if(f)*f=0;return E_NOTIMPL;}
static HRESULT __stdcall ImgNext(FakeSensor*,HANDLE,DWORD,void*){return E_NOTIMPL;}
static HRESULT __stdcall ImgRel(FakeSensor*,HANDLE,void*){return S_OK;}
static HRESULT __stdcall SkelOn(FakeSensor*s,HANDLE e,DWORD){s->skeletonEvent=e;StartThread();if(e)SetEvent(e);return S_OK;}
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
    if(!f)return E_POINTER;memset(f,0,sizeof(*f));
    LARGE_INTEGER q;QueryPerformanceCounter(&q);f->timestamp=q.QuadPart;f->frameNumber=InterlockedIncrement(&g_frame);
    f->floorClipPlane=P(0,1,0);f->floorClipPlane.w=0;f->normalToGravity=P(0,-1,0);f->normalToGravity.w=0;
    SharedPose p;
    if(Snapshot(&p) && p.tracked){
        FakeSkeletonData*s=&f->skeletons[0];s->trackingState=2;s->trackingId=1;s->userIndex=1;
        for(int i=0;i<20;i++){
            s->joints[i]=P(p.joints[i].x,p.joints[i].y,p.joints[i].z);
            // v3.2 diagnostic test: report every generated joint as fully TRACKED.
            // XYZ still comes from the live webcam tracker; only the Kinect tracking-state flag changes.
            s->jointState[i]=2;
        }
        s->position=s->joints[0];
    }
    if(g_sensor.skeletonEvent)ResetEvent(g_sensor.skeletonEvent);
    return S_OK;
}
extern "C" HRESULT __stdcall NuiSkeletonSetTrackedSkeletons(const DWORD*){return S_OK;}
extern "C" void __stdcall NuiShutdown(){StopThread();}
extern "C" HRESULT __stdcall NuiImageGetColorPixelCoordinatesFromDepthPixel(DWORD,const void*,LONG x,LONG y,USHORT,LONG*cx,LONG*cy){if(cx)*cx=x;if(cy)*cy=y;return S_OK;}
BOOL WINAPI DllMain(HINSTANCE,DWORD r,LPVOID){if(r==DLL_PROCESS_ATTACH)Setup();else if(r==DLL_PROCESS_DETACH){StopThread();if(g_view)UnmapViewOfFile(g_view);if(g_map)CloseHandle(g_map);}return TRUE;}
