#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Legacy Sensor Make DLL Kinect  (krok 1: analiza + generator zrodel zastepczego Kinect10.dll)

Uzycie:
    python legacy_sensor_make_dll_kinect.py "C:\\sciezka\\do\\LegacyPC - Game"
    python legacy_sensor_make_dll_kinect.py "C:\\...\\Legacy.exe"

Co robi:
  1. Czyta tabele importow Legacy.exe (PE) i wypisuje KAZDA funkcje Kinecta, ktora gra wola.
  2. Czyta tabele eksportow Twojego obecnego Kinect10.dll / Kinect20.dll (nazwy + numery ordinal).
  3. Skanuje exe w poszukiwaniu nazw Nui*/Kinect* (dla funkcji ladowanych dynamicznie).
  4. Generuje folder LegacySensor_KinectDLL_out z raportem oraz zrodlami
     zastepczego Kinect10.dll (C + .def + skrypty kompilacji).

Nie wymaga zadnych dodatkowych bibliotek Pythona.
"""
import os, re, sys, json, struct, datetime

# ----------------------------------------------------------------- parser PE
class PE:
    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            self.d = f.read()
        d = self.d
        if d[:2] != b"MZ":
            raise ValueError("to nie jest plik PE (brak MZ)")
        pe = struct.unpack_from("<I", d, 0x3C)[0]
        if d[pe:pe + 4] != b"PE\0\0":
            raise ValueError("to nie jest plik PE (brak PE)")
        self.machine, nsec = struct.unpack_from("<HH", d, pe + 4)
        optsz = struct.unpack_from("<H", d, pe + 20)[0]
        opt = pe + 24
        magic = struct.unpack_from("<H", d, opt)[0]
        self.is64 = magic == 0x20B
        dd = opt + (112 if self.is64 else 96)
        self.dirs = [struct.unpack_from("<II", d, dd + 8 * i) for i in range(16)]
        sec = opt + optsz
        self.sections = []
        for i in range(nsec):
            vsz, va, rsz, rptr = struct.unpack_from("<IIII", d, sec + 40 * i + 8)
            self.sections.append((va, max(vsz, rsz), rptr, rsz))

    @property
    def arch(self):
        return {0x14C: "x86 (32-bit)", 0x8664: "x64 (64-bit)", 0xAA64: "ARM64"}.get(self.machine, hex(self.machine))

    @property
    def bits(self):
        return 64 if self.is64 else 32

    def off(self, rva):
        for va, sz, rptr, rsz in self.sections:
            if va <= rva < va + sz:
                return rptr + (rva - va)
        return None

    def cstr(self, rva):
        o = self.off(rva)
        if o is None:
            return ""
        e = self.d.index(b"\0", o)
        return self.d[o:e].decode("latin-1")

    def _thunks(self, rva):
        o = self.off(rva)
        size = 8 if self.is64 else 4
        fmt = "<Q" if self.is64 else "<I"
        flag = 1 << (63 if self.is64 else 31)
        out = []
        while o is not None:
            v = struct.unpack_from(fmt, self.d, o)[0]
            if v == 0:
                break
            if v & flag:
                out.append(("ord", v & 0xFFFF))
            else:
                n = self.off(v)
                out.append(("name", self.d[n + 2:self.d.index(b"\0", n + 2)].decode("latin-1")))
            o += size
        return out

    def imports(self):
        res = {}
        rva, size = self.dirs[1]
        o = self.off(rva) if rva else None
        while o is not None:
            oft, _, _, name, ft = struct.unpack_from("<IIIII", self.d, o)
            if name == 0:
                break
            res.setdefault(self.cstr(name).lower(), []).extend(self._thunks(oft or ft))
            o += 20
        return res

    def delay_imports(self):
        res = {}
        rva, size = self.dirs[13]
        o = self.off(rva) if rva else None
        while o is not None:
            attrs, name, _, _, int_rva = struct.unpack_from("<IIIII", self.d, o)
            if name == 0:
                break
            res.setdefault(self.cstr(name).lower(), []).extend(self._thunks(int_rva))
            o += 32
        return res

    def exports(self):
        rva, size = self.dirs[0]
        if not rva:
            return []
        o = self.off(rva)
        (_ch, _tm, _maj, _mnr, _name, base, nfunc, nnames,
         afunc, anames, aords) = struct.unpack_from("<IIHHIIIIIII", self.d, o)
        names = {}
        for i in range(nnames):
            nr = struct.unpack_from("<I", self.d, self.off(anames) + 4 * i)[0]
            idx = struct.unpack_from("<H", self.d, self.off(aords) + 2 * i)[0]
            names[idx] = self.cstr(nr)
        out = []
        for i in range(nfunc):
            fr = struct.unpack_from("<I", self.d, self.off(afunc) + 4 * i)[0]
            if fr == 0:
                continue
            fwd = self.cstr(fr) if rva <= fr < rva + size else None
            out.append({"ordinal": base + i, "name": names.get(i), "forward": fwd})
        return sorted(out, key=lambda e: e["ordinal"])


# --------------------------------------------- znane sygnatury NUI (Kinect v1)
# nazwa -> liczba argumentow 4-bajtowych (potrzebne tylko dla x86/stdcall)
NUI_ARGS = {
    "NuiInitialize": 1, "NuiShutdown": 0, "NuiSetFrameEndEvent": 2,
    "NuiImageStreamOpen": 6, "NuiImageStreamSetImageFrameFlags": 2,
    "NuiImageStreamGetImageFrameFlags": 1, "NuiImageStreamGetNextFrame": 3,
    "NuiImageStreamReleaseFrame": 2, "NuiCameraElevationGetAngle": 1,
    "NuiCameraElevationSetAngle": 1, "NuiSkeletonTrackingEnable": 2,
    "NuiSkeletonTrackingDisable": 0, "NuiSkeletonSetTrackedSkeletons": 1,
    "NuiSkeletonGetNextFrame": 2, "NuiTransformSmooth": 2,
    "NuiGetSensorCount": 1, "NuiCreateSensorByIndex": 2, "NuiCreateSensorById": 2,
}
RETURN_OK = {"NuiShutdown", "NuiSkeletonTrackingDisable"}
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def find_files(arg):
    if os.path.isfile(arg):
        folder = os.path.dirname(os.path.abspath(arg))
        exe = os.path.abspath(arg)
    else:
        folder = os.path.abspath(arg)
        exe = os.path.join(folder, "Legacy.exe")
    def pick(n):
        p = os.path.join(folder, n)
        return p if os.path.isfile(p) else None
    return folder, (exe if os.path.isfile(exe) else None), pick("Kinect10.dll"), pick("Kinect20.dll")


def scan_strings(data):
    found = set()
    for m in re.finditer(rb"(?:INui|Nui|NUI_|Kinect)[A-Za-z0-9_]{2,60}(?:\.dll)?", data):
        found.add(m.group().decode("latin-1"))
    return sorted(found)


def is_kinect(name):
    n = name.lower()
    return "kinect" in n or n.startswith("nui")


# ------------------------------------------------------------- generator kodu
def gen_def(exports):
    lines = ["LIBRARY Kinect10", "EXPORTS"]
    for e in exports:
        if e["name"] and IDENT.match(e["name"]):
            lines.append(f"    {e['name']} @{e['ordinal']}")
        else:
            lines.append(f"    ord_{e['ordinal']} @{e['ordinal']} NONAME")
    return "\n".join(lines) + "\n"


def gen_c(exports, bits):
    out = ["// Wygenerowane przez: Legacy Sensor Make DLL Kinect",
           "// Zastepczy Kinect10.dll: loguje wywolania i zwraca 'brak sensora'.",
           "// To jest SZKIELET - dane szkieletu/kamery trzeba dolozyc w kroku 2.",
           "#include <windows.h>", "#include <stdio.h>", "",
           "static void ls_log(const char *fn){",
           "    FILE *f = fopen(\"kinect10_stub_calls.log\", \"a\");",
           "    if (f) { fprintf(f, \"%lu %s\\n\", (unsigned long)GetTickCount(), fn); fclose(f); }",
           "}", "",
           "BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID r){ (void)h; (void)reason; (void)r; return TRUE; }", ""]
    unknown = []
    for e in exports:
        nm = e["name"] if (e["name"] and IDENT.match(e["name"])) else f"ord_{e['ordinal']}"
        if nm in NUI_ARGS:
            n = NUI_ARGS[nm]
        else:
            n = 0
            if bits == 32:
                unknown.append(nm)
        params = ", ".join(f"DWORD_PTR a{i + 1}" for i in range(n)) or "void"
        out.append(f"HRESULT WINAPI {nm}({params})" + " {")
        out.append(f"    ls_log(\"{nm}\");")
        if nm == "NuiGetSensorCount":
            out.append("    if (a1) *(int*)a1 = 0;  /* 0 sensorow */")
            out.append("    return S_OK;")
        elif nm in RETURN_OK:
            out.append("    return S_OK;")
        else:
            out.append("    return E_FAIL;")
        out.append("}")
        out.append("")
    return "\n".join(out), unknown


def gen_build(bits):
    cc = "x86_64-w64-mingw32-gcc" if bits == 64 else "i686-w64-mingw32-gcc"
    mingw = (f"@echo off\r\n"
             f"rem Wymaga MinGW-w64 (np. w64devkit lub MSYS2) w PATH\r\n"
             f"{cc} -shared -O2 -o Kinect10.dll kinect10_stub.c kinect10.def -Wl,--kill-at\r\n"
             f"if errorlevel 1 (echo BLAD KOMPILACJI) else (echo GOTOWE: Kinect10.dll)\r\npause\r\n")
    return mingw


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        input("Nacisnij Enter...")
        return 1
    folder, exe, k10, k20 = find_files(sys.argv[1])
    if not exe:
        print("[!] Nie znaleziono Legacy.exe w:", folder)
        input("Nacisnij Enter...")
        return 1

    R = []
    def say(s=""):
        print(s); R.append(s)

    say("=== LEGACY SENSOR MAKE DLL KINECT - RAPORT ===")
    say(f"Data: {datetime.datetime.now():%Y-%m-%d %H:%M}")
    say(f"Folder: {folder}")
    gexe = PE(exe)
    say(f"Legacy.exe: {gexe.arch}, rozmiar {os.path.getsize(exe)} B")
    say("")

    imps = gexe.imports()
    dimps = gexe.delay_imports()
    say("--- Importowane biblioteki (wszystkie) ---")
    for dll in sorted(set(imps) | set(dimps)):
        tag = "  <== KINECT" if is_kinect(dll) else ""
        say(f"  {dll}{tag}")
    say("")

    kin = {}
    for src, label in ((imps, "import"), (dimps, "delay-import")):
        for dll, fl in src.items():
            if is_kinect(dll):
                kin.setdefault(dll, []).extend((label, k, v) for k, v in fl)
    if kin:
        for dll, fl in kin.items():
            say(f"--- Funkcje Kinecta wolane z {dll} ({len(fl)}) ---")
            for label, kind, v in fl:
                say(f"  [{label}] " + (f"{v}" if kind == "name" else f"ORDINAL #{v}"))
            say("")
    else:
        say("--- Gra NIE importuje Kinecta statycznie. Pewnie laduje go dynamicznie (LoadLibrary). ---\n")

    loaders = [n for fl in list(imps.values()) + list(dimps.values()) for k, n in fl if k == "name" and n in ("LoadLibraryA", "LoadLibraryW", "LoadLibraryExA", "LoadLibraryExW", "GetProcAddress")]
    say(f"Dynamiczne ladowanie (LoadLibrary/GetProcAddress) w exe: {'TAK' if loaders else 'nie'}")
    strs = scan_strings(gexe.d)
    say(f"--- Napisy Nui*/Kinect* znalezione w Legacy.exe ({len(strs)}) ---")
    for s in strs:
        say("  " + s)
    say("")

    exports = []
    exp_src = None
    for p, nm in ((k10, "Kinect10.dll"),):
        if p:
            pe = PE(p)
            exports = pe.exports()
            exp_src = nm
            say(f"--- {nm} w folderze gry: {pe.arch}, eksportow: {len(exports)} ---")
            for e in exports:
                say(f"  #{e['ordinal']:<4} {e['name'] or '(bez nazwy)'}" + (f" -> {e['forward']}" if e["forward"] else ""))
            if pe.bits != gexe.bits:
                say(f"  UWAGA: {nm} to {pe.arch}, a Legacy.exe to {gexe.arch}!")
            say("")
    if k20:
        pe = PE(k20)
        say(f"Kinect20.dll w folderze: {pe.arch}, eksportow: {len(pe.exports())} (Kinect v2 - tu nie generujemy zamiennika)")
        say("")

    # jesli brak Kinect10.dll - zbuduj liste z importow exe
    if not exports:
        names = []
        for dll, fl in kin.items():
            if dll.startswith("kinect10"):
                names += [v for _, kind, v in fl if kind == "name"]
        names = sorted(set(names))
        exports = [{"ordinal": i + 1, "name": n, "forward": None} for i, n in enumerate(names)]
        exp_src = "importy Legacy.exe (UWAGA: ordinaly zgadniete!)"
        say("[!] Brak Kinect10.dll w folderze - lista eksportow z importow exe, ordinaly SA ZGADNIETE.")

    outdir = os.path.join(os.getcwd(), "LegacySensor_KinectDLL_out")
    os.makedirs(outdir, exist_ok=True)
    if exports:
        c, unknown = gen_c(exports, gexe.bits)
        open(os.path.join(outdir, "kinect10_stub.c"), "w", encoding="utf-8").write(c)
        open(os.path.join(outdir, "kinect10.def"), "w", encoding="utf-8").write(gen_def(exports))
        open(os.path.join(outdir, "build_mingw.bat"), "w", newline="").write(gen_build(gexe.bits))
        say(f"Wygenerowano zrodla zastepczego Kinect10.dll ({gexe.arch}) na podstawie: {exp_src}")
        if unknown:
            say("[!] x86: nieznana liczba argumentow (stdcall) dla: " + ", ".join(unknown))
            say("    Takie funkcje wymagaja recznego uzupelnienia sygnatur, inaczej gra sie wywroci.")
    else:
        say("[!] Nie ma czego generowac (brak eksportow i importow Kinect10).")

    rp = os.path.join(outdir, "report.txt")
    open(rp, "w", encoding="utf-8").write("\n".join(R))
    json.dump({"arch": gexe.arch, "kinect_imports": {k: [(a, b, c) for a, b, c in v] for k, v in kin.items()},
               "strings": strs, "exports": exports},
              open(os.path.join(outdir, "report.json"), "w", encoding="utf-8"), indent=1)
    say(f"\nRaport zapisany: {rp}")
    input("Nacisnij Enter, zeby zamknac...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
