// Wygenerowane przez: Legacy Sensor Make DLL Kinect
// Zastepczy Kinect10.dll: loguje wywolania i zwraca 'brak sensora'.
// To jest SZKIELET - dane szkieletu/kamery trzeba dolozyc w kroku 2.
#include <windows.h>
#include <stdio.h>

static void ls_log(const char *fn){
    FILE *f = fopen("kinect10_stub_calls.log", "a");
    if (f) { fprintf(f, "%lu %s\n", (unsigned long)GetTickCount(), fn); fclose(f); }
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r){ (void)h; (void)reason; (void)r; return TRUE; }

HRESULT WINAPI NuiGetSensorCount(DWORD_PTR a1) {
    ls_log("NuiGetSensorCount");
    if (a1) *(int*)a1 = 0;  /* 0 sensorow */
    return S_OK;
}

HRESULT WINAPI NuiCreateSensorByIndex(DWORD_PTR a1, DWORD_PTR a2) {
    ls_log("NuiCreateSensorByIndex");
    return E_FAIL;
}

HRESULT WINAPI NuiImageGetColorPixelCoordinatesFromDepthPixel(void) {
    ls_log("NuiImageGetColorPixelCoordinatesFromDepthPixel");
    return E_FAIL;
}

HRESULT WINAPI NuiShutdown(void) {
    ls_log("NuiShutdown");
    return S_OK;
}

HRESULT WINAPI NuiSkeletonGetNextFrame(DWORD_PTR a1, DWORD_PTR a2) {
    ls_log("NuiSkeletonGetNextFrame");
    return E_FAIL;
}

HRESULT WINAPI NuiCreateSensorById(DWORD_PTR a1, DWORD_PTR a2) {
    ls_log("NuiCreateSensorById");
    return E_FAIL;
}

HRESULT WINAPI NuiSetDeviceStatusCallback(void) {
    ls_log("NuiSetDeviceStatusCallback");
    return E_FAIL;
}

HRESULT WINAPI NuiSkeletonSetTrackedSkeletons(DWORD_PTR a1) {
    ls_log("NuiSkeletonSetTrackedSkeletons");
    return E_FAIL;
}
