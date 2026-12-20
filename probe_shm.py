import ctypes
from ctypes import wintypes
import math
import struct
import time

FILE_MAP_READ = 0x0004


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


k32 = ctypes.WinDLL("kernel32", use_last_error=True)
k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
k32.OpenFileMappingW.restype = wintypes.HANDLE
k32.MapViewOfFile.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t
]
k32.MapViewOfFile.restype = ctypes.c_void_p
k32.VirtualQuery.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(MEMORY_BASIC_INFORMATION), ctypes.c_size_t
]
k32.VirtualQuery.restype = ctypes.c_size_t
k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
k32.CloseHandle.argtypes = [wintypes.HANDLE]


def snap(name):
    h = k32.OpenFileMappingW(FILE_MAP_READ, False, name)
    if not h:
        return None, ctypes.get_last_error()
    p = k32.MapViewOfFile(h, FILE_MAP_READ, 0, 0, 0)
    if not p:
        err = ctypes.get_last_error()
        k32.CloseHandle(h)
        return None, err
    try:
        mbi = MEMORY_BASIC_INFORMATION()
        k32.VirtualQuery(p, ctypes.byref(mbi), ctypes.sizeof(mbi))
        return ctypes.string_at(p, mbi.RegionSize), 0
    finally:
        k32.UnmapViewOfFile(p)
        k32.CloseHandle(h)


def diff_floats(name, wait_s=4.0):
    a, err = snap(name)
    if a is None:
        print(f"{name}: NOT OPEN (err={err}) - load into Free Roam first")
        return
    print(f"\n=== {name} ({len(a)} bytes) ===")
    print(f"Drive forward ~50 m during the next {wait_s:.0f} seconds...")
    time.sleep(wait_s)
    b, err = snap(name)
    if b is None:
        print(f"{name}: lost handle (err={err})")
        return

    limit = min(len(a), len(b)) - 12
    hits = []
    for off in range(0, limit, 4):
        x1, y1, z1 = struct.unpack_from("<fff", a, off)
        x2, y2, z2 = struct.unpack_from("<fff", b, off)
        if any(not math.isfinite(v) for v in (x1, y1, z1, x2, y2, z2)):
            continue
        horiz = math.hypot(x2 - x1, z2 - z1)
        if (
            max(abs(x1), abs(z1), abs(x2), abs(z2)) < 5e5
            and max(abs(y1), abs(y2)) < 1e4
            and 2.0 < horiz < 500.0
            and abs(y2 - y1) < 25.0
        ):
            hits.append(
                (
                    off,
                    round(horiz, 1),
                    (round(x1, 2), round(y1, 2), round(z1, 2)),
                    (round(x2, 2), round(y2, 2), round(z2, 2)),
                )
            )
    if not hits:
        print("  No moving (x, y, z) float triples found. Make sure the car actually moved.")
    for off, d, p1, p2 in hits[:15]:
        print(f"  offset {off:4d} (moved {d:5.1f} m): {p1} -> {p2}")


diff_floats("Local\\acevo_pmf_graphics", 4.0)
diff_floats("Local\\acevo_pmf_physics", 4.0)