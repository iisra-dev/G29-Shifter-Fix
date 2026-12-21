"""Readers for the documented shared-memory layouts used by other games."""

import struct
from math import hypot, isfinite

from telemetry import WindowsMapping, from_mps


I32 = struct.Struct('<i')
U32 = struct.Struct('<I')
F32 = struct.Struct('<f')
F64 = struct.Struct('<d')
VEC3 = struct.Struct('<3d')
VERSIONS = struct.Struct('<II')
IRSDK_HEADER = struct.Struct('<10i8x')
IRSDK_VARIABLE = struct.Struct('<iii4x32s')
IRSDK_VARIABLE_SIZE = 144
IRSDK_BUFFER = struct.Struct('<ii8x')


def i32(data, offset):
    return I32.unpack_from(data, offset)[0]


def f32(data, offset):
    return F32.unpack_from(data, offset)[0]


def project_cars(data):
    # Project CARS 2 SharedMemory.h, v8+. AMS2 retains this prefix.
    version, _, game_state = struct.unpack_from('<III', data)
    sequence = U32.unpack_from(data, 7320)[0]
    if not 8 <= version <= 14 or game_state != 2 or sequence % 2:
        return None
    return sequence, from_mps(f32(data, 6848), f32(data, 6432), i32(data, 6876), f32(data, 6440))


def raceroom(data):
    # KW Studios r3e.h, packed API 3.6. Verify the driver-array boundary too.
    if struct.unpack_from('<iii', data) != (3, 6, 2008):
        return None
    if any(i32(data, offset) for offset in (20, 24, 28, 36)):
        return None
    return i32(data, 44), from_mps(f32(data, 1392), f32(data, 1512), i32(data, 1408), f32(data, 1520))


def scs(data, game_id):
    # RenCloud scs-sdk-plugin: header at 0, truck ints at 504 and floats at 948.
    if data[0] != 1 or data[4] != 0 or i32(data, 52) != game_id or i32(data, 40) < 10:
        return None
    stamp = struct.unpack_from('<Q', data, 8)[0]
    return stamp, from_mps(f32(data, 948), f32(data, 964), i32(data, 504), f32(data, 968))


# rF2SharedMemoryMapPlugin, packed to 4 bytes. IDs join the scoring and
# telemetry rows because the player need not be first in either array.
RF2_MAX_CARS = 128
RF2_SCORING_OFFSET = 560
RF2_SCORING_STRIDE = 584
RF2_TELEMETRY_OFFSET = 16
RF2_TELEMETRY_STRIDE = 1792
RF2_SCORING_SIZE = RF2_SCORING_OFFSET + RF2_MAX_CARS * RF2_SCORING_STRIDE
RF2_TELEMETRY_SIZE = RF2_TELEMETRY_OFFSET + RF2_MAX_CARS * RF2_TELEMETRY_STRIDE


def rfactor(telemetry, scoring):
    for data in (telemetry, scoring):
        start, end = VERSIONS.unpack_from(data)
        if start != end:
            return None
    if not 1 <= scoring[120] <= 6 or scoring[127] != 1:
        return None
    cars = i32(scoring, 116)
    samples = i32(telemetry, 12)
    if not 1 <= cars <= RF2_MAX_CARS or not 1 <= samples <= RF2_MAX_CARS:
        return None
    player = None
    for offset in range(RF2_SCORING_OFFSET, RF2_SCORING_OFFSET + cars * RF2_SCORING_STRIDE, RF2_SCORING_STRIDE):
        if scoring[offset + 196] == 1 and scoring[offset + 197] == 0:
            player = i32(scoring, offset)
            break
    if player is None:
        return None
    for offset in range(RF2_TELEMETRY_OFFSET, RF2_TELEMETRY_OFFSET + samples * RF2_TELEMETRY_STRIDE, RF2_TELEMETRY_STRIDE):
        if i32(telemetry, offset) != player:
            continue
        stamp = F64.unpack_from(telemetry, offset + 12)[0]
        if not isfinite(stamp):
            return None
        x, _, z = VEC3.unpack_from(telemetry, offset + 184)
        gear = i32(telemetry, offset + 352)
        brake = F64.unpack_from(telemetry, offset + 396)[0]
        clutch = F64.unpack_from(telemetry, offset + 412)[0]
        return (player, stamp), from_mps(hypot(x, z), brake, gear, clutch)
    return None


class SharedReader:
    def __init__(self, specs, decode, factory=WindowsMapping):
        self.specs = specs
        self.decode = decode
        self.factory = factory
        self.maps = []
        self.next_open = 0.0
        self.stamp = self.changed = None
        self.opened = 0.0

    def read(self, now):
        if not self.maps:
            if now < self.next_open:
                return None
            self.next_open = now + 1
            try:
                for name, size in self.specs:
                    self.maps.append(self.factory(name, size))
            except OSError:
                self.close()
                return None
            self.opened = now
        result = self.decode(*self.maps)
        if result is not None:
            stamp, data = result
            if self.stamp is not None and stamp != self.stamp:
                self.changed = now
            self.stamp = stamp
            if data is not None and self.changed is not None and 0 <= now - self.changed <= 0.15:
                return data
        if now - (self.changed if self.changed is not None else self.opened) >= 2:
            self.close()
            self.next_open = now + 0.5
        return None

    def close(self):
        for mapping in self.maps:
            mapping.close()
        self.maps.clear()
        self.stamp = self.changed = None


def fixed_reader(specs, parser, factory=WindowsMapping):
    def decode(*maps):
        pages = [mapping.read() for mapping in maps]
        return parser(*pages) if all(page is not None for page in pages) else None
    return SharedReader(specs, decode, factory)


class IRSDKDecoder:
    """Resolve the live variable headers rather than relying on game offsets."""

    FIELD_TYPES = {
        b'Speed': (4, F32),
        b'Gear': (2, I32),
        b'BrakeRaw': (4, F32),
        b'ClutchRaw': (4, F32),
        b'Brake': (4, F32),
        b'Clutch': (4, F32),
        b'IsOnTrack': (1, struct.Struct('<?')),
        b'IsReplayPlaying': (1, struct.Struct('<?')),
    }

    def __init__(self):
        self.layout = None
        self.fields = {}

    def variable_layout(self, mapping, count, offset, row_size):
        table = mapping.read_at(offset, count * IRSDK_VARIABLE_SIZE)
        if table is None:
            return {}
        found = {}
        for index in range(count):
            kind, field_offset, length, name = IRSDK_VARIABLE.unpack_from(table, index * IRSDK_VARIABLE_SIZE)
            name = name.split(b'\0', 1)[0]
            expected = self.FIELD_TYPES.get(name)
            if expected and kind == expected[0] and length == 1 and 0 <= field_offset <= row_size - expected[1].size:
                found[name] = (expected[1], field_offset)
        return found

    def __call__(self, mapping):
        header = mapping.read_at(0, 112)
        if header is None:
            return None
        version, status, _, _, _, _, count, offset, buffers, row_size = IRSDK_HEADER.unpack_from(header)
        if version != 2 or not status & 1:
            self.layout = None
            return None
        if not 1 <= buffers <= 4 or not 1 <= count <= 4096 or not 1 <= row_size <= 262144:
            return None
        layout = (mapping, count, offset, row_size)
        if layout != self.layout:
            self.fields = self.variable_layout(mapping, count, offset, row_size)
            self.layout = layout
        fields = self.fields
        brake_key = b'BrakeRaw' if b'BrakeRaw' in fields else b'Brake'
        clutch_key = b'ClutchRaw' if b'ClutchRaw' in fields else b'Clutch'
        if not {b'Speed', b'Gear', brake_key, clutch_key, b'IsOnTrack'} <= fields.keys():
            return None
        slots = [IRSDK_BUFFER.unpack_from(header, 48 + i * IRSDK_BUFFER.size) for i in range(buffers)]
        tick, row = max(slots)
        slot = 48 + slots.index((tick, row)) * IRSDK_BUFFER.size
        data = mapping.read_at(row, row_size)
        if data is None or mapping.read_at(slot, 8) != header[slot:slot + 8]:
            return None

        def value(key):
            decoder, at = fields[key]
            return decoder.unpack_from(data, at)[0]

        if not value(b'IsOnTrack') or (b'IsReplayPlaying' in fields and value(b'IsReplayPlaying')):
            return None
        # iRacing reports clutch engagement, the inverse of pedal travel.
        return tick, from_mps(value(b'Speed'), value(brake_key), value(b'Gear'), 1 - value(clutch_key))
