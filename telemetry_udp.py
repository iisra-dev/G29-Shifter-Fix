"""Passive loopback UDP telemetry for the selected game."""

import socket
import struct
from math import isfinite

from telemetry import from_mps


HOST = '127.0.0.1'
MAX_AGE = 0.15


def outgauge(packet, beamng=False):
    if len(packet) not in (92, 96) or (packet[4:8] == b'beam') != beamng:
        return None
    stamp = struct.unpack_from('<I', packet)[0]
    speed = struct.unpack_from('<f', packet, 12)[0]
    brake, clutch = struct.unpack_from('<ff', packet, 52)
    return (None if beamng else stamp), from_mps(speed, brake, packet[10] - 1, clutch)


def forza(packet, horizon=True):
    # Horizon inserts 12 bytes before the dashboard position fields.
    sizes = (323, 324) if horizon else (311, 312, 331, 332)
    if len(packet) not in sizes:
        return None
    live, stamp = struct.unpack_from('<iI', packet)
    if live != 1:
        return stamp, None
    offset = 12 if horizon else 0
    speed = struct.unpack_from('<f', packet, 244 + offset)[0]
    brake, clutch, _, gear = struct.unpack_from('<4B', packet, 304 + offset)
    # Data Out uses 0 for reverse and 1+ for forward gears. 255 is neutral.
    gear = -1 if gear == 0 else 0 if gear == 255 else gear
    return stamp, from_mps(speed, brake / 255, gear, clutch / 255)


def dirt_rally(packet):
    if len(packet) != 264:
        return None
    speed = struct.unpack_from('<f', packet, 28)[0]
    brake, clutch, gear = struct.unpack_from('<fff', packet, 124)
    if not isfinite(gear) or not 0 <= gear <= 10 or int(gear) != gear:
        return None
    # The wall-clock at byte 0 can advance even when driving is paused.
    return packet[4:], from_mps(speed, brake, -1 if gear == 10 else int(gear), clutch)


WRC_CHANNELS = (
    'packet_uid', 'vehicle_gear_index', 'vehicle_gear_index_neutral',
    'vehicle_gear_index_reverse', 'vehicle_speed', 'vehicle_brake', 'vehicle_clutch',
)
WRC_PACKET = struct.Struct('<QBBBfff')


def ea_wrc(packet):
    if len(packet) != WRC_PACKET.size:
        return None
    uid, gear, neutral, reverse, speed, brake, clutch = WRC_PACKET.unpack(packet)
    gear = -1 if gear == reverse else 0 if gear == neutral else gear
    return uid, from_mps(speed, brake, gear, clutch)


class UDPReader:
    def __init__(self, port, decode):
        self.port = port
        self.decode = decode
        self.sock = None
        self.stamp = None
        self.last = None
        self.data = None

    def open(self):
        if self.sock is not None:
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((HOST, self.port))
            sock.setblocking(False)
        except OSError:
            sock.close()
            raise
        self.sock = sock

    def read(self, now):
        # Read a bounded number of datagrams each tick to keep Tk responsive.
        for _ in range(32):
            try:
                packet = self.sock.recv(2048)
            except BlockingIOError:
                break
            except ConnectionResetError:
                self.data = None
                break
            decoded = self.decode(packet)
            if decoded is None:
                continue
            stamp, data = decoded
            if data is None or stamp is None or stamp != self.stamp:
                self.stamp, self.data, self.last = stamp, data, now
        return self.data if self.last is not None and 0 <= now - self.last <= MAX_AGE else None

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        self.stamp = self.last = self.data = None
