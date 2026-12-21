"""Read-only Windows shared memory and Assetto Corsa readers."""
import ctypes as C
import struct
import os
from engine import Telemetry

# SPageFilePhysics: read through the clutch pedal field at byte 364.
PHYSICS = struct.Struct('<ifffiiff332xf')  # packet through speed, padding, clutch
GRAPHICS = struct.Struct('<ii')      # packet, status
EVO_GRAPHICS = struct.Struct('<ii4Q')  # also includes the focused and local car IDs


def from_mps(speed, brake, gear, clutch):
    if not (-32 <= gear <= 32 and 0 <= clutch <= 1.001):
        return None
    data = Telemetry(abs(speed) * 3.6, brake, gear, clutch=clutch)
    return data if data.valid() else None

class Freshness:
    def __init__(self, timeout=0.5):
        self.timeout = timeout
        self.reset()

    def reset(self):
        self.previous = [None, None]
        self.changed = [None, None]

    def update(self, packets, now):
        for i, packet in enumerate(packets):
            if self.previous[i] is not None and packet != self.previous[i]:
                self.changed[i] = now
            self.previous[i] = packet
        return all(t is not None and 0 <= now - t <= self.timeout for t in self.changed)

class WindowsMapping:
    def __init__(self, name, size):
        if os.name != 'nt':
            raise OSError('Windows shared memory only')
        from ctypes import wintypes as W
        self.api = C.WinDLL('kernel32', use_last_error=True)
        self.api.OpenFileMappingW.argtypes = [W.DWORD, W.BOOL, W.LPCWSTR]
        self.api.OpenFileMappingW.restype = W.HANDLE
        self.api.MapViewOfFile.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.DWORD, C.c_size_t]
        self.api.MapViewOfFile.restype = C.c_void_p
        self.api.UnmapViewOfFile.argtypes = [C.c_void_p]
        self.api.UnmapViewOfFile.restype = W.BOOL
        self.api.CloseHandle.argtypes = [W.HANDLE]
        self.api.CloseHandle.restype = W.BOOL
        self.handle = self.api.OpenFileMappingW(4, False, name)  # FILE_MAP_READ
        if not self.handle:
            raise C.WinError(C.get_last_error())
        self.ptr = self.api.MapViewOfFile(self.handle, 4, 0, 0, size)
        self.size = size
        if not self.ptr:
            error = C.get_last_error()
            self.close()
            raise C.WinError(error)
        if not size:
            # A variable-layout map reports its offsets in a header. Query the
            # mapped extent before using any offset supplied by the game.
            class MemoryRegion(C.Structure):
                _fields_ = [
                    ('base', C.c_void_p), ('allocation_base', C.c_void_p),
                    ('allocation_protect', W.DWORD), ('size', C.c_size_t),
                    ('state', W.DWORD), ('protect', W.DWORD), ('type', W.DWORD),
                ]

            region = MemoryRegion()
            self.api.VirtualQuery.argtypes = [C.c_void_p, C.POINTER(MemoryRegion), C.c_size_t]
            self.api.VirtualQuery.restype = C.c_size_t
            if not self.api.VirtualQuery(self.ptr, C.byref(region), C.sizeof(region)):
                error = C.get_last_error()
                self.close()
                raise C.WinError(error)
            self.size = region.size

    def read_at(self, offset, size):
        if offset < 0 or size < 0 or offset + size > self.size:
            return None
        return C.string_at(self.ptr + offset, size)

    def read(self):
        # Double read to reduce the chance of torn updates. Not an atomic snapshot.
        for _ in range(3):
            first = C.string_at(self.ptr, self.size)
            second = C.string_at(self.ptr, self.size)
            if first == second:
                return first
        return None

    def close(self):
        if self.ptr:
            self.api.UnmapViewOfFile(self.ptr)
            self.ptr = None
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None

class ACReader:
    def __init__(self, timeout=0.5, factory=WindowsMapping, prefix='acpmf'):
        self.factory = factory
        self.freshness = Freshness(timeout)
        self.physics = self.graphics = None
        self.next_open = 0.0
        self.last_live = None
        self.prefix = prefix
        self.graphics_layout = EVO_GRAPHICS if prefix == 'acevo_pmf' else GRAPHICS

    def close(self):
        for mapping in (self.physics, self.graphics):
            if mapping is not None:
                mapping.close()
        self.physics = self.graphics = None
        self.freshness.reset()
        self.last_live = None

    def read(self, now):
        if self.physics is None:
            if now < self.next_open:
                return None
            self.next_open = now + 1.0
            try:
                self.physics = self.factory(f'{self.prefix}_physics', PHYSICS.size)
                self.graphics = self.factory(f'{self.prefix}_graphics', self.graphics_layout.size)
            except OSError:
                self.close()
                return None
        p, g = self.physics.read(), self.graphics.read()
        if p is None or g is None:
            return None
        packet, _, brake, _, gear, _, _, speed, clutch = PHYSICS.unpack(p)
        graphics_packet, status, *car_ids = self.graphics_layout.unpack(g)
        fresh = self.freshness.update((packet, graphics_packet), now)
        # Pedal decisions need a tighter freshness limit than the graphics page.
        physics_changed = self.freshness.changed[0]
        physics_recent = physics_changed is not None and 0 <= now - physics_changed <= 0.1
        local_car = not car_ids or car_ids[:2] == car_ids[2:]
        if status != 2 or not local_car or not fresh or not physics_recent:
            if self.last_live is None:
                self.last_live = now
            elif now - self.last_live > 2.0:
                # Drop handles so a restarted game can create fresh mappings.
                self.close()
                self.next_open = now + 0.5
            return None
        self.last_live = now
        sample = Telemetry(abs(speed), brake, gear, clutch=clutch)
        return sample if sample.valid() else None
