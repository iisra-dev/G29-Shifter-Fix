# G29-Shifter-Fix

A Windows desktop utility that restores practical reverse-gear operation in the original Assetto Corsa (2014) when a Logitech G29 Driving Force Shifter reports sixth gear instead of reverse.

![Project icon](docs/icon.png)

**Status:** alpha · Windows 10/11 x64 · Python 3.12 · Assetto Corsa (2014)

The utility reads the physical shifter, uses game telemetry to infer reverse when stopped and braking, and exposes seven virtual gear buttons through vJoy. Steering, pedals and force feedback remain assigned to the physical wheel. It does not repair the sensor, modify the game or wheel firmware, or use the network at runtime.

## Project links

- [GitHub repository](https://github.com/iisra-dev/G29-Shifter-Fix)
- [User guide](https://github.com/iisra-dev/G29-Shifter-Fix#readme)
- [Releases](https://github.com/iisra-dev/G29-Shifter-Fix/releases)
- [Report an issue or request a feature](https://github.com/iisra-dev/G29-Shifter-Fix/issues/new/choose)

## Installation

1. Download and extract the source archive from [GitHub](https://github.com/iisra-dev/G29-Shifter-Fix) or clone this repository into a permanent folder, such as `C:\SimRacing\G29-Shifter-Fix`.
2. Install [Python 3.12 x64](https://www.python.org/downloads/windows/) with Tcl/Tk and either the Python Launcher or Python on PATH.
3. Install [vJoy](https://github.com/BrunnerInnovation/vJoy/releases/tag/v2.2.2.0) from a trusted source. The linked release declares Windows 10/11 support. Do not disable Windows security if installation fails. The driver and DLL are not bundled.
4. Open Configure vJoy and enable a dedicated device (default ID 1) with at least seven buttons. Leave an X axis enabled if required; virtual force feedback is not needed.
5. Run `G29-Shifter-Fix.bat` and select **2** to create or repair the local Python environment, install pygame and run unit tests. Dependency installation requires internet access. The same menu offers Python installation (3) and the official vJoy download page (4).
6. Select **1** to start the application or **5** to create a desktop shortcut with the included icon and no console window. Select **7** for the [online user guide](https://github.com/iisra-dev/G29-Shifter-Fix#readme), or **0** for the [offline user manual](docs/User-Manual.html).

If automatic DLL discovery fails, use **Browse** to locate the installed `vJoyInterface.dll` (typically `C:\Program Files\vJoy\x64\vJoyInterface.dll`). Its version and architecture must match the installed driver and Python.

## Quick start

1. Select the G29 and leave the shifter in neutral. Click **Refresh** if necessary.
2. Check the **Physical pressed** monitor while selecting each gear. The defaults are 13–19 (reverse = 19), but SDL button numbers are one-based and may differ from other APIs. Adjust the mapping or hold one gear and click **Learn**. Do not learn reverse if the broken sensor reports sixth; keep a distinct reverse mapping.
3. Optionally assign free wheel buttons to **Force R** and **Force 6th**. A value of zero disables a modifier. Avoid buttons already used by the game.
4. Start **Preview (no vJoy)** to verify the input and inferred output without sending anything to the game. Open a live practice session to test telemetry. Click **Stop / neutral** before editing settings.
5. Configure Content Manager as described below, then select **Start virtual output**. Leave the shifter in neutral until the system arms. Keep the application running while playing.

## Content Manager configuration

Back up your existing controls preset. Go to **Settings → Assetto Corsa → Controls** and locate the H-pattern shifter assignments. Keep the G29 steering, pedals and FFB assignments unchanged. Remove the old gear assignments and assign only the seven gears to vJoy. Do not hide the physical wheel with HidHide.

| Gear | vJoy button (one-based) |
| --- | --- |
| 1–6 | 1–6 respectively |
| Reverse | 7 |
| Neutral | None |

Use **CM binding (virtual only)** with the correction engine stopped: select a gear, click **Send in 5 seconds**, switch to Content Manager and click the corresponding assignment. The app sends the virtual button for 1.5 seconds and releases it. Repeat for all seven gears without touching the physical shifter, pedals or wheel during capture. If CM uses zero-based numbering, bind by capture rather than by number.

Use `joy.cpl` to verify the virtual buttons. Test in an offline practice session before driving normally. If vJoy is not detected, restart CM and the game and confirm it appears in `joy.cpl`.

## Hybrid reverse logic

The shared sixth/reverse gate must be stable for the configured debounce interval. The engine then applies these rules in priority order:

| Condition | Output |
| --- | --- |
| Physical reverse detected | Reverse if brake protection permits; otherwise neutral |
| Force 6th held | Sixth |
| Force R held | Reverse if brake protection permits; otherwise neutral |
| Automatic mode enabled, live telemetry, below speed threshold, confirmed brake | Reverse |
| Otherwise | Sixth |

Force 6th wins when both modifiers are held, except when physical reverse is detected. Gears 1–5 pass through normally. The selected sixth/reverse output is latched until the shared gate is exited; return to stable neutral to retry. Releasing the brake, accelerating, losing telemetry or late reverse sensor detection does not automatically change the latched gear.

### Settings

| Setting | Default | Description |
| --- | --- | --- |
| Automatic reverse | Enabled | Infer reverse when stopped and braking |
| Speed threshold | 1 km/h | Automatic reverse requires speed below this value |
| Brake threshold | 10% | Minimum game-reported brake level; try 25% if unwanted activation occurs |
| Brake hold | 150 ms | Continuous above-threshold brake readings required (0–2000 ms) |
| Debounce | 30 ms | Stability interval for gear changes |
| Require confirmed brake for ALL reverse | Enabled | Also guards physical and manual reverse |
| vJoy ID | 1 | Dedicated virtual device |

Brake confirmation resets if telemetry becomes invalid, brake falls below the threshold, or sample intervals exceed 100 ms. Setting brake hold to zero checks only the current value. The live status displays `brake CONFIRMED` when the requirement is met. Brake data comes from the game, not an independent pedal measurement.

To reverse, stop, press the brake until confirmed, and select reverse. You may then release the brake. Use **Force 6th** if you want sixth from a standstill. **Force R** can request reverse above the automatic speed threshold, subject to brake protection. Disabling universal brake protection permits physical/manual reverse without valid telemetry, but automatic reverse still requires confirmed brake.

## Limitations and safe use

- This is an intent-inference workaround, not a sensor repair. It cannot distinguish an actual sixth-gear request while stopped and braking from a faulty reverse request. Configure Force 6th to resolve that ambiguity.
- Incompatible simultaneous gear inputs produce neutral and require rearming through neutral. Disconnection and normal shutdown attempt to release the virtual device. Forced termination or driver failure may leave the last output; verify neutral in `joy.cpl` before resuming. There is no external watchdog.
- Use **Drag here to move window** to move the window without the native title-bar move loop. Native Windows movement and resizing may suspend polling. Move or resize with the car stopped and the shifter in neutral.
- Only the original Assetto Corsa is targeted, not ACC or AC EVO. H-pattern assignments may not apply to sequential cars.
- The user has reported successful basic operation in an earlier build; the consolidated release has not been independently validated on Windows hardware.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| AC telemetry unavailable | Start a live track session, not a replay, pause or menu. Physics packets must change within 100 ms and graphics packets within 500 ms. |
| vJoy device missing or busy | Enable the chosen device and close other applications that own it. |
| Reverse does not engage | Check physical mapping, live speed and brake confirmation. Return to neutral and retry. |
| Shortcut does not launch | Use menu option 1 to see errors. Recreate the shortcut after moving the installation folder. |

Settings and rotating logs are stored in `%LOCALAPPDATA%\G29ShifterFix\config.json` and `app.log` (up to three approximately 1 MB log files). Review logs before sharing them publicly. To restore original behavior, stop and close the app and restore the old Content Manager preset.

## Updating an existing installation

Close the app, extract the new files over the existing installation folder and retain `.venv`. Settings are stored outside the project folder. Existing vJoy mappings and brake settings remain unchanged. No Python or vJoy reinstall is required if the existing dependencies work. Open the new `G29-Shifter-Fix.bat` menu. Older BAT launchers can be removed after updating; an existing shortcut pointing to pythonw.exe and app.py still works. Recreate the desktop shortcut only if the folder moved.

## Development

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- `app.py`: English Tkinter interface and polling loop.
- `engine.py`: pure gear-selection state machine.
- `telemetry.py`: read-only AC shared-memory adapter.
- `devices.py`: pygame/SDL input and ctypes vJoy adapter.
- `tests/`: simulated engine and telemetry tests.

The GitHub Actions workflow runs unit tests and syntax checks on Windows and Linux. It does not test physical hardware or install a kernel driver. See [Contributing](CONTRIBUTING.md) and [Changelog](CHANGELOG.md).

### Technical references

- [pygame joystick API](https://www.pygame.org/docs/ref/joystick.html)
- [vJoy SDK interface](https://github.com/shauleiz/vJoy/blob/master/SDK/inc/vjoyinterface.h)
- [Assetto Corsa shared-memory reference](https://github.com/ac-custom-shaders-patch/acc-extension-apps/blob/master/apps/python/AccExtHelper/sim_info.py)
- [Logitech gear assignments](https://support.logi.com/hc/en-ca/articles/360023349293-Program-gear-assignments-on-the-Driving-Force-Shifter-using-Logitech-Gaming-Software)

### License and affiliation

The repository owner must choose a source-code license before public distribution if reuse is intended. No third-party drivers or DLLs are distributed here. This is an unofficial independent utility, not affiliated with Logitech, Kunos Simulazioni or vJoy.
