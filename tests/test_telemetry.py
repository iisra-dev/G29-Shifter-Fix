import unittest
from telemetry import Freshness, ACReader, PHYSICS, GRAPHICS

class FakeMapping:
    def __init__(self, value):
        self.value = value
        self.closed = False
    def read(self): return self.value
    def close(self): self.closed = True

class TelemetryTests(unittest.TestCase):
    def test_freshness(self):
        f = Freshness(.5)
        self.assertFalse(f.update((1, 1), 0))
        self.assertFalse(f.update((2, 1), .1))
        self.assertTrue(f.update((3, 2), .2))
        self.assertFalse(f.update((4, 2), .71))

    def test_ac_live_and_pause(self):
        p = FakeMapping(PHYSICS.pack(1, 0, .6, 40, 1, 1000, 0, 0))
        g = FakeMapping(GRAPHICS.pack(1, 2))
        a = ACReader(factory=lambda name, size: p if 'physics' in name else g)
        self.assertIsNone(a.read(0))
        p.value = PHYSICS.pack(2, 0, .6, 40, 1, 1000, 0, 0)
        g.value = GRAPHICS.pack(2, 2)
        self.assertAlmostEqual(a.read(.1).brake, .6)
        g.value = GRAPHICS.pack(3, 3)
        self.assertIsNone(a.read(.2))
        a.close()
        self.assertTrue(p.closed and g.closed)

    def test_stale(self):
        p = FakeMapping(PHYSICS.pack(1, 0, .5, 40, 1, 1000, 0, 0))
        g = FakeMapping(GRAPHICS.pack(1, 2))
        a = ACReader(factory=lambda name, size: p if 'physics' in name else g)
        a.read(0)
        p.value = PHYSICS.pack(2, 0, .5, 40, 1, 1000, 0, 0)
        g.value = GRAPHICS.pack(2, 2)
        self.assertIsNotNone(a.read(.1))
        self.assertIsNone(a.read(.7))

    def test_brake_sample_expires_before_graphics(self):
        p = FakeMapping(PHYSICS.pack(1, 0, .5, 40, 1, 1000, 0, 0))
        g = FakeMapping(GRAPHICS.pack(1, 2))
        a = ACReader(factory=lambda name, size: p if 'physics' in name else g)
        a.read(0)
        p.value = PHYSICS.pack(2, 0, .5, 40, 1, 1000, 0, 0)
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
