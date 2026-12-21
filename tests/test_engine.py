import unittest
from engine import Input, Rules, ShiftEngine, Telemetry, decode_buttons, REVERSE

class EngineTests(unittest.TestCase):
    def setUp(self):
        self.engine = ShiftEngine(Rules(require_brake_for_all_reverse=False, brake_hold_ms=0))
        self.t = 0.0
        self.stopped = Telemetry(0, .5, 1)
        self.moving = Telemetry(30, .5, 5)
        self.shift(0)

    def shift(self, gear, sample=None, reverse=False, sixth=False):
        self.t += .01
        inp = Input(gear, reverse, sixth)
        self.engine.update(inp, sample, self.t)
        self.t += .031
        return self.engine.update(inp, sample, self.t)

    def test_normal_gears(self):
        for gear in range(1, 6):
            self.assertEqual(self.shift(gear, self.stopped), gear)
            self.assertEqual(self.shift(0), 0)

    def test_automatic_reverse(self):
        self.assertEqual(self.shift(6, self.stopped), REVERSE)

    def test_sixth_while_moving(self):
        self.assertEqual(self.shift(6, self.moving), 6)

    def test_no_brake(self):
        self.assertEqual(self.shift(6, Telemetry(0, .09, 1)), 6)

    def test_no_telemetry(self):
        self.assertEqual(self.shift(6), 6)

    def test_paused(self):
        self.assertEqual(self.shift(6, Telemetry(0, .5, 1, False)), 6)

    def test_invalid_telemetry(self):
        self.assertEqual(self.shift(6, Telemetry(float('nan'), .5, 1)), 6)

    def test_manual_reverse(self):
        self.assertEqual(self.shift(6, reverse=True), 7)
        self.assertEqual(self.shift(6), 7)

    def test_force_sixth(self):
        self.assertEqual(self.shift(6, self.stopped, sixth=True), 6)

    def test_physical_reverse_priority(self):
        self.assertEqual(self.shift(7, self.moving, sixth=True), 7)

    def test_latched_reverse(self):
        self.assertEqual(self.shift(6, self.stopped), 7)
        self.assertEqual(self.shift(6, self.moving), 7)
        self.assertEqual(self.shift(7), 7)
        self.assertEqual(self.shift(6), 7)
        self.assertEqual(self.shift(0), 0)
        self.assertEqual(self.shift(6, self.moving), 6)

    def test_no_late_reverse(self):
        self.assertEqual(self.shift(6, self.moving), 6)
        self.assertEqual(self.shift(7, self.stopped), 6)

    def test_debounce(self):
        self.shift(6, self.stopped)
        self.t += .001
        self.assertEqual(self.engine.update(Input(0), None, self.t), 7)
        self.t += .015
        self.assertEqual(self.engine.update(Input(6), self.moving, self.t), 7)

    def test_reset_requires_neutral(self):
        self.engine.reset()
        self.assertEqual(self.shift(6, self.stopped), 0)
        self.shift(0)
        self.assertEqual(self.shift(6, self.stopped), 7)

    def test_invalid_multiple_gears(self):
        self.shift(6, self.stopped)
        self.assertEqual(self.engine.update(Input(-1), None, self.t), 0)
        self.assertEqual(self.shift(6, self.stopped), 0)

    def test_manual_only(self):
        self.engine = ShiftEngine(Rules(auto_reverse=False, brake_hold_ms=0))
        self.shift(0)
        self.assertEqual(self.shift(6, self.stopped), 6)

    def test_threshold_exact(self):
        self.assertEqual(self.shift(6, Telemetry(1, 1, 1)), 6)

    def test_both_modifiers(self):
        self.assertEqual(self.shift(6, self.stopped, True, True), 6)

    def test_decode(self):
        gears = list(range(13, 20))
        self.assertEqual(decode_buttons({18, 19}, gears).gear, 7)
        self.assertEqual(decode_buttons({13, 14}, gears).gear, -1)
        self.assertEqual(decode_buttons({18, 2}, gears, 2).force_reverse, True)
        self.assertEqual(decode_buttons({5}, gears).gear, 0)

class BrakeGuardTests(unittest.TestCase):
    def setUp(self):
        self.engine = ShiftEngine(Rules(brake_min=.25))
        self.brake = Telemetry(0, .6, 1)
        self.off = Telemetry(0, 0, 1)
        self.engine.update(Input(0), self.off, 0)
        self.engine.update(Input(0), self.off, .04)

    def hold_brake(self):
        for t in (.05, .10, .15, .20, .25):
            self.engine.update(Input(0), self.brake, t)
        self.assertTrue(self.engine.brake_ready)

    def select(self, inp, telemetry):
        self.engine.update(inp, telemetry, .26)
        return self.engine.update(inp, telemetry, .30)

    def test_auto_requires_sustained_brake(self):
        self.assertEqual(self.select(Input(6), self.brake), 6)

    def test_auto_with_confirmed_brake(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(6), self.brake), 7)
        self.assertEqual(self.engine.update(Input(6), self.off, .35), 7)

    def test_brake_release_before_shift(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(6), self.off), 6)

    def test_physical_reverse_without_brake_blocked(self):
        self.assertEqual(self.select(Input(7), self.off), 0)
        self.assertIn('Reverse blocked', self.engine.reason)

    def test_manual_reverse_without_brake_blocked(self):
        self.assertEqual(self.select(Input(6, force_reverse=True), self.off), 0)

    def test_physical_reverse_with_brake(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(7), self.brake), 7)

    def test_manual_reverse_with_brake(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(6, force_reverse=True), self.brake), 7)

    def test_missing_telemetry_blocks_physical_reverse(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(7), None), 0)

    def test_low_brake_does_not_confirm(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(6), Telemetry(0, .24, 1)), 6)

    def test_sample_gap_resets_confirmation(self):
        self.hold_brake()
        self.engine.update(Input(6), self.brake, .50)
        self.assertEqual(self.engine.update(Input(6), self.brake, .54), 6)

    def test_blocked_reverse_does_not_engage_late(self):
        self.assertEqual(self.select(Input(7), self.off), 0)
        for t in (.35, .40, .45, .50, .55):
            self.assertEqual(self.engine.update(Input(7), self.brake, t), 0)
        self.engine.update(Input(0), self.brake, .60)
        self.engine.update(Input(0), self.brake, .64)
        self.engine.update(Input(7), self.brake, .65)
        self.assertEqual(self.engine.update(Input(7), self.brake, .69), 7)

    def test_opt_out_allows_manual_without_telemetry(self):
        self.engine = ShiftEngine(Rules(require_brake_for_all_reverse=False))
        self.engine.update(Input(0), None, 0)
        self.engine.update(Input(0), None, .04)
        self.assertEqual(self.select(Input(6, force_reverse=True), None), 7)

    def test_clutch_only_engages_reverse_from_either_gate_input(self):
        for gear in (6, 7):
            with self.subTest(gear=gear):
                self.setUp()
                clutch = Telemetry(0, 0, 1, clutch=1)
                self.assertEqual(self.select(Input(gear), clutch), REVERSE)
                self.assertEqual(self.engine.update(Input(gear), self.off, .35), REVERSE)

    def test_clutch_only_requires_live_telemetry_low_speed_and_threshold(self):
        for sample in (None, Telemetry(1, 0, 1, clutch=1),
                       Telemetry(0, 0, 1, live=False, clutch=1),
                       Telemetry(0, 0, 1, clutch=.79),
                       Telemetry(0, 0, 1, clutch=float('nan'))):
            with self.subTest(sample=sample):
                self.setUp()
                self.assertEqual(self.select(Input(6), sample), 6)

    def test_clutch_respects_auto_reverse_and_sixth_override(self):
        clutch = Telemetry(0, 0, 1, clutch=1)
        self.assertEqual(self.select(Input(6, force_sixth=True), clutch), 6)
        self.engine = ShiftEngine(Rules(auto_reverse=False))
        self.engine.update(Input(0), clutch, 0)
        self.engine.update(Input(0), clutch, .04)
        self.assertEqual(self.select(Input(6), clutch), 6)

    def test_force_sixth_still_works(self):
        self.hold_brake()
        self.assertEqual(self.select(Input(6, force_sixth=True), self.brake), 6)

if __name__ == '__main__':
    unittest.main()
