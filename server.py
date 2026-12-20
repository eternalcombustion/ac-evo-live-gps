import argparse
import ctypes
from ctypes import wintypes
import datetime
import json
import math
import os
import socket
import struct
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse
from xml.sax.saxutils import escape

if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
    BUNDLE_DIR = sys._MEIPASS
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))
else:
    BUNDLE_DIR = os.path.dirname(os.path.abspath(__file__))
    APP_DIR = BUNDLE_DIR

DATA_DIR = os.path.join(APP_DIR, "data")
STATE_FILE = os.path.join(DATA_DIR, "state.json")

EXTERNAL_OFFSETS_FILE = os.path.join(APP_DIR, "acevo_offsets.json")
BUNDLED_OFFSETS_FILE = os.path.join(BUNDLE_DIR, "acevo_offsets.json")
OFFSETS_FILE = (
    EXTERNAL_OFFSETS_FILE
    if os.path.exists(EXTERNAL_OFFSETS_FILE)
    else BUNDLED_OFFSETS_FILE
)

EXTERNAL_MAP_HTML_FILE = os.path.join(APP_DIR, "map.html")
BUNDLED_MAP_HTML_FILE = os.path.join(BUNDLE_DIR, "map.html")
MAP_HTML_FILE = (
    EXTERNAL_MAP_HTML_FILE
    if os.path.exists(EXTERNAL_MAP_HTML_FILE)
    else BUNDLED_MAP_HTML_FILE
)

os.makedirs(DATA_DIR, exist_ok=True)

FOG_DLAT = 0.000225
FOG_DLON = 0.000350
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


class WindowsTimerResolution:
    def __init__(self, period_ms: int = 1):
        self.period_ms = period_ms
        self.active = False
        self.winmm = None
        if os.name == "nt":
            try:
                self.winmm = ctypes.WinDLL("winmm", use_last_error=True)
                self.winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
                self.winmm.timeBeginPeriod.restype = wintypes.UINT
                self.winmm.timeEndPeriod.argtypes = [wintypes.UINT]
                self.winmm.timeEndPeriod.restype = wintypes.UINT
                if self.winmm.timeBeginPeriod(self.period_ms) == 0:
                    self.active = True
            except Exception:
                self.winmm = None

    def release(self):
        if self.active and self.winmm is not None:
            try:
                self.winmm.timeEndPeriod(self.period_ms)
            except Exception:
                pass
            self.active = False


def _is_valid_latlon(lat: float, lon: float) -> bool:
    return (
        math.isfinite(lat)
        and math.isfinite(lon)
        and -90.0 <= lat <= 90.0
        and -180.0 <= lon <= 180.0
    )


def get_lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


class TwoPointCalibrator:
    def __init__(self, cal: dict, points: list[dict] | None = None):
        self.flip_z = bool(cal.get("flip_z", True))
        z_sign = -1.0 if self.flip_z else 1.0

        pts = []
        if isinstance(points, list) and len(points) >= 2:
            for p in points:
                pts.append(
                    (
                        float(p["lat"]),
                        float(p["lon"]),
                        float(p["x"]),
                        float(p["z"]),
                    )
                )
        else:
            pts = [
                (float(cal["lat1"]), float(cal["lon1"]), float(cal["x1"]), float(cal["z1"])),
                (float(cal["lat2"]), float(cal["lon2"]), float(cal["x2"]), float(cal["z2"])),
            ]

        self.lat1, self.lon1, self.x1, self.z1 = pts[0]
        lat1_r = math.radians(self.lat1)
        self.m_per_deg_lat = (
            111132.92 - 559.82 * math.cos(2 * lat1_r) + 1.175 * math.cos(4 * lat1_r)
        )
        self.m_per_deg_lon = (
            111412.84 * math.cos(lat1_r) - 93.5 * math.cos(3 * lat1_r)
        )

        if len(pts) >= 3:
            num_dot = 0.0
            num_cross = 0.0
            den = 0.0
            samples = []
            for lat, lon, x, z in pts:
                east = (lon - self.lon1) * self.m_per_deg_lon
                north = (lat - self.lat1) * self.m_per_deg_lat
                gx = x - self.x1
                gz = (z - self.z1) * z_sign
                num_dot += gx * east + gz * north
                num_cross += gx * north - gz * east
                den += gx * gx + gz * gz
                samples.append((lat, lon, gx, gz, east, north))

            if den < 1.0:
                raise ValueError("Calibration points must be far apart in game meters.")

            self.scale = num_dot / den
            self.theta = math.atan2(num_cross, num_dot)
            self.cos_t = math.cos(self.theta)
            self.sin_t = math.sin(self.theta)

            max_err_m = 0.0
            for _, _, gx, gz, east, north in samples:
                pred_e = self.scale * (gx * self.cos_t - gz * self.sin_t)
                pred_n = self.scale * (gx * self.sin_t + gz * self.cos_t)
                err_m = math.hypot(pred_e - east, pred_n - north)
                if err_m > max_err_m:
                    max_err_m = err_m

            print(
                f"[Calibration] {len(pts)}-pt LS scale={self.scale:.4f}, "
                f"rot={math.degrees(self.theta):.2f} deg, flip_z={self.flip_z}, "
                f"max_err={max_err_m:.1f} m"
            )
        else:
            lat2, lon2, x2, z2 = pts[1]
            gx = x2 - self.x1
            gz = (z2 - self.z1) * z_sign
            ex = (lon2 - self.lon1) * self.m_per_deg_lon
            ny = (lat2 - self.lat1) * self.m_per_deg_lat

            dist_game = math.hypot(gx, gz)
            if dist_game < 1.0:
                raise ValueError("Calibration points must be far apart in game meters.")

            self.scale = math.hypot(ex, ny) / dist_game
            self.theta = math.atan2(ny, ex) - math.atan2(gz, gx)
            self.cos_t = math.cos(self.theta)
            self.sin_t = math.sin(self.theta)
            print(
                f"[Calibration] 2-pt scale={self.scale:.4f}, "
                f"rot={math.degrees(self.theta):.2f} deg, flip_z={self.flip_z}"
            )

    def game_to_latlon(self, x: float, z: float):
        dx = x - self.x1
        dz = (z - self.z1) * (-1.0 if self.flip_z else 1.0)
        east = self.scale * (dx * self.cos_t - dz * self.sin_t)
        north = self.scale * (dx * self.sin_t + dz * self.cos_t)
        return self.lat1 + north / self.m_per_deg_lat, self.lon1 + east / self.m_per_deg_lon


class DemoSource:
    def __init__(self):
        self.t = 0.0
        self.center_lat = 50.3430
        self.center_lon = 6.9560
        self.last_lat = None
        self.last_lon = None
        self.last_t = None

    def read(self):
        now = time.monotonic()
        if self.last_t is None:
            self.last_t = now
        dt = max(0.001, now - self.last_t)
        self.last_t = now
        self.t += dt * 0.09

        lat = self.center_lat + 0.0110 * math.sin(self.t) + 0.0025 * math.sin(3 * self.t)
        lon = self.center_lon + 0.0170 * math.cos(self.t) + 0.0030 * math.cos(2 * self.t)

        if self.last_lat is None:
            speed_mps, heading = 0.0, 0.0
        else:
            dlat_m = (lat - self.last_lat) * 111132.0
            dlon_m = (lon - self.last_lon) * (111412.0 * math.cos(math.radians(lat)))
            dist = math.hypot(dlat_m, dlon_m)
            speed_mps = dist / dt
            heading = (math.degrees(math.atan2(dlon_m, dlat_m)) + 360.0) % 360.0

        self.last_lat, self.last_lon = lat, lon
        return {
            "lat": lat,
            "lon": lon,
            "alt": 520.0 + 35.0 * math.sin(self.t * 1.7),
            "speed_mps": speed_mps,
            "heading": heading,
            "connected": True,
            "source": "demo",
        }


class AcEvoShmSource:
    def __init__(self, config_path: str):
        with open(config_path, "r", encoding="utf-8") as f:
            self.cfg = json.load(f)
        self.cal = TwoPointCalibrator(
            self.cfg["calibration"],
            self.cfg.get("calibration_points"),
        )
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        self.k32.OpenFileMappingW.restype = wintypes.HANDLE
        self.k32.MapViewOfFile.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t
        ]
        self.k32.MapViewOfFile.restype = ctypes.c_void_p
        self.k32.VirtualQuery.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(MEMORY_BASIC_INFORMATION),
            ctypes.c_size_t,
        ]
        self.k32.VirtualQuery.restype = ctypes.c_size_t
        self.k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        self.k32.CloseHandle.argtypes = [wintypes.HANDLE]

        self.handles = {}
        self.ptrs = {}
        self.sizes = {}
        self.last_pos = None
        self.last_ts = None
        self.last_heading = 0.0

    def _open_mapping(self, name: str):
        if name in self.ptrs:
            return self.ptrs[name], self.sizes[name]
        h = self.k32.OpenFileMappingW(FILE_MAP_READ, False, name)
        if not h:
            return None, 0
        ptr = self.k32.MapViewOfFile(h, FILE_MAP_READ, 0, 0, 0)
        if not ptr:
            self.k32.CloseHandle(h)
            return None, 0
        mbi = MEMORY_BASIC_INFORMATION()
        queried = self.k32.VirtualQuery(ptr, ctypes.byref(mbi), ctypes.sizeof(mbi))
        size = int(mbi.RegionSize) if queried and mbi.RegionSize else 0
        self.handles[name] = h
        self.ptrs[name] = ptr
        self.sizes[name] = size
        print(f"[SHM] Connected read-only to {name} ({size} bytes)")
        return ptr, size

    def _read_f32(self, ptr: int | None, size: int, offset, min_v: float, max_v: float):
        if not ptr or offset is None:
            return None
        off = int(offset)
        if off < 0 or off + 4 > size:
            return None
        val = struct.unpack_from("<f", ctypes.string_at(ptr + off, 4), 0)[0]
        if not math.isfinite(val) or not (min_v <= val <= max_v):
            return None
        return val

    def read(self):
        g_ptr, g_size = self._open_mapping("Local\\acevo_pmf_graphics")
        p_ptr, p_size = self._open_mapping("Local\\acevo_pmf_physics")
        if not g_ptr:
            return None

        g_off = self.cfg["graphics"]
        pos_off = int(g_off["car_coordinates_offset"])
        if pos_off < 0 or pos_off + 12 > g_size:
            return None
        x, y, z = struct.unpack_from("<fff", ctypes.string_at(g_ptr + pos_off, 12), 0)

        if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
            return None
        if abs(x) < 1e-3 and abs(z) < 1e-3:
            return None
        if abs(x) > 1e6 or abs(z) > 1e6 or abs(y) > 1e5:
            return None

        lat, lon = self.cal.game_to_latlon(x, z)
        if not _is_valid_latlon(lat, lon):
            return None

        now = time.monotonic()

        p_off = self.cfg.get("physics", {})
        speed_mps = None

        mps_val = self._read_f32(p_ptr, p_size, p_off.get("speed_mps_offset"), 0.0, 160.0)
        if mps_val is not None:
            speed_mps = mps_val
        else:
            kmh_val = self._read_f32(p_ptr, p_size, p_off.get("speed_kmh_offset"), 0.0, 576.0)
            if kmh_val is not None:
                speed_mps = kmh_val / 3.6

        heading = self.last_heading
        raw_h = self._read_f32(p_ptr, p_size, p_off.get("heading_rad_offset"), -100.0, 100.0)
        if raw_h is not None:
            rot_deg = math.degrees(self.cal.theta)
            heading = (
                math.degrees(raw_h) + float(p_off.get("heading_bias_deg", 0.0)) - rot_deg
            ) % 360.0
        elif self.last_pos is not None:
            dlat_m = (lat - self.last_pos[0]) * 111132.0
            dlon_m = (lon - self.last_pos[1]) * (111412.0 * math.cos(math.radians(lat)))
            if math.hypot(dlat_m, dlon_m) > 0.25:
                heading = (math.degrees(math.atan2(dlon_m, dlat_m)) + 360.0) % 360.0

        if speed_mps is None:
            speed_mps = 0.0
            allow_fallback = bool(p_off.get("allow_position_speed_fallback", False))
            max_fallback_mps = float(p_off.get("speed_fallback_max_mps", 140.0))
            if allow_fallback and self.last_pos is not None and self.last_ts is not None:
                dt = now - self.last_ts
                if dt >= 0.2:
                    dist_m = haversine_m(self.last_pos[0], self.last_pos[1], lat, lon)
                    if dist_m > 0.5:
                        speed_mps = min(max_fallback_mps, dist_m / dt)

        self.last_pos = (lat, lon)
        self.last_ts = now
        self.last_heading = heading

        return {
            "lat": lat,
            "lon": lon,
            "alt": y,
            "speed_mps": speed_mps,
            "heading": heading,
            "connected": True,
            "source": "acevo",
        }


class AppState:
    def __init__(self):
        self.lock = threading.Lock()
        self.pose = {
            "lat": 50.346006,
            "lon": 6.965698,
            "alt": 0.0,
            "speed_mps": 0.0,
            "speed_kmh": 0.0,
            "heading": 0.0,
            "connected": False,
            "source": "waiting",
            "ts": 0.0,
            "seq": 0,
        }
        self.segments = []
        self.fog = set()
        self.trip_m = 0.0
        self.total_m = 0.0
        self.top_kmh = 0.0
        self.drive_s = 0.0
        self.high_speed_streak = 0
        self.last_valid_ts = None
        self.last_valid_pos = None
        self._sample_times = []
        self.actual_hz = 0.0
        self._save_lock = threading.Lock()
        self._save_thread = None
        self._load()

    def _load(self):
        if not os.path.exists(STATE_FILE):
            return
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            clean_segments = []
            for seg in data.get("segments", []):
                clean_seg = [
                    pt for pt in seg
                    if isinstance(pt, list)
                    and len(pt) >= 3
                    and _is_valid_latlon(float(pt[0]), float(pt[1]))
                ]
                if clean_seg:
                    clean_segments.append(clean_seg)
            self.segments = clean_segments
            self.fog = {
                tuple(c) for c in data.get("fog", [])
                if isinstance(c, (list, tuple)) and len(c) == 2
            }
            self.trip_m = float(data.get("trip_m", 0.0))
            self.total_m = float(data.get("total_m", 0.0))
            self.top_kmh = float(data.get("top_kmh", 0.0))
            self.drive_s = float(data.get("drive_s", 0.0))
        except Exception as e:
            print(f"[State] Could not load state.json: {e}")

    def _write_payload(self, payload_json: str):
        tmp = STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(payload_json)
        os.replace(tmp, STATE_FILE)

    def save(self, async_write: bool = True):
        with self.lock:
            payload = {
                "segments": self.segments,
                "fog": list(self.fog),
                "trip_m": self.trip_m,
                "total_m": self.total_m,
                "top_kmh": self.top_kmh,
                "drive_s": self.drive_s,
            }
        raw = json.dumps(payload)
        if not async_write:
            self._write_payload(raw)
            return

        with self._save_lock:
            if self._save_thread is not None and self._save_thread.is_alive():
                return
            self._save_thread = threading.Thread(
                target=self._write_payload, args=(raw,), daemon=True
            )
            self._save_thread.start()

    def _reveal_line(self, lat1: float, lon1: float, lat2: float, lon2: float):
        steps = max(1, int(haversine_m(lat1, lon1, lat2, lon2) / 12.0))
        for i in range(steps + 1):
            t = i / steps
            la = lat1 + (lat2 - lat1) * t
            lo = lon1 + (lon2 - lon1) * t
            self.fog.add((int(round(la / FOG_DLAT)), int(round(lo / FOG_DLON))))

    def ingest(self, sample: dict | None):
        now_wall = time.time()
        now_mono = time.monotonic()
        with self.lock:
            self._sample_times.append(now_mono)
            cutoff = now_mono - 2.0
            while self._sample_times and self._sample_times[0] < cutoff:
                self._sample_times.pop(0)
            if len(self._sample_times) >= 2:
                span = self._sample_times[-1] - self._sample_times[0]
                if span > 0:
                    self.actual_hz = (len(self._sample_times) - 1) / span

            if sample is None:
                self.pose["connected"] = False
                return

            lat = float(sample["lat"])
            lon = float(sample["lon"])
            speed_mps = float(sample["speed_mps"])
            raw_heading = float(sample["heading"])
            raw_alt = float(sample.get("alt", 0.0))

            if not _is_valid_latlon(lat, lon) or not math.isfinite(speed_mps):
                self.pose["connected"] = False
                return

            speed_mps = max(0.0, speed_mps)
            speed_kmh = speed_mps * 3.6
            heading = (raw_heading % 360.0) if math.isfinite(raw_heading) else 0.0
            alt = raw_alt if math.isfinite(raw_alt) else 0.0
            next_seq = int(self.pose.get("seq", 0)) + 1

            self.pose = {
                "lat": lat,
                "lon": lon,
                "alt": alt,
                "speed_mps": speed_mps,
                "speed_kmh": speed_kmh,
                "heading": heading,
                "connected": True,
                "source": sample.get("source", "acevo"),
                "ts": now_wall,
                "seq": next_seq,
            }

            if self.last_valid_pos is None or self.last_valid_ts is None:
                self.last_valid_pos = (lat, lon)
                self.last_valid_ts = now_wall
                self.segments.append([[lat, lon, now_wall]])
                self.fog.add((int(round(lat / FOG_DLAT)), int(round(lon / FOG_DLON))))
                return

            dt = now_wall - self.last_valid_ts
            if dt <= 0.01:
                return

            dist_m = haversine_m(self.last_valid_pos[0], self.last_valid_pos[1], lat, lon)
            implied_mps = dist_m / dt

            if dist_m > 220.0 or implied_mps > 175.0:
                if not self.segments or self.segments[-1]:
                    self.segments.append([[lat, lon, now_wall]])
                self.last_valid_pos = (lat, lon)
                self.last_valid_ts = now_wall
                return

            tol = max(18.0, speed_mps * 0.45) if speed_mps > 55.0 else max(12.0, speed_mps * 0.65)
            consistent = (dist_m > 1.0) and (abs(implied_mps - speed_mps) < tol)
            if consistent:
                self.trip_m += dist_m
                self.total_m += dist_m
                self.drive_s += dt
                self._reveal_line(self.last_valid_pos[0], self.last_valid_pos[1], lat, lon)
                if not self.segments:
                    self.segments.append([])
                prev = self.segments[-1][-1] if self.segments[-1] else None
                if prev is None or haversine_m(prev[0], prev[1], lat, lon) >= 3.0:
                    self.segments[-1].append([lat, lon, now_wall])
                if speed_kmh > self.top_kmh:
                    self.high_speed_streak += 1
                    if self.high_speed_streak >= 25:
                        self.top_kmh = speed_kmh
                else:
                    self.high_speed_streak = 0
                self.last_valid_pos = (lat, lon)
                self.last_valid_ts = now_wall
            else:
                self.high_speed_streak = 0
                if speed_mps < 0.5:
                    self.last_valid_ts = now_wall

    def summary_pose(self) -> dict:
        with self.lock:
            out = dict(self.pose)
            out["actual_hz"] = round(self.actual_hz, 1)
            out["trip_km"] = round(self.trip_m / 1000.0, 3)
            out["total_km"] = round(self.total_m / 1000.0, 3)
            out["top_kmh"] = round(self.top_kmh, 1)
            out["drive_s"] = round(self.drive_s, 1)
            out["fog_cells"] = len(self.fog)
            out["fog_km2"] = round(len(self.fog) * (25.0 * 25.0) / 1_000_000.0, 3)
            return out

    def full_state(self) -> dict:
        with self.lock:
            return {
                "segments": [[[p[0], p[1]] for p in seg] for seg in self.segments if len(seg) > 1],
                "fog": list(self.fog),
                "fog_dlat": FOG_DLAT,
                "fog_dlon": FOG_DLON,
            }

    def reset_trip(self):
        with self.lock:
            self.segments = []
            self.trip_m = 0.0
            self.top_kmh = 0.0
            self.drive_s = 0.0
            self.last_valid_pos = None
        self.save(async_write=False)

    def reset_fog(self):
        with self.lock:
            self.fog = set()
        self.save(async_write=False)

    def export_gpx(self) -> str:
        with self.lock:
            segs = list(self.segments)
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<gpx version="1.1" creator="ACEvoLiveGPS" xmlns="http://www.topografix.com/GPX/1/1">',
            '  <trk><name>AC EVO Eifel Drive</name>',
        ]
        for seg in segs:
            if not seg:
                continue
            lines.append("    <trkseg>")
            for lat, lon, ts in seg:
                iso = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                lines.append(f'      <trkpt lat="{lat:.7f}" lon="{lon:.7f}"><time>{escape(iso)}</time></trkpt>')
            lines.append("    </trkseg>")
        lines.append("  </trk></gpx>")
        return "\n".join(lines)

    def export_kml(self) -> str:
        with self.lock:
            segs = list(self.segments)
        lines = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>AC EVO Eifel Drive</name>',
        ]
        for idx, seg in enumerate(segs):
            if len(seg) < 2:
                continue
            coords = " ".join(f"{lon:.7f},{lat:.7f},0" for lat, lon, _ in seg)
            lines.append(
                f"<Placemark><name>Segment {idx + 1}</name>"
                f"<LineString><tessellate>1</tessellate><coordinates>{coords}</coordinates></LineString>"
                f"</Placemark>"
            )
        lines.append("</Document></kml>")
        return "\n".join(lines)


STATE = AppState()


class LowLatencyThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_activate(self):
        super().server_activate()
        try:
            self.socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def setup(self):
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def _send(self, status: int, content_type: str, body: bytes, extra_headers=None):
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _stream_sse(self, target_hz: float):
        interval = 1.0 / max(1.0, min(60.0, target_hz))
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            last_seq = -1
            while True:
                pose = STATE.summary_pose()
                seq = pose.get("seq", 0)
                if seq != last_seq:
                    last_seq = seq
                    frame = f"data: {json.dumps(pose)}\n\n".encode("utf-8")
                    self.wfile.write(frame)
                    self.wfile.flush()
                time.sleep(interval)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path in ("/", "/pose"):
            self._send(200, "application/json", json.dumps(STATE.summary_pose()).encode("utf-8"))
        elif path == "/stream":
            qs = parse_qs(parsed.query)
            hz = float(qs.get("hz", [self.server.stream_hz])[0])
            self._stream_sse(hz)
        elif path == "/state":
            self._send(200, "application/json", json.dumps(STATE.full_state()).encode("utf-8"))
        elif path == "/map":
            with open(MAP_HTML_FILE, "rb") as f:
                self._send(200, "text/html; charset=utf-8", f.read())
        elif path == "/export.gpx":
            self._send(
                200,
                "application/gpx+xml",
                STATE.export_gpx().encode("utf-8"),
                {"Content-Disposition": 'attachment; filename="acevo_drive.gpx"'},
            )
        elif path == "/export.kml":
            self._send(
                200,
                "application/vnd.google-earth.kml+xml",
                STATE.export_kml().encode("utf-8"),
                {"Content-Disposition": 'attachment; filename="acevo_drive.kml"'},
            )
        else:
            self._send(404, "text/plain", b"Not found")

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/reset_trip":
            STATE.reset_trip()
            self._send(200, "application/json", b'{"ok":true}')
        elif path == "/reset_fog":
            STATE.reset_fog()
            self._send(200, "application/json", b'{"ok":true}')
        else:
            self._send(404, "text/plain", b"Not found")

    def log_message(self, format, *args):
        return


def telemetry_loop(source, stop_event: threading.Event, target_hz: float):
    period = 1.0 / max(1.0, target_hz)
    next_tick = time.monotonic()
    last_save = next_tick
    while not stop_event.is_set():
        loop_start = time.monotonic()
        try:
            STATE.ingest(source.read())
        except Exception as e:
            print(f"[Telemetry] Error: {e}")

        if loop_start - last_save > 10.0:
            STATE.save(async_write=True)
            last_save = loop_start

        next_tick += period
        now = time.monotonic()
        if next_tick < now:
            next_tick = now + period
        remaining = next_tick - now
        if remaining > 0.002:
            time.sleep(remaining - 0.001)
        while time.monotonic() < next_tick and not stop_event.is_set():
            pass


def main():
    parser = argparse.ArgumentParser(description="Standalone AC EVO Live GPS Server")
    parser.add_argument("--demo", action="store_true", help="Run simulated Eifel loop without AC EVO")
    parser.add_argument("--port", type=int, default=47700, help="HTTP port (default 47700)")
    parser.add_argument("--hz", type=float, default=75.0, help="SHM poll rate in Hz (default 75)")
    parser.add_argument("--stream-hz", type=float, default=60.0, help="SSE stream cap in Hz (default 60)")
    args = parser.parse_args()

    if args.demo:
        source = DemoSource()
        mode = "DEMO (simulated Eifel loop)"
    else:
        if not os.path.exists(OFFSETS_FILE):
            raise SystemExit(
                f"Missing {OFFSETS_FILE}. Run with --demo first, or create it using probe_shm.py."
            )
        source = AcEvoShmSource(OFFSETS_FILE)
        mode = "AC EVO shared memory (read-only)"

    timer_res = WindowsTimerResolution(1)
    lan_ip = get_lan_ip()
    print("=" * 60)
    print(f" Mode:              {mode} @ {args.hz:.0f} Hz target")
    print(f" Offsets file:      {OFFSETS_FILE}")
    print(f" Saved state:       {STATE_FILE}")
    print(f" Phone app address: {lan_ip}:{args.port}")
    print(f" Live map (LAN):    http://{lan_ip}:{args.port}/map")
    print(f" SSE stream:        http://{lan_ip}:{args.port}/stream?hz={args.stream_hz:.0f}")
    print(f" OBS overlay:       http://127.0.0.1:{args.port}/map?obs=1&stats=1")
    print(f" Export GPX / KML:  http://{lan_ip}:{args.port}/export.gpx  |  /export.kml")
    print("=" * 60)

    stop_event = threading.Event()
    t = threading.Thread(target=telemetry_loop, args=(source, stop_event, args.hz), daemon=True)
    t.start()

    server = LowLatencyThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    server.stream_hz = args.stream_hz
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        stop_event.set()
        STATE.save(async_write=False)
        server.server_close()
        timer_res.release()


if __name__ == "__main__":
    main()