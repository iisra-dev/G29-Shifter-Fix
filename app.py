"""G29 Shifter Fix — desktop configuration and live diagnostic tool."""
import ctypes as C
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import time
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from engine import Rules, ShiftEngine, decode_buttons, gear_name
from devices import PhysicalInput, VJoy
from telemetry import ACReader

ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'G29ShifterFix'
DEFAULT = dict(gear_buttons=[13, 14, 15, 16, 17, 18, 19], reverse_button=0,
               sixth_button=0, speed_limit=1.0, brake_min=10, debounce_ms=30,
               auto_reverse=True, require_brake_for_all_reverse=True, brake_hold_ms=150, vjoy_id=1, dll_path='', device_guid='')


def load_config():
    try:
        data = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Expected JSON object')
        return {**DEFAULT, **data}
    except FileNotFoundError:
        return DEFAULT.copy()
    except (ValueError, OSError):
        logging.exception('Invalid config; using defaults')
        return DEFAULT.copy()


def save_config(data):
    path = ROOT / 'config.json'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2), encoding='utf-8')
    temp.replace(path)


def validate(data, button_count):
    gears = data['gear_buttons']
    if len(gears) != 7 or len(set(gears)) != 7 or any(not 1 <= b <= button_count for b in gears):
        raise ValueError('Seven distinct gear button numbers are required, within the device range.')
    modifiers = [b for b in (data['reverse_button'], data['sixth_button']) if b]
    if len(set(modifiers)) != len(modifiers) or any(b in gears or not 1 <= b <= button_count for b in modifiers):
        raise ValueError('Modifiers must be distinct free buttons, or 0 (disabled).')
    if not (0.1 <= data['speed_limit'] <= 5 and 1 <= data['brake_min'] <= 100
            and 0 <= data['debounce_ms'] <= 200 and 0 <= data['brake_hold_ms'] <= 2000
            and 1 <= data['vjoy_id'] <= 16):
        raise ValueError('Check speed (0.1–5), brake (1–100), debounce (0–200), brake hold (0–2000 ms), vJoy ID (1–16).')
    return data


class App:
    def __init__(self, root):
        self.root = root
        root.title('G29 Shifter Fix 0.1.7')
        icon = Path(__file__).with_name('G29-Shifter-Fix.ico')
        if os.name == 'nt' and icon.is_file():
            try:
                root.iconbitmap(default=str(icon))
                root.iconbitmap(str(icon))
            except tk.TclError:
                logging.warning('Unable to load application icon')
        root.resizable(True, True)
        root.minsize(320, 240)
        self.drag_origin = None
        self.input = PhysicalInput()
        self.ac = ACReader()
        self.engine = ShiftEngine()
        self.vjoy = None
        self.active = None
        self.instance = None
        self.devices = []
        self.pressed = set()
        self.last_log = None
        self.last_ui = 0
        self.bind_at = self.bind_until = 0.0
        self.bind_gear = 0
        self.config = load_config()
        self.fields = {}
        self.locked = []
        self.message = tk.StringVar(value='Select your wheel and verify the gear mapping.')
        self.readout = tk.StringVar(value='No device selected')
        self.telemetry = tk.StringVar(value='Waiting for Assetto Corsa')
        self.gear = tk.StringVar(value='N')
        self.reason = tk.StringVar(value='Output disabled')
        self.device = tk.StringVar()
        self.build()
        self.scan(initial=True)
        self.set_initial_geometry()
        self.root.after_idle(lambda: apply_taskbar_icon(self.root))
        self.root.protocol('WM_DELETE_WINDOW', self.close)
        self.tick()

    def set_initial_geometry(self):
        # Measure the completed layout before setting the window size.
        self.root.update_idletasks()
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        width = min(max(820, self.panel.winfo_reqwidth() + 40), max(320, screen_width - 64))
        height = min(max(860, self.panel.winfo_reqheight() + 80), max(240, screen_height - 120))
        self.root.minsize(min(640, width), min(480, height))
        self.root.geometry(f'{width}x{height}')
        self.root.update_idletasks()

    def build(self):
        # A non-native drag handle avoids the Windows title-bar move loop.
        toolbar = ttk.Frame(self.root, padding=(8, 4))
        toolbar.pack(fill='x')
        grip = ttk.Label(toolbar, text='Drag here to move window', cursor='fleur',
                         relief='groove', padding=(8, 4))
        grip.pack(side='left')
        ttk.Button(toolbar, text='Help / GitHub', command=lambda: webbrowser.open('https://github.com/iisra-dev/G29-Shifter-Fix#readme')).pack(side='right')
        grip.bind('<ButtonPress-1>', self.begin_move)
        grip.bind('<B1-Motion>', self.move_window)
        grip.bind('<ButtonRelease-1>', self.end_move)

        viewport = ttk.Frame(self.root)
        viewport.pack(fill='both', expand=True)
        viewport.rowconfigure(0, weight=1)
        viewport.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(viewport, highlightthickness=0, borderwidth=0)
        self.canvas.grid(row=0, column=0, sticky='nsew')
        vertical = ttk.Scrollbar(viewport, orient='vertical', command=self.canvas.yview)
        horizontal = ttk.Scrollbar(viewport, orient='horizontal', command=self.canvas.xview)
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        self.canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        panel = ttk.Frame(self.canvas, padding=16)
        self.panel = panel
        self.panel_window = self.canvas.create_window((0, 0), window=panel, anchor='nw')
        self.canvas.bind('<Configure>', self.layout_viewport)
        panel.bind('<Configure>', self.layout_viewport)
        self.root.bind('<MouseWheel>', self.scroll_vertical, add='+')
        self.root.bind('<Shift-MouseWheel>', self.scroll_horizontal, add='+')
        self.root.after_idle(self.layout_viewport)
        ttk.Label(panel, text='G29 Shifter Fix', font=('Segoe UI', 22, 'bold')).pack(anchor='w')
        ttk.Label(panel, text='Hybrid reverse  /  Assetto Corsa (2014)  /  Windows').pack(anchor='w', pady=(0, 10))
        row = ttk.Frame(panel); row.pack(fill='x')
        self.combo = ttk.Combobox(row, textvariable=self.device, state='readonly')
        self.combo.pack(side='left', fill='x', expand=True)
        self.combo.bind('<<ComboboxSelected>>', self.select)
        scan_button = ttk.Button(row, text='Refresh', command=self.scan)
        scan_button.pack(side='left', padx=(6, 0)); self.locked.append(scan_button)
        ttk.Label(panel, textvariable=self.readout, wraplength=680).pack(anchor='w', pady=5)
        mapping = ttk.LabelFrame(panel, text='Physical buttons — 1-based (check in the live monitor)', padding=8)
        mapping.pack(fill='x', pady=4)
        for i, name in enumerate(['1st', '2nd', '3rd', '4th', '5th', '6th', 'Reverse']):
            ttk.Label(mapping, text=name).grid(row=0, column=i, padx=4)
            var = tk.StringVar(value=self.config['gear_buttons'][i])
            self.fields[f'gear{i}'] = var
            entry = ttk.Entry(mapping, textvariable=var, width=7)
            entry.grid(row=1, column=i, padx=4); self.locked.append(entry)
            button = ttk.Button(mapping, text='Learn', width=6, command=lambda k=f'gear{i}': self.learn(k))
            button.grid(row=2, column=i, padx=4, pady=4); self.locked.append(button)
        for i, (key, label) in enumerate([('reverse_button', 'Force R'), ('sixth_button', 'Force 6th')]):
            ttk.Label(mapping, text=label).grid(row=3, column=i*3, pady=(4,0))
            self.fields[key] = tk.StringVar(value=self.config[key])
            entry = ttk.Entry(mapping, textvariable=self.fields[key], width=7)
            entry.grid(row=3, column=i*3+1); self.locked.append(entry)
            button = ttk.Button(mapping, text='Learn', width=6, command=lambda k=key: self.learn(k))
            button.grid(row=3, column=i*3+2); self.locked.append(button)
        ttk.Label(mapping, text='Hold exactly one button / gear and click Learn. 0 disables a modifier.').grid(row=4, column=0, columnspan=7, sticky='w', pady=(5,0))
        rules = ttk.LabelFrame(panel, text='Hybrid rules', padding=8); rules.pack(fill='x', pady=4)
        for i, (key, label) in enumerate([('speed_limit', 'Speed < km/h'), ('brake_min', 'Brake ≥ %'), ('debounce_ms', 'Debounce ms'), ('vjoy_id', 'vJoy ID'), ('brake_hold_ms', 'Brake hold ms')]):
            ttk.Label(rules, text=label).grid(row=0, column=i, padx=8)
            self.fields[key] = tk.StringVar(value=self.config[key])
            entry = ttk.Entry(rules, textvariable=self.fields[key], width=10)
            entry.grid(row=1, column=i, padx=8, pady=3); self.locked.append(entry)
        self.fields['auto_reverse'] = tk.BooleanVar(value=self.config['auto_reverse'])
        check = ttk.Checkbutton(rules, text='Automatic reverse when stopped and braking', variable=self.fields['auto_reverse'])
        check.grid(row=2, column=0, columnspan=5, sticky='w'); self.locked.append(check)
        self.fields['require_brake_for_all_reverse'] = tk.BooleanVar(value=self.config['require_brake_for_all_reverse'])
        check = ttk.Checkbutton(rules, text='Require confirmed brake for ALL reverse (physical / manual / automatic)', variable=self.fields['require_brake_for_all_reverse'])
        check.grid(row=3, column=0, columnspan=5, sticky='w'); self.locked.append(check)
        row = ttk.Frame(panel); row.pack(fill='x', pady=5)
        self.fields['dll_path'] = tk.StringVar(value=self.config['dll_path'])
        ttk.Label(row, text='vJoy DLL').pack(side='left')
        entry = ttk.Entry(row, textvariable=self.fields['dll_path']); entry.pack(side='left', fill='x', expand=True, padx=6); self.locked.append(entry)
        button = ttk.Button(row, text='Browse', command=self.browse); button.pack(side='left'); self.locked.append(button)
        ttk.Label(panel, text='Leave DLL path blank to detect the installed vJoy DLL.').pack(anchor='w')
        row = ttk.Frame(panel); row.pack(fill='x', pady=8)
        self.start_button = ttk.Button(row, text='Start virtual output', command=lambda: self.start(False))
        self.start_button.pack(side='left', padx=(0,6))
        self.preview_button = ttk.Button(row, text='Preview (no vJoy)', command=lambda: self.start(True)); self.preview_button.pack(side='left', padx=(0,6))
        self.stop_button = ttk.Button(row, text='Stop / neutral', command=self.stop, state='disabled'); self.stop_button.pack(side='left', padx=(0,6))
        self.save_button = ttk.Button(row, text='Save settings', command=self.save); self.save_button.pack(side='left')
        self.locked.append(self.save_button)
        bind = ttk.Frame(panel); bind.pack(fill='x', pady=(0,5))
        ttk.Label(bind, text='CM binding (virtual only):').pack(side='left')
        self.bind_choice = ttk.Combobox(bind, values=['1','2','3','4','5','6','R'], width=5, state='readonly')
        self.bind_choice.current(0); self.bind_choice.pack(side='left', padx=6)
        self.bind_button = ttk.Button(bind, text='Send in 5 seconds', command=self.bind_start)
        self.bind_button.pack(side='left'); self.locked.append(self.bind_button)
        live = ttk.LabelFrame(panel, text='Live status', padding=10); live.pack(fill='x', pady=4)
        ttk.Label(live, textvariable=self.gear, font=('Segoe UI', 32, 'bold')).pack(side='left', padx=(8,24))
        right = ttk.Frame(live); right.pack(side='left', fill='x', expand=True)
        ttk.Label(right, textvariable=self.reason, wraplength=530).pack(anchor='w')
        ttk.Label(right, textvariable=self.telemetry, wraplength=530).pack(anchor='w', pady=5)
        ttk.Label(panel, textvariable=self.message, wraplength=680).pack(anchor='w', pady=6)
        ttk.Label(panel, text=f'Log: {ROOT / "app.log"}', wraplength=680).pack(anchor='w', side='bottom')

    def layout_viewport(self, event=None):
        width = max(self.canvas.winfo_width(), self.panel.winfo_reqwidth())
        height = max(self.canvas.winfo_height(), self.panel.winfo_reqheight())
        # Avoid redundant configure notifications when the size is unchanged.
        if (int(float(self.canvas.itemcget(self.panel_window, 'width'))) != width or
                int(float(self.canvas.itemcget(self.panel_window, 'height'))) != height):
            self.canvas.itemconfigure(self.panel_window, width=width, height=height)
        self.canvas.configure(scrollregion=(0, 0, width, height))

    def scroll_vertical(self, event):
        if event.delta and self.canvas.yview() != (0.0, 1.0):
            self.canvas.yview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), 'units')
            return 'break'

    def scroll_horizontal(self, event):
        if event.delta and self.canvas.xview() != (0.0, 1.0):
            self.canvas.xview_scroll(-int(event.delta / 120) or (-1 if event.delta > 0 else 1), 'units')
            return 'break'

    def begin_move(self, event):
        if os.name == 'nt':
            from ctypes import wintypes as W
            api = C.WinDLL('user32', use_last_error=True)
            api.GetAncestor.argtypes = [W.HWND, W.UINT]
            api.GetAncestor.restype = W.HWND
            api.GetWindowRect.argtypes = [W.HWND, C.POINTER(W.RECT)]
            api.GetWindowRect.restype = W.BOOL
            api.GetCursorPos.argtypes = [C.POINTER(W.POINT)]
            api.GetCursorPos.restype = W.BOOL
            api.SetWindowPos.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int,
                                         C.c_int, C.c_int, W.UINT]
            api.SetWindowPos.restype = W.BOOL
            hwnd = api.GetAncestor(self.root.winfo_id(), 2)  # GA_ROOT
            rect, cursor = W.RECT(), W.POINT()
            if hwnd and api.GetWindowRect(hwnd, C.byref(rect)) and api.GetCursorPos(C.byref(cursor)):
                self.drag_origin = (api, hwnd, rect.left - cursor.x, rect.top - cursor.y)
        else:
            self.drag_origin = (self.root.winfo_x() - event.x_root,
                                self.root.winfo_y() - event.y_root)

    def move_window(self, event):
        if self.drag_origin is None:
            return
        if os.name == 'nt':
            from ctypes import wintypes as W
            api, hwnd, dx, dy = self.drag_origin
            cursor = W.POINT()
            if api.GetCursorPos(C.byref(cursor)):
                # Preserve size and z-order; signed coordinates support monitors on the left.
                api.SetWindowPos(hwnd, None, cursor.x + dx, cursor.y + dy, 0, 0,
                                 0x0001 | 0x0004 | 0x0010)
        else:
            dx, dy = self.drag_origin
            self.root.geometry(f'+{max(0, event.x_root + dx)}+{max(0, event.y_root + dy)}')

    def end_move(self, event):
        self.drag_origin = None

    def browse(self):
        path = filedialog.askopenfilename(filetypes=[('vJoy interface', 'vJoyInterface.dll'), ('DLL files', '*.dll')])
        if path:
            self.fields['dll_path'].set(path)

    def scan(self, initial=False):
        old = self.instance
        self.devices = [d for d in self.input.scan() if 'vjoy' not in d[1].lower()]
        self.combo['values'] = [f'{name} — {n} buttons [ID {key}]' for key, name, guid, n in self.devices]
        indexes = [i for i,d in enumerate(self.devices) if d[0] == old]
        if not indexes and initial:
            guid = self.config.get('device_guid')
            indexes = [i for i,d in enumerate(self.devices) if (guid and d[2] == guid) or (not guid and 'g29' in d[1].lower())]
        if len(indexes) == 1:
            self.combo.current(indexes[0]); self.select()
        else:
            self.combo.set(''); self.instance = None; self.pressed = set()

    def select(self, event=None):
        index = self.combo.current()
        if index >= 0:
            self.instance = self.devices[index][0]
            self.pressed = set()

    def learn(self, key):
        if len(self.pressed) != 1:
            self.message.set('Hold exactly one physical gear or button before clicking Learn.')
        else:
            button = next(iter(self.pressed))
            self.fields[key].set(str(button))
            self.message.set(f'Learned physical button {button}.')

    def collect(self):
        device = next((d for d in self.devices if d[0] == self.instance), None)
        if device is None:
            raise ValueError('Select the physical G29 first.')
        f = self.fields
        return validate(dict(gear_buttons=[int(f[f'gear{i}'].get()) for i in range(7)],
            reverse_button=int(f['reverse_button'].get()), sixth_button=int(f['sixth_button'].get()),
            speed_limit=float(f['speed_limit'].get()), brake_min=float(f['brake_min'].get()),
            debounce_ms=int(f['debounce_ms'].get()), vjoy_id=int(f['vjoy_id'].get()),
            brake_hold_ms=int(f['brake_hold_ms'].get()), require_brake_for_all_reverse=f['require_brake_for_all_reverse'].get(),
            dll_path=f['dll_path'].get().strip(), auto_reverse=f['auto_reverse'].get(), device_guid=device[2]), device[3])

    def save(self):
        try:
            self.config = self.collect(); save_config(self.config)
            self.message.set('Settings saved.')
        except (ValueError, OSError) as exc:
            messagebox.showerror('Settings', str(exc))

    def start(self, preview):
        if self.active is not None:
            return
        try:
            config = self.collect()
            if not preview and config['auto_reverse'] and not config['sixth_button']:
                if not messagebox.askyesno('No sixth override', 'Automatic reverse may select R when you intend 6th at rest. Configure Force 6th for a manual override. Continue anyway?'):
                    return
            if not preview:
                self.vjoy = VJoy(config['vjoy_id'], config['dll_path'])
            self.config = config; save_config(config)
            self.engine = ShiftEngine(Rules(config['speed_limit'], config['brake_min']/100, config['debounce_ms'], config['auto_reverse'], config['require_brake_for_all_reverse'], config['brake_hold_ms']))
            self.active = 'Preview' if preview else 'Virtual output'
            self.last_log = None
            self.combo.configure(state='disabled')
            for widget in self.locked + [self.start_button, self.preview_button]:
                widget.configure(state='disabled')
            self.stop_button.configure(state='normal')
            self.message.set(f'{self.active}: select neutral to arm. Keep this app running.')
            logging.info('Started %s: %s', self.active, config)
        except Exception as exc:
            self.stop(f'Start failed: {exc}')
            logging.exception('Start failed')
            messagebox.showerror('Start failed', str(exc))

    def bind_start(self):
        if self.active is not None:
            return
        try:
            device_id = int(self.fields['vjoy_id'].get())
            if not 1 <= device_id <= 16:
                raise ValueError('vJoy ID must be 1–16')
            self.vjoy = VJoy(device_id, self.fields['dll_path'].get().strip())
            self.bind_gear = self.bind_choice.current() + 1
            self.bind_at = time.monotonic() + 5.0
            self.bind_until = self.bind_at + 1.5
            self.active = 'Binding'
            self.combo.configure(state='disabled')
            for widget in self.locked + [self.start_button, self.preview_button]:
                widget.configure(state='disabled')
            self.stop_button.configure(state='normal')
            self.message.set('Switch to Content Manager and click the corresponding gear assignment now. Do not move the physical shifter.')
        except Exception as exc:
            self.stop(f'Binding failed: {exc}')
            logging.exception('Binding failed')
            messagebox.showerror('Binding failed', str(exc))

    def stop(self, message='Stopped; virtual output released.'):
        if self.vjoy is not None:
            try:
                self.vjoy.close()
            except Exception as exc:
                logging.exception('Output cleanup failed')
                message += f' WARNING: could not clear vJoy: {exc}'
            self.vjoy = None
        self.active = None
        self.engine.reset()
        self.gear.set('N'); self.reason.set('Output disabled')
        self.message.set(message)
        self.combo.configure(state='readonly')
        for widget in self.locked + [self.start_button, self.preview_button]:
            widget.configure(state='normal')
        self.stop_button.configure(state='disabled')
        logging.info('%s', message)

    def tick(self):
        now = time.monotonic()
        try:
            if self.instance is not None:
                try:
                    self.pressed = self.input.read(self.instance)
                except Exception:
                    self.stop('Physical device disconnected; select Refresh and restart.')
                    self.instance = None; self.pressed = set(); self.combo.set('')
                    logging.exception('Input lost')
            sample = self.ac.read(now)
            if self.active == 'Binding':
                if now >= self.bind_until:
                    self.stop('Binding pulse complete. Select the next gear to bind.')
                else:
                    gear = self.bind_gear if now >= self.bind_at else 0
                    self.vjoy.write(gear)
                    self.gear.set(gear_name(gear))
                    self.reason.set('Binding pulse active' if gear else f'Binding in {self.bind_at-now:.1f} s')
            elif self.active is not None:
                c = self.config
                inp = decode_buttons(self.pressed, c['gear_buttons'], c['reverse_button'], c['sixth_button'])
                output = self.engine.update(inp, sample, now)
                if self.vjoy is not None:
                    self.vjoy.write(output)
                state = (inp.gear, output, self.engine.reason)
                if state != self.last_log:
                    logging.info('Physical=%s Output=%s Reason=%s Telemetry=%s', gear_name(inp.gear), gear_name(output), self.engine.reason, sample)
                    self.last_log = state
            if now - self.last_ui >= 0.1:
                self.last_ui = now
                self.readout.set('Physical pressed: ' + (', '.join(map(str, sorted(self.pressed))) or '—') if self.instance is not None else 'No device selected — click Refresh')
                self.telemetry.set(f'AC LIVE | {sample.speed:.2f} km/h | brake {sample.brake:.0%} | game gear code {sample.gear}' if sample else 'AC telemetry unavailable, paused or stale — auto R disabled')
                if self.active is not None and self.active != 'Binding':
                    self.telemetry.set(self.telemetry.get() + (' | brake CONFIRMED' if self.engine.brake_ready else ' | brake NOT confirmed'))
                    self.gear.set(gear_name(self.engine.output)); self.reason.set(f'{self.active} | {self.engine.reason}')
        except Exception as exc:
            self.stop(f'Error: {exc}'); logging.exception('Runtime error')
        self.root.after(10, self.tick)

    def close(self):
        self.stop()
        self.ac.close()
        self.input.close()
        self.root.destroy()



def set_windows_app_id():
    if os.name == 'nt':
        try:
            setter = C.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            setter.argtypes = [C.c_wchar_p]
            setter.restype = C.c_long
            if setter('G29ShifterFix.Desktop') != 0:
                logging.warning('Unable to set Windows application identity')
        except Exception:
            logging.exception('Unable to set Windows application identity')


def apply_taskbar_icon(root):
    if os.name != 'nt':
        return
    icon = Path(__file__).with_name('G29-Shifter-Fix.ico')
    if not icon.is_file():
        return
    try:
        from ctypes import wintypes as W
        user = C.windll.user32
        user.GetAncestor.argtypes = [W.HWND, W.UINT]
        user.GetAncestor.restype = W.HWND
        user.LoadImageW.argtypes = [W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT]
        user.LoadImageW.restype = W.HANDLE
        user.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
        user.SendMessageW.restype = W.LPARAM
        hwnd = user.GetAncestor(root.winfo_id(), 2) or root.winfo_id()
        for kind, metric_x, metric_y in ((0, 49, 50), (1, 11, 12)):
            handle = user.LoadImageW(None, str(icon), 1,
                                     user.GetSystemMetrics(metric_x),
                                     user.GetSystemMetrics(metric_y), 0x10)
            if handle:
                # Keep the icon handles alive for the lifetime of the window.
                user.SendMessageW(hwnd, 0x0080, kind, handle)
            else:
                logging.warning('Unable to load native window icon')
    except Exception:
        logging.exception('Unable to apply Windows taskbar icon')

def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(ROOT / 'app.log', maxBytes=1_000_000, backupCount=2, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[handler], format='%(asctime)s %(levelname)s %(message)s')
    set_windows_app_id()
    root = tk.Tk()
    if os.name != 'nt':
        messagebox.showerror('Unsupported OS', 'This application requires Windows. Unit tests can run on other platforms.')
        root.destroy(); return
    try:
        App(root)
    except Exception as exc:
        logging.exception('Initialization failed')
        messagebox.showerror('Initialization failed', str(exc)); root.destroy(); return
    root.mainloop()

if __name__ == '__main__':
    main()
