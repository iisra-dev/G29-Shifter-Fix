"""SDL physical joystick and native vJoy DLL adapters."""
import ctypes as C
import os
from pathlib import Path

class PhysicalInput:
    def __init__(self):
        os.environ['SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS'] = '1'
        os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = '1'
        import pygame
        self.pg = pygame
        pygame.display.init()
        pygame.joystick.init()
        self.devices = {}

    def scan(self):
        self.pg.event.pump()
        self.pg.event.clear()
        found = {}
        for index in range(self.pg.joystick.get_count()):
            try:
                joy = self.pg.joystick.Joystick(index)
                found[joy.get_instance_id()] = joy
            except self.pg.error:
                continue
        for key, joy in self.devices.items():
            if key not in found:
                try:
                    joy.quit()
                except self.pg.error:
                    pass
        self.devices = found
        return [(key, joy.get_name(), joy.get_guid(), joy.get_numbuttons())
                for key, joy in found.items()]

    def read(self, instance):
        # Scan on each tick to detect unplug; instance IDs survive index shifts.
        self.scan()
        if instance not in self.devices:
            raise OSError('Selected joystick disconnected')
        joy = self.devices[instance]
        return {i + 1 for i in range(joy.get_numbuttons()) if joy.get_button(i)}

    def close(self):
        self.pg.joystick.quit()
        self.pg.display.quit()


class VJoy:
    def __init__(self, device_id, dll_path=''):
        self.device_id = device_id
        self.owned = False
        self.output = None
        if os.name != 'nt':
            raise OSError('vJoy requires Windows')
        arch = 'x64' if C.sizeof(C.c_void_p) == 8 else 'x86'
        candidates = [Path(dll_path)] if dll_path else [
            Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'vJoy' / arch / 'vJoyInterface.dll',
            Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'vJoy' / arch / 'vJoyInterface.dll',
            Path(__file__).parent / 'vJoyInterface.dll',
        ]
        dll = next((p.resolve() for p in candidates if p.is_file()), None)
        if dll is None:
            raise OSError('vJoyInterface.dll not found. Select the installed matching-architecture DLL.')
        self.api = C.CDLL(str(dll))  # SDK uses __cdecl
        signatures = {
            'vJoyEnabled': ([], C.c_int),
            'DriverMatch': ([C.POINTER(C.c_ushort), C.POINTER(C.c_ushort)], C.c_int),
            'GetVJDStatus': ([C.c_uint], C.c_int),
            'GetVJDButtonNumber': ([C.c_uint], C.c_int),
            'AcquireVJD': ([C.c_uint], C.c_int),
            'RelinquishVJD': ([C.c_uint], None),
            'ResetButtons': ([C.c_uint], C.c_int),
            'SetBtn': ([C.c_int, C.c_uint, C.c_ubyte], C.c_int),
        }
        for name, (args, ret) in signatures.items():
            fn = getattr(self.api, name)
            fn.argtypes, fn.restype = args, ret
        if not self.api.vJoyEnabled():
            raise OSError('vJoy driver unavailable')
        dll_version, driver_version = C.c_ushort(), C.c_ushort()
        if not self.api.DriverMatch(C.byref(dll_version), C.byref(driver_version)):
            raise OSError(f'vJoy DLL/driver mismatch ({dll_version.value:#x}/{driver_version.value:#x})')
        if self.api.GetVJDStatus(device_id) != 1:
            raise OSError('vJoy device is missing or busy; configure a dedicated free device')
        if self.api.GetVJDButtonNumber(device_id) < 7:
            raise OSError('Configure at least seven vJoy buttons')
        if not self.api.AcquireVJD(device_id):
            raise OSError('Cannot acquire vJoy device')
        self.owned = True
        try:
            self.write(0)
        except Exception:
            self.close()
            raise

    def write(self, gear):
        if not self.owned or self.api.GetVJDStatus(self.device_id) != 0:
            raise OSError('Lost vJoy device ownership')
        if gear == self.output:
            return
        if gear not in range(8):
            raise ValueError('Invalid output gear')
        if not self.api.ResetButtons(self.device_id):
            raise OSError('Cannot clear vJoy buttons')
        if gear and not self.api.SetBtn(1, self.device_id, gear):
            self.api.ResetButtons(self.device_id)
            raise OSError('Cannot set vJoy gear')
        self.output = gear

    def close(self):
        if self.owned:
            try:
                if not self.api.ResetButtons(self.device_id):
                    raise OSError('Unable to clear vJoy buttons during shutdown')
            finally:
                self.api.RelinquishVJD(self.device_id)
                self.owned = False
                self.output = None
