"""Game list and telemetry setup shown in the desktop app."""

from dataclasses import dataclass
from functools import partial

from telemetry import ACReader
from telemetry_shared import (
    IRSDKDecoder, RF2_SCORING_SIZE, RF2_TELEMETRY_SIZE, SharedReader, fixed_reader,
    project_cars, raceroom, rfactor, scs,
)
from telemetry_udp import UDPReader, dirt_rally, ea_wrc, forza, outgauge


@dataclass(frozen=True)
class Game:
    name: str
    source: str
    setup: str
    reader: object
    port: int = 0
    gear_offset: int = 0

    def connect(self, port):
        if self.port:
            reader = UDPReader(port, self.reader)
            reader.open()
            return reader
        return self.reader()


def pcars_reader():
    return fixed_reader((('$pcars2$', 7324),), project_cars)


def scs_reader(game_id):
    return fixed_reader(((r'Local\SCSTelemetry', 972),), partial(scs, game_id=game_id))


def rf2_reader():
    return fixed_reader((
        ('$rFactor2SMMP_Telemetry$', RF2_TELEMETRY_SIZE),
        ('$rFactor2SMMP_Scoring$', RF2_SCORING_SIZE),
    ), rfactor)


FORZA_SETUP = 'Activa Data Out y envía a 127.0.0.1. Si aparece el selector de formato, elige Dash.'
SCS_SETUP = 'Instala el complemento de telemetría de RenCloud y selecciona cambio en H. Configura los rangos dentro del juego.'
PCARS_SETUP = 'En Opciones → Sistema, selecciona Project CARS 2 como formato de memoria compartida.'

GAMES = {
    'ac': Game('Assetto Corsa', 'Memoria compartida', 'Entra en pista con un coche que tenga cambio en H.', ACReader, gear_offset=-1),
    'ac_evo': Game('Assetto Corsa EVO', 'Memoria compartida', 'Entra en pista con un coche que tenga cambio en H.', partial(ACReader, prefix='acevo_pmf'), gear_offset=-1),
    'beamng': Game('BeamNG.drive', 'OutGauge por UDP', 'Activa OutGauge en Opciones → Otros → Protocolos y envía a 127.0.0.1.', partial(outgauge, beamng=True), 4444),
    'lfs': Game('Live for Speed', 'OutGauge por UDP', 'Activa OutGauge Mode 1 en cfg.txt y usa la vista interior al conducir.', outgauge, 30000),
    'ams2': Game('Automobilista 2', 'Memoria compartida de Project CARS 2', PCARS_SETUP, pcars_reader),
    'pcars2': Game('Project CARS 2', 'Memoria compartida de Project CARS 2', PCARS_SETUP, pcars_reader),
    'raceroom': Game('RaceRoom Racing Experience', 'Memoria compartida R3E 3.6', 'Entra en pista con un coche que tenga cambio en H.', lambda: fixed_reader((('$R3E', 1524),), raceroom)),
    'dirt2': Game('DiRT Rally 2.0', 'Telemetría por UDP', 'Activa UDP con extradata=3 en hardware_settings_config.xml. Consulta la guía.', dirt_rally, 20777),
    'wrc': Game('EA SPORTS WRC', 'Telemetría por UDP', 'Copia el formato incluido para session_update y actívalo en config.json. Consulta la guía.', ea_wrc, 20778),
    'fh4': Game('Forza Horizon 4', 'Data Out por UDP', FORZA_SETUP, forza, 5301),
    'fh5': Game('Forza Horizon 5', 'Data Out por UDP', FORZA_SETUP, forza, 5301),
    'fh6': Game('Forza Horizon 6', 'Data Out por UDP', FORZA_SETUP, forza, 5301),
    'fm': Game('Forza Motorsport (2023)', 'Data Out Dash por UDP', FORZA_SETUP, partial(forza, horizon=False), 5301),
    'iracing': Game('iRacing', 'Memoria compartida IRSDK', 'Entra en pista con un coche que tenga cambio en H.', lambda: SharedReader(((r'Local\IRSDKMemMapFileName', 0),), IRSDKDecoder())),
    'ets2': Game('Euro Truck Simulator 2', 'Memoria compartida de RenCloud', SCS_SETUP, partial(scs_reader, 1)),
    'ats': Game('American Truck Simulator', 'Memoria compartida de RenCloud', SCS_SETUP, partial(scs_reader, 2)),
    'rf2': Game('rFactor 2', 'Complemento rF2 Shared Memory', 'Instala y activa rFactor2SharedMemoryMapPlugin64.dll. Habilita Scoring y Telemetry.', rf2_reader),
}
