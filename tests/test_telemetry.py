import struct
import unittest
from telemetry import Freshness, ACReader, GRAPHICS

class FakeMapping:
    def __init__(self, value):
        self.value = value
        self.closed = False
    def read(self): return self.value
    def close(self): self.closed = True

def physics_packet(packet, brake, clutch=0):
    data = bytearray(368)
    struct.pack_into('<ifffiiff', data, 0, packet, 0, brake, 40, 1, 1000, 0, 0)
    struct.pack_into('<f', data, 364, clutch)
    return bytes(data)


class TelemetryTests(unittest.TestCase):
    def test_freshness(self):
        f = Freshness(.5)
        self.assertFalse(f.update((1, 1), 0))
        self.assertFalse(f.update((2, 1), .1))
        self.assertTrue(f.update((3, 2), .2))
        self.assertFalse(f.update((4, 2), .71))

    def test_ac_live_and_pause(self):
        p = FakeMapping(physics_packet(1, .6))
        g = FakeMapping(GRAPHICS.pack(1, 2))
        a = ACReader(factory=lambda name, size: p if 'physics' in name else g)
        self.assertIsNone(a.read(0))
        p.value = physics_packet(2, .6, clutch=.9)
        g.value = GRAPHICS.pack(2, 2)
        sample = a.read(.1)
        self.assertAlmostEqual(sample.brake, .6)
        self.assertAlmostEqual(sample.clutch, .9)
        g.value = GRAPHICS.pack(3, 3)
        self.assertIsNone(a.read(.2))
        a.close()
        self.assertTrue(p.closed and g.closed)

    def test_stale(self):
        p = FakeMapping(physics_packet(1, .5))
        g = FakeMapping(GRAPHICS.pack(1, 2))
        a = ACReader(factory=lambda name, size: p if 'physics' in name else g)
        a.read(0)
        p.value = physics_packet(2, .5)
        g.value = GRAPHICS.pack(2, 2)
        self.assertIsNotNone(a.read(.1))
        self.assertIsNone(a.read(.7))

    def test_brake_sample_expires_before_graphics(self):
        p = FakeMapping(physics_packet(1, .5))
        g = FakeMapping(GRAPHICS.pack(1, 2))
        a = ACReader(factory=lambda name, size: p if 'physics' in name else g)
        a.read(0)
        p.value = physics_packet(2, .5)
        g.value = GRAPHICS.pack(2, 2)
        self.assertIsNotNone(a.read(.1))
        g.value = GRAPHICS.pack(3, 2)
        self.assertIsNone(a.read(.21))

    def test_mapping_absent(self):
        def fail(name, size): raise OSError('not found')
        a = ACReader(factory=fail)
        self.assertIsNone(a.read(0))
        self.assertIsNone(a.read(.5))

if __name__ == '__main__':
    unittest.main()
