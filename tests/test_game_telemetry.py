import json
import struct
import unittest
from collections import deque
from pathlib import Path

from game_profiles import GAMES
from telemetry import ACReader, EVO_GRAPHICS
from telemetry_shared import (
    IRSDKDecoder, RF2_SCORING_SIZE, RF2_TELEMETRY_SIZE, fixed_reader,
    project_cars, raceroom, rfactor, scs,
)
from telemetry_udp import UDPReader, WRC_CHANNELS, dirt_rally, ea_wrc, forza, outgauge


class Mapping:
    def __init__(self, value):
        self.value = value
        self.closed = False

    def read(self):
        return bytes(self.value)

    def read_at(self, offset, size):
        if 0 <= offset <= len(self.value) - size:
            return bytes(self.value[offset:offset + size])
        return None

    def close(self):
        self.closed = True


class DatagramQueue(deque):
    def recv(self, size):
        if not self:
            raise BlockingIOError
        return self.popleft()


def gauge_packet(car, stamp):
    packet = bytearray(96)
    struct.pack_into('<I4sHBBf', packet, 0, stamp, car, 0, 0, 0, 3.0)
    struct.pack_into('<ff', packet, 52, .25, .75)
    return bytes(packet)


class GameTelemetryTests(unittest.TestCase):
    def assert_sample(self, value, speed, gear, clutch, brake):
        self.assertIsNotNone(value)
        self.assertAlmostEqual(value.speed, speed, places=4)
        self.assertEqual(value.gear, gear)
        self.assertAlmostEqual(value.clutch, clutch, places=5)
        self.assertAlmostEqual(value.brake, brake, places=5)

    def test_profile_catalog_and_connection_type(self):
        self.assertEqual(len(GAMES), 17)
        self.assertEqual(len({game.name for game in GAMES.values()}), len(GAMES))
        for game in GAMES.values():
            if not game.port:
                game.connect(0).close()

    def test_beamng_and_lfs_outgauge(self):
        beamng = gauge_packet(b'beam', 0)
        lfs = gauge_packet(b'XFG\0', 2)
        self.assertIsNone(outgauge(beamng))
        self.assertIsNone(outgauge(lfs, beamng=True))
        self.assert_sample(outgauge(beamng[:92], beamng=True)[1], 10.8, -1, .75, .25)
        stamp, data = outgauge(lfs)
        self.assertEqual(stamp, 2)
        self.assert_sample(data, 10.8, -1, .75, .25)

    def test_udp_freshness_and_paused_packet(self):
        packet = bytearray(324)
        struct.pack_into('<iI', packet, 0, 1, 50)
        packet[317] = 255
        queue = DatagramQueue([bytes(packet)])
        reader = UDPReader(5301, forza)
        reader.sock = queue
        self.assertIsNotNone(reader.read(1))
        queue.append(bytes(packet))
        self.assertIsNone(reader.read(1.16))
        struct.pack_into('<I', packet, 4, 51)
        queue.append(bytes(packet))
        self.assertIsNotNone(reader.read(1.17))
        struct.pack_into('<i', packet, 0, 0)
        queue.append(bytes(packet))
        self.assertIsNone(reader.read(1.18))

    def test_forza_horizon_and_motorsport(self):
        for size, offset, horizon in ((323, 12, True), (324, 12, True), (311, 0, False), (331, 0, False)):
            with self.subTest(size=size):
                packet = bytearray(size)
                struct.pack_into('<iI', packet, 0, 1, 12)
                struct.pack_into('<f', packet, 244 + offset, 6)
                struct.pack_into('<4B', packet, 304 + offset, 51, 204, 0, 255)
                stamp, data = forza(packet, horizon=horizon)
                self.assertEqual(stamp, 12)
                self.assert_sample(data, 21.6, 0, .8, .2)

    def test_dirt_and_ea_wrc(self):
        packet = bytearray(264)
        struct.pack_into('<f', packet, 28, -5)
        struct.pack_into('<fff', packet, 124, .2, .8, 10)
        self.assert_sample(dirt_rally(packet)[1], 18, -1, .8, .2)
        wrc = struct.pack('<QBBBfff', 1, 255, 0, 255, 5, .2, .8)
        self.assert_sample(ea_wrc(wrc)[1], 18, -1, .8, .2)
        self.assertIsNone(ea_wrc(wrc[:-1]))
        instructions = Path(__file__).resolve().parents[1] / 'docs' / 'g29shifterfix.json'
        channels = json.loads(instructions.read_text(encoding='utf-8'))['packets'][0]['channels']
        self.assertEqual(tuple(channels), WRC_CHANNELS)

    def test_evo_uses_its_own_map_and_ignores_spectating(self):
        physics = bytearray(368)
        struct.pack_into('<ifffiiff', physics, 0, 1, 0, .25, 30, 2, 1000, 0, 0)
        struct.pack_into('<f', physics, 364, .75)
        mappings = {
            'acevo_pmf_physics': Mapping(physics),
            'acevo_pmf_graphics': Mapping(EVO_GRAPHICS.pack(1, 2, 10, 20, 10, 20)),
        }
        reader = ACReader(prefix='acevo_pmf', factory=lambda name, size: mappings[name])
        self.assertIsNone(reader.read(0))
        struct.pack_into('<i', physics, 0, 2)
        graphics = mappings['acevo_pmf_graphics']
        graphics.value = EVO_GRAPHICS.pack(2, 2, 10, 20, 10, 20)
        self.assert_sample(reader.read(.05), 0, 2, .75, .25)
        graphics.value = EVO_GRAPHICS.pack(3, 2, 1, 2, 10, 20)
        self.assertIsNone(reader.read(.10))

    def test_pcars_sequence_and_paused_state(self):
        page = bytearray(7324)
        struct.pack_into('<3I', page, 0, 8, 0, 2)
        struct.pack_into('<f', page, 6432, .2)
        struct.pack_into('<f', page, 6440, .8)
        struct.pack_into('<f', page, 6848, 4)
        struct.pack_into('<i', page, 6876, -1)
        self.assert_sample(project_cars(page)[1], 14.4, -1, .8, .2)
        struct.pack_into('<I', page, 7320, 1)
        self.assertIsNone(project_cars(page))
        struct.pack_into('<I', page, 7320, 2)
        struct.pack_into('<I', page, 8, 3)
        self.assertIsNone(project_cars(page))

    def test_raceroom_requires_matching_layout_and_live_state(self):
        page = bytearray(1524)
        struct.pack_into('<iii', page, 0, 3, 6, 2008)
        struct.pack_into('<f', page, 1392, 4)
        struct.pack_into('<i', page, 1408, 2)
        struct.pack_into('<f', page, 1512, .2)
        struct.pack_into('<f', page, 1520, .8)
        self.assert_sample(raceroom(page)[1], 14.4, 2, .8, .2)
        struct.pack_into('<i', page, 28, 1)
        self.assertIsNone(raceroom(page))
        struct.pack_into('<i', page, 28, 0)
        struct.pack_into('<i', page, 4, 5)
        self.assertIsNone(raceroom(page))

    def test_scs_requires_correct_game_and_unpaused_sdk(self):
        page = bytearray(972)
        page[0] = 1
        struct.pack_into('<Q', page, 8, 73)
        struct.pack_into('<i', page, 40, 12)
        struct.pack_into('<i', page, 52, 2)
        struct.pack_into('<i', page, 504, -1)
        struct.pack_into('<f', page, 948, -4)
        struct.pack_into('<ff', page, 964, .2, .8)
        self.assertIsNone(scs(page, 1))
        stamp, data = scs(page, 2)
        self.assertEqual(stamp, 73)
        self.assert_sample(data, 14.4, -1, .8, .2)
        page[4] = 1
        self.assertIsNone(scs(page, 2))

    def test_rfactor_joins_local_player_instead_of_first_car(self):
        telemetry = bytearray(RF2_TELEMETRY_SIZE)
        scoring = bytearray(RF2_SCORING_SIZE)
        struct.pack_into('<i', scoring, 116, 2)
        struct.pack_into('<i', scoring, 560, 11)
        struct.pack_into('<i', scoring, 560 + 584, 20)
        scoring[560 + 584 + 196] = 1
        scoring[120] = 5
        scoring[127] = 1
        struct.pack_into('<i', telemetry, 12, 2)
        struct.pack_into('<i', telemetry, 16, 11)
        car = 16 + 1792
        struct.pack_into('<i', telemetry, car, 20)
        struct.pack_into('<d', telemetry, car + 12, 1.5)
        struct.pack_into('<3d', telemetry, car + 184, 3, 100, -4)
        struct.pack_into('<i', telemetry, car + 352, -1)
        struct.pack_into('<d', telemetry, car + 396, .2)
        struct.pack_into('<d', telemetry, car + 412, .8)
        self.assert_sample(rfactor(telemetry, scoring)[1], 18, -1, .8, .2)
        struct.pack_into('<I', telemetry, 0, 1)
        self.assertIsNone(rfactor(telemetry, scoring))

    def test_irsdk_dynamic_fields_and_inverted_clutch(self):
        page = bytearray(1400)
        fields = ((b'Speed', 4), (b'Gear', 2), (b'BrakeRaw', 4), (b'ClutchRaw', 4),
                  (b'IsOnTrack', 1), (b'IsReplayPlaying', 1))
        struct.pack_into('<10i', page, 0, 2, 1, 60, 0, 0, 0, len(fields), 112, 1, 24)
        struct.pack_into('<ii', page, 48, 10, 1300)
        for index, (name, kind) in enumerate(fields):
            struct.pack_into('<iii4x32s', page, 112 + index * 144, kind, index * 4, 1, name)
        struct.pack_into('<fiff', page, 1300, 5, -1, .2, .2)
        page[1316] = 1
        decoder = IRSDKDecoder()
        mapping = Mapping(page)
        self.assert_sample(decoder(mapping)[1], 18, -1, .8, .2)
        page[1320] = 1
        self.assertIsNone(decoder(mapping))
        struct.pack_into('<i', page, 52, 1390)
        self.assertIsNone(decoder(mapping))

    def test_shared_reader_ignores_stuck_frames_and_closes_maps(self):
        page = Mapping(b'\x01')
        reader = fixed_reader((('test', 1),), lambda data: (data[0], outgauge(gauge_packet(b'XFG\0', 1))[1]),
                              factory=lambda name, size: page)
        self.assertIsNone(reader.read(0))
        page.value = b'\x02'
        self.assertIsNotNone(reader.read(.05))
        self.assertIsNone(reader.read(.21))
        reader.close()
        self.assertTrue(page.closed)


if __name__ == '__main__':
    unittest.main()
