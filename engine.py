"""Pure hybrid shift logic; independent of Windows and hardware."""
from dataclasses import dataclass
from math import isfinite

NEUTRAL, REVERSE, INVALID = 0, 7, -1

@dataclass(frozen=True)
class Rules:
    speed_limit: float = 1.0
    brake_min: float = 0.10
    debounce_ms: int = 30
    auto_reverse: bool = True
    require_brake_for_all_reverse: bool = True
    brake_hold_ms: int = 150
    clutch_min: float = 0.80

@dataclass(frozen=True)
class Telemetry:
    speed: float
    brake: float
    gear: int
    live: bool = True
    clutch: float = 0.0

    def valid(self):
        return (self.live and isfinite(self.speed) and isfinite(self.brake)
                and 0 <= self.speed < 1000 and 0 <= self.brake <= 1.001)

@dataclass(frozen=True)
class Input:
    gear: int = NEUTRAL
    force_reverse: bool = False
    force_sixth: bool = False


def decode_buttons(pressed, gear_buttons, reverse_button=0, sixth_button=0):
    """All button numbers are 1-based. Simultaneous 6/R is physical R."""
    gears = {i for i, button in enumerate(gear_buttons, 1) if button in pressed}
    if gears == {6, 7}:
        gears = {7}
    gear = next(iter(gears)) if len(gears) == 1 else INVALID if gears else NEUTRAL
    return Input(gear, bool(reverse_button and reverse_button in pressed),
                 bool(sixth_button and sixth_button in pressed))


class ShiftEngine:
    def __init__(self, rules=Rules()):
        self.rules = rules
        self.reset()

    def reset(self):
        self.output = NEUTRAL
        self.reason = 'Waiting for stable neutral'
        self.armed = False
        self.stable = None
        self.candidate = None
        self.since = 0.0
        self.brake_since = None
        self.last_brake_sample = None
        self.brake_ready = False

    def update(self, inp, telemetry, now):
        # Require a continuous, recent sequence of above-threshold brake readings.
        telemetry_live = telemetry is not None and telemetry.valid()
        valid_brake = telemetry_live and telemetry.brake >= self.rules.brake_min
        if valid_brake:
            if (self.brake_since is None or self.last_brake_sample is None
                    or not 0 <= now - self.last_brake_sample <= 0.1):
                self.brake_since = now
            self.last_brake_sample = now
            self.brake_ready = (now - self.brake_since + 1e-9
                                >= self.rules.brake_hold_ms / 1000)
        else:
            self.brake_since = self.last_brake_sample = None
            self.brake_ready = False
        if inp.gear not in range(8):
            self.reset()
            self.reason = 'Invalid input / multiple gears; select neutral'
            return self.output
        # Treat physical 6 and R as a single gate. Sensor bounce inside
        # that gate cannot change a latched selection.
        gate = 6 if inp.gear in (6, REVERSE) else inp.gear
        if gate != self.candidate:
            self.candidate, self.since = gate, now
        if now - self.since + 1e-9 < self.rules.debounce_ms / 1000:
            return self.output
        if gate == self.stable:
            return self.output
        self.stable = gate
        auto_at_low_speed = (self.rules.auto_reverse and telemetry_live
                             and telemetry.speed < self.rules.speed_limit)
        clutch_pressed = (auto_at_low_speed
                          and self.rules.clutch_min <= telemetry.clutch <= 1.001)
        if gate == NEUTRAL:
            self.armed = True
            self.output, self.reason = NEUTRAL, 'Neutral'
        elif not self.armed:
            self.output, self.reason = NEUTRAL, 'Select neutral first'
        elif gate != 6:
            self.output, self.reason = gate, 'Physical gear'
        elif inp.gear == REVERSE:
            if clutch_pressed:
                self.output, self.reason = REVERSE, 'Physical reverse: clutch'
            else:
                self.select_reverse('Physical reverse')
        elif inp.force_sixth:
            self.output, self.reason = 6, 'Manual sixth override'
        elif inp.force_reverse:
            self.select_reverse('Manual reverse override')
        elif clutch_pressed:
            self.output, self.reason = REVERSE, 'Automatic reverse: clutch'
        elif auto_at_low_speed and self.brake_ready:
            self.output, self.reason = REVERSE, 'Automatic reverse: stopped + brake'
        else:
            self.output, self.reason = 6, 'Normal sixth / automatic conditions not met'
        return self.output

    def select_reverse(self, reason):
        if self.rules.require_brake_for_all_reverse and not self.brake_ready:
            self.output, self.reason = NEUTRAL, 'Reverse blocked: brake not confirmed; return to N'
        else:
            self.output, self.reason = REVERSE, reason


def gear_name(gear):
    return {0: 'N', 7: 'R', -1: 'INVALID'}.get(gear, str(gear))
