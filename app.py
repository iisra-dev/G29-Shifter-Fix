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
from game_profiles import GAMES

ROOT = Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'G29ShifterFix'
RULE_DEFAULTS = dict(speed_limit=1.0, brake_min=10, clutch_min=80, auto_reverse=True,
                     require_brake_for_all_reverse=True, brake_hold_ms=150)
DEFAULT = dict(gear_buttons=[13, 14, 15, 16, 17, 18, 19], reverse_button=0, sixth_button=0,
               debounce_ms=30, vjoy_id=1, dll_path='', device_guid='', selected_game='ac',
               **RULE_DEFAULTS)
GAME_KEYS = tuple(GAMES)

REASONS = {
    'Waiting for stable neutral': 'Esperando punto muerto',
    'Invalid input / multiple gears; select neutral': 'Varias marchas detectadas. Vuelve a N.',
    'Neutral': 'Punto muerto',
    'Select neutral first': 'Selecciona punto muerto',
    'Physical gear': 'Marcha física',
    'Physical reverse': 'Marcha atrás física',
    'Physical reverse: clutch': 'R física con embrague',
    'Manual sixth override': '6.ª forzada',
    'Manual reverse override': 'R forzada',
    'Automatic reverse: clutch': 'R por embrague',
    'Automatic reverse: stopped + brake': 'R por freno',
    'Normal sixth / automatic conditions not met': '6.ª normal',
    'Reverse blocked: brake not confirmed; return to N': 'R bloqueada. Vuelve a N.',
}


def load_config():
    try:
        data = json.loads((ROOT / 'config.json').read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('Expected JSON object')
        config = {**DEFAULT, **data}
        if config['selected_game'] not in GAME_KEYS:
            config['selected_game'] = 'ac'
        if not isinstance(config.get('profiles'), dict):
            config['profiles'] = {}
        return config
    except FileNotFoundError:
        return {**DEFAULT, 'profiles': {}}
    except (ValueError, OSError):
        logging.exception('Invalid config; using defaults')
        return {**DEFAULT, 'profiles': {}}


def profile_settings(config, key):
    profile = RULE_DEFAULTS.copy()
    if key == 'ac':
        profile.update({field: config[field] for field in RULE_DEFAULTS})
    saved = config['profiles'].get(key)
    if isinstance(saved, dict):
        profile.update({field: saved[field] for field in RULE_DEFAULTS if field in saved})
    if GAMES[key].port:
        profile['port'] = saved.get('port', GAMES[key].port) if isinstance(saved, dict) else GAMES[key].port
    return profile


def save_config(data):
    path = ROOT / 'config.json'
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2), encoding='utf-8')
    temp.replace(path)


def validate(data, button_count):
    gears = data['gear_buttons']
    if len(gears) != 7 or len(set(gears)) != 7 or any(not 1 <= b <= button_count for b in gears):
        raise ValueError('Las siete marchas deben usar botones distintos dentro del rango del dispositivo.')
    modifiers = [b for b in (data['reverse_button'], data['sixth_button']) if b]
    if len(set(modifiers)) != len(modifiers) or any(b in gears or not 1 <= b <= button_count for b in modifiers):
        raise ValueError('Forzar R y 6.ª necesitan botones libres distintos, o 0 para desactivarlos.')
    if not (0 <= data['debounce_ms'] <= 200 and 1 <= data['vjoy_id'] <= 16):
        raise ValueError('Comprueba el filtro de palanca (0–200 ms) y el dispositivo vJoy (1–16).')
    return data


def validate_profile(profile):
    if not (0.1 <= profile['speed_limit'] <= 5
            and 1 <= profile['brake_min'] <= 100 and 1 <= profile['clutch_min'] <= 100
            and 0 <= profile['brake_hold_ms'] <= 2000):
        raise ValueError('Comprueba la velocidad (0,1–5 km/h), los pedales (1–100 %) y la espera de freno (0–2000 ms).')
    if 'port' in profile and not 1024 <= profile['port'] <= 65535:
        raise ValueError('El puerto UDP debe estar entre 1024 y 65535.')
    return profile


def number(text):
    return float(text.strip().replace(',', '.'))


def configure_theme(root):
    dark = False
    if os.name == 'nt':
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Microsoft\Windows\CurrentVersion\Themes\Personalize') as key:
                dark = winreg.QueryValueEx(key, 'AppsUseLightTheme')[0] == 0
        except OSError:
            pass
    surface, inset, chrome, line, ink, muted, accent, selected = (
        ('#202327', '#191c20', '#2a2e33', '#40464d', '#e6eaed', '#aeb8c2', '#98d5e0', '#263d43')
        if dark else
        ('#f8f9fa', '#ffffff', '#e9edf0', '#cdd4db', '#20272d', '#505c68', '#1d566b', '#e2eff1')
    )
    style = ttk.Style(root)
    style.theme_use('clam')
    style.configure('.', background=surface, foreground=ink, bordercolor=line, lightcolor=line,
                    darkcolor=line, fieldbackground=inset, troughcolor=chrome, font=('Segoe UI', 10))
    style.configure('TNotebook', background=chrome, padding=0)
    style.configure('TNotebook.Tab', padding=(14, 6), background=chrome)
    style.map('TNotebook.Tab', background=[('selected', surface)], foreground=[('selected', accent)])
    style.configure('Chrome.TFrame', background=chrome)
    style.configure('Chrome.TLabel', background=chrome, foreground=muted)
    style.configure('Heading.TLabel', font=('Segoe UI', 11, 'bold'))
    style.configure('Muted.TLabel', foreground=muted)
    style.configure('Gear.TLabel', foreground=accent, background=inset, font=('Consolas', 37, 'bold'))
    style.configure('GearCaption.TLabel', foreground=muted, background=inset)
    style.configure('Gear.TFrame', background=inset, relief='solid', borderwidth=1)
    style.configure('Accent.TButton', background=selected, foreground=accent)
    style.configure('Signal.Horizontal.TProgressbar', background=accent, borderwidth=0)
    style.configure('Treeview', background=inset, fieldbackground=inset, foreground=ink, rowheight=25)
    style.configure('Treeview.Heading', background=chrome, foreground=muted, font=('Segoe UI', 10))
    style.map('Treeview', background=[('selected', selected)], foreground=[('selected', ink)])
    style.map('TEntry', fieldbackground=[('disabled', chrome)], foreground=[('disabled', muted)])
    style.configure('TCombobox', selectbackground=inset, selectforeground=ink, arrowcolor=ink)
    style.map('TCombobox', fieldbackground=[('readonly', inset), ('disabled', chrome)],
              foreground=[('disabled', muted), ('readonly', ink)])
    style.map('TButton', foreground=[('disabled', muted)], background=[('active', selected)])
    root.configure(background=surface)
    return dict(inset=inset, ink=ink, selected=selected, line=line, muted=muted)


class App:
    def __init__(self, root):
        self.root = root
        root.title('G29 Shifter Fix')
        self.colors = configure_theme(root)
        self.input = PhysicalInput()
        self.reader = None
        self.engine = ShiftEngine()
        self.vjoy = None
        self.active = None
        self.instance = None
        self.devices = []
        self.pressed = set()
        self.last_log = None
        self.last_ui = 0.0
        self.bind_at = self.bind_until = 0.0
        self.bind_gear = 0
        self.drag_origin = None
        self.config = load_config()
        self.game_key = self.config['selected_game']
        self.drafts = {}
        self.fields = {}
        self.locked = []
        self.device = tk.StringVar()
        self.game_title = tk.StringVar()
        self.source = tk.StringVar()
        self.setup_text = tk.StringVar()
        self.port = tk.StringVar()
        self.gear = tk.StringVar(value='N')
        self.reason = tk.StringVar(value='Salida detenida')
        self.message = tk.StringVar(value='Selecciona tu volante para probar la palanca.')
        self.signal = {key: tk.StringVar(value='—') for key in ('physical', 'buttons', 'output', 'speed', 'clutch', 'brake', 'game_gear')}
        self.build()
        self.show_profile()
        self.scan(initial=True)
        root.update_idletasks()
        max_width = max(420, root.winfo_screenwidth() - 48)
        max_height = max(400, root.winfo_screenheight() - 105)
        width = min(max_width, max(800, root.winfo_reqwidth() + 8))
        height = min(max_height, max(500, root.winfo_reqheight() + 8))
        root.minsize(min(620, width), min(430, height))
        root.geometry(f'{width}x{height}')
        self.root.after_idle(lambda: apply_taskbar_icon(root))
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.tick()

    def build(self):
        toolbar = ttk.Frame(self.root, style='Chrome.TFrame', padding=(12, 4))
        toolbar.pack(fill='x')
        grip = ttk.Label(toolbar, text='G29 Shifter Fix', cursor='fleur', style='Chrome.TLabel',
                         font=('Segoe UI', 10, 'bold'), padding=(0, 4))
        grip.pack(side='left')
        for binding, handler in (('<ButtonPress-1>', self.begin_move),
                                 ('<B1-Motion>', self.move_window),
                                 ('<ButtonRelease-1>', self.end_move)):
            grip.bind(binding, handler)
        ttk.Button(toolbar, text='Guía', command=self.open_guide).pack(side='right')
        footer = ttk.Frame(self.root, style='Chrome.TFrame', padding=(12, 5))
        footer.pack(side='bottom', fill='x')
        ttk.Label(footer, textvariable=self.message, style='Chrome.TLabel', wraplength=566).pack(side='left')
        save = ttk.Button(footer, text='Guardar ajustes', command=self.save)
        save.pack(side='right')
        self.locked.append(save)
        self.tabs = ttk.Notebook(self.root)
        self.tabs.pack(fill='both', expand=True)
        self.tabs.enable_traversal()
        self.monitor = ttk.Frame(self.tabs, padding=12)
        assignments = ttk.Frame(self.tabs, padding=12)
        profiles = ttk.Frame(self.tabs, padding=12)
        for label, page in (('Monitor', self.monitor), ('Asignaciones', assignments), ('Perfiles', profiles)):
            self.tabs.add(page, text=label)
        self.build_monitor(self.monitor)
        self.build_assignments(assignments)
        self.build_profiles(profiles)

    def build_monitor(self, page):
        header = ttk.Frame(page)
        header.pack(fill='x', pady=(0, 10))
        ttk.Label(header, textvariable=self.game_title, style='Heading.TLabel').pack(side='left')
        self.stop_button = ttk.Button(header, text='Detener', command=self.stop, state='disabled')
        self.stop_button.pack(side='right')
        self.start_button = ttk.Button(header, text='Iniciar salida', style='Accent.TButton', command=lambda: self.start(False))
        self.start_button.pack(side='right', padx=4)
        self.preview_button = ttk.Button(header, text='Vista previa', command=lambda: self.start(True))
        self.preview_button.pack(side='right')
        self.locked.extend((self.start_button, self.preview_button))
        device_row = ttk.Frame(page)
        device_row.pack(fill='x', pady=(0, 10))
        self.combo = ttk.Combobox(device_row, textvariable=self.device, state='readonly')
        self.combo.pack(side='left', fill='x', expand=True)
        self.combo.bind('<<ComboboxSelected>>', self.select)
        refresh = ttk.Button(device_row, text='Actualizar', command=self.scan)
        refresh.pack(side='right', padx=(6, 0))
        self.locked.append(refresh)

        panes = ttk.Frame(page)
        panes.pack(fill='both', expand=True)
        panes.columnconfigure(0, weight=4)
        panes.columnconfigure(1, weight=5)
        panes.rowconfigure(0, weight=1)
        left = ttk.LabelFrame(panes, text='Entradas y salida', padding=10)
        left.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        gear_group = ttk.Frame(left)
        gear_group.pack(fill='x')
        meter = ttk.Frame(gear_group, style='Gear.TFrame', padding=(10, 4))
        meter.pack(side='left', fill='y', padx=(0, 12))
        ttk.Label(meter, text='Marcha virtual', style='GearCaption.TLabel').pack(anchor='w')
        ttk.Label(meter, textvariable=self.gear, style='Gear.TLabel', width=3).pack(anchor='w')
        pairs = ttk.Frame(gear_group)
        pairs.pack(side='left', fill='both', expand=True)
        for row, (key, label) in enumerate((('physical', 'Palanca'), ('buttons', 'Botones'), ('output', 'Botón vJoy'))):
            ttk.Label(pairs, text=label, style='Muted.TLabel').grid(row=row, column=0, sticky='w', pady=2)
            ttk.Label(pairs, textvariable=self.signal[key]).grid(row=row, column=1, sticky='e', padx=(6, 0), pady=2)
        pairs.columnconfigure(1, weight=1)
        self.pedal_bars = {}
        for key, label in (('clutch', 'Embrague'), ('brake', 'Freno')):
            row = ttk.Frame(left)
            row.pack(fill='x', pady=(8, 2))
            ttk.Label(row, text=label).pack(side='left')
            ttk.Label(row, textvariable=self.signal[key]).pack(side='right')
            bar = ttk.Progressbar(left, maximum=100, style='Signal.Horizontal.TProgressbar')
            bar.pack(fill='x')
            self.pedal_bars[key] = bar
        stats = ttk.Frame(left)
        stats.pack(fill='x', pady=(9, 0))
        ttk.Label(stats, text='Velocidad', style='Muted.TLabel').grid(row=0, column=0, sticky='w')
        ttk.Label(stats, textvariable=self.signal['speed']).grid(row=0, column=1, sticky='e')
        ttk.Label(stats, text='Marcha del juego', style='Muted.TLabel').grid(row=1, column=0, sticky='w')
        ttk.Label(stats, textvariable=self.signal['game_gear']).grid(row=1, column=1, sticky='e')
        stats.columnconfigure(1, weight=1)

        history = ttk.LabelFrame(panes, text='Registro de cambios', padding=8)
        history.grid(row=0, column=1, sticky='nsew', padx=(6, 0))
        self.history = ttk.Treeview(history, columns=('in', 'out', 'reason'), show='headings', height=7, selectmode='browse')
        self.history.heading('in', text='Entrada')
        self.history.heading('out', text='Salida')
        self.history.heading('reason', text='Motivo')
        self.history.column('in', width=60, minwidth=52, stretch=False, anchor='center')
        self.history.column('out', width=54, minwidth=44, stretch=False, anchor='center')
        self.history.column('reason', width=182, minwidth=105)
        scroll = ttk.Scrollbar(history, orient='vertical', command=self.history.yview)
        self.history.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        self.history.pack(side='left', fill='both', expand=True)
        ttk.Label(page, textvariable=self.reason, style='Muted.TLabel', wraplength=550).pack(anchor='w', pady=(8, 0))

    def build_assignments(self, page):
        page.columnconfigure(0, weight=3)
        page.columnconfigure(1, weight=2)
        table = ttk.LabelFrame(page, text='Botones físicos', padding=10)
        table.grid(row=0, column=0, sticky='nsew', padx=(0, 6))
        for column, title in enumerate(('Marcha', 'Entrada', 'vJoy', '')):
            ttk.Label(table, text=title, style='Muted.TLabel').grid(row=0, column=column, padx=(0, 8), sticky='w')
        names = ('Primera', 'Segunda', 'Tercera', 'Cuarta', 'Quinta', 'Sexta', 'Marcha atrás')
        for index, name in enumerate(names):
            key = f'gear{index}'
            self.add_assignment(table, index + 1, key, name, self.config['gear_buttons'][index], str(index + 1))
        self.add_assignment(table, 8, 'reverse_button', 'Forzar R', self.config['reverse_button'], '—')
        self.add_assignment(table, 9, 'sixth_button', 'Forzar 6.ª', self.config['sixth_button'], '—')
        ttk.Label(table, text='Mantén pulsado un botón para detectar. 0 desactiva Forzar.',
                  wraplength=280, style='Muted.TLabel').grid(row=10, column=0, columnspan=4, sticky='w', pady=(8, 0))

        output = ttk.LabelFrame(page, text='Salida virtual', padding=10)
        output.grid(row=0, column=1, sticky='new', padx=(6, 0))
        for row, (key, text) in enumerate((('vjoy_id', 'Dispositivo vJoy'), ('debounce_ms', 'Filtro de palanca (ms)'))):
            self.add_number(output, row, key, text, self.config[key])
        self.fields['dll_path'] = tk.StringVar(value=self.config['dll_path'])
        ttk.Label(output, text='DLL de vJoy', style='Muted.TLabel').grid(row=2, column=0, sticky='w', pady=(8, 2))
        dll_entry = ttk.Entry(output, textvariable=self.fields['dll_path'], width=17)
        dll_entry.grid(row=3, column=0, sticky='ew', pady=(0, 8), padx=(0, 7))
        choose = ttk.Button(output, text='Buscar', command=self.browse)
        choose.grid(row=3, column=1, sticky='e', pady=(0, 8))
        self.locked.extend((dll_entry, choose))
        ttk.Separator(output).grid(row=4, column=0, columnspan=2, sticky='ew', pady=4)
        ttk.Label(output, text='Asignar en el juego', style='Heading.TLabel').grid(row=5, column=0, columnspan=2, sticky='w', pady=(4, 6))
        self.bind_choice = ttk.Combobox(output, values=('1', '2', '3', '4', '5', '6', 'R'), width=5, state='readonly')
        self.bind_choice.current(0)
        self.bind_choice.grid(row=6, column=0, sticky='w')
        send = ttk.Button(output, text='Enviar en 5 s', command=self.bind_start)
        send.grid(row=6, column=1, sticky='e')
        self.locked.append(send)
        ttk.Label(output, text='Selecciona la marcha, pulsa Enviar y abre su asignación en el juego.',
                  wraplength=222, style='Muted.TLabel').grid(row=7, column=0, columnspan=2, sticky='w', pady=(8, 0))
        output.columnconfigure(0, weight=1)

    def add_assignment(self, table, row, key, label, value, vjoy):
        ttk.Label(table, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=1)
        self.fields[key] = tk.StringVar(value=value)
        entry = ttk.Entry(table, textvariable=self.fields[key], width=6)
        entry.grid(row=row, column=1, sticky='w', padx=(0, 8), pady=1)
        ttk.Label(table, text=vjoy).grid(row=row, column=2, sticky='w')
        learn = ttk.Button(table, text='Detectar', command=lambda: self.learn(key))
        learn.grid(row=row, column=3, sticky='e', pady=1)
        self.locked.extend((entry, learn))

    def add_number(self, parent, row, key, label, value):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky='w', padx=(0, 8), pady=3)
        self.fields[key] = tk.StringVar(value=value)
        entry = ttk.Entry(parent, textvariable=self.fields[key], width=8)
        entry.grid(row=row, column=1, sticky='e', pady=3)
        self.locked.append(entry)

    def build_profiles(self, page):
        sidebar = ttk.Frame(page)
        sidebar.pack(side='left', fill='y', padx=(0, 12))
        self.games_list = tk.Listbox(sidebar, exportselection=False, activestyle='none', height=13, width=26,
                                    font=('Segoe UI', 10), borderwidth=0, highlightthickness=1,
                                    background=self.colors['inset'], foreground=self.colors['ink'],
                                    selectbackground=self.colors['selected'], selectforeground=self.colors['ink'],
                                    highlightbackground=self.colors['line'], highlightcolor=self.colors['muted'])
        self.games_list.insert(tk.END, *(game.name for game in GAMES.values()))
        scroll = ttk.Scrollbar(sidebar, orient='vertical', command=self.games_list.yview)
        scroll.pack(side='right', fill='y')
        self.games_list.configure(yscrollcommand=scroll.set)
        self.games_list.pack(side='left', fill='both', expand=True)
        self.games_list.bind('<<ListboxSelect>>', self.choose_profile)
        index = GAME_KEYS.index(self.game_key)
        self.games_list.selection_set(index)
        self.games_list.see(index)

        content = ttk.Frame(page)
        content.pack(side='left', fill='both', expand=True)
        ttk.Label(content, textvariable=self.game_title, style='Heading.TLabel').pack(anchor='w')
        ttk.Label(content, textvariable=self.source, style='Muted.TLabel').pack(anchor='w', pady=(2, 7))
        ttk.Label(content, textvariable=self.setup_text, wraplength=360).pack(anchor='w')
        self.port_line = ttk.Frame(content)
        ttk.Label(self.port_line, text='Puerto UDP en 127.0.0.1').pack(side='left', padx=(0, 8))
        port = ttk.Entry(self.port_line, textvariable=self.port, width=9)
        port.pack(side='left')
        self.locked.append(port)
        self.port_line.pack(fill='x', pady=(6, 0))
        rules = ttk.LabelFrame(content, text='Marcha atrás', padding=9)
        self.profile_rules = rules
        self.profile_rules.pack(fill='x', pady=(8, 0))
        for row, (key, label) in enumerate((('speed_limit', 'Velocidad menor de (km/h)'),
                                           ('clutch_min', 'Embrague mínimo (%)'),
                                           ('brake_min', 'Freno mínimo (%)'),
                                           ('brake_hold_ms', 'Mantener freno (ms)'))):
            self.add_number(rules, row, key, label, RULE_DEFAULTS[key])
        for row, (key, text) in enumerate((('auto_reverse', 'Activar R automática'),
                                           ('require_brake_for_all_reverse', 'Exigir freno para R manual')),
                                          start=4):
            self.fields[key] = tk.BooleanVar(value=RULE_DEFAULTS[key])
            check = ttk.Checkbutton(rules, text=text, variable=self.fields[key])
            check.grid(row=row, column=0, columnspan=2, sticky='w', pady=2)
            self.locked.append(check)
        rules.columnconfigure(0, weight=1)

    def show_profile(self):
        game = GAMES[self.game_key]
        settings = self.drafts.get(self.game_key) or profile_settings(self.config, self.game_key)
        self.game_title.set(game.name)
        self.source.set(game.source)
        self.setup_text.set(game.setup)
        self.port.set(settings.get('port', ''))
        if game.port:
            self.port_line.pack(fill='x', pady=(6, 0), before=self.profile_rules)
        else:
            self.port_line.pack_forget()
        for field in RULE_DEFAULTS:
            self.fields[field].set(settings[field])

    def choose_profile(self, event=None):
        selection = self.games_list.curselection()
        if not selection:
            return
        key = GAME_KEYS[selection[0]]
        if key == self.game_key or self.active is not None:
            return
        try:
            self.drafts[self.game_key] = self.collect_profile()
        except ValueError as exc:
            self.games_list.selection_clear(0, tk.END)
            self.games_list.selection_set(GAME_KEYS.index(self.game_key))
            self.message.set(str(exc))
            return
        self.game_key = key
        self.show_profile()
        self.clear_signals()
        self.engine.reset()
        self.reason.set('Selecciona Vista previa para comprobar la telemetría.')
        self.message.set(f'Perfil seleccionado · {GAMES[key].name}')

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

    def open_guide(self):
        webbrowser.open(Path(__file__).with_name('docs').joinpath('User-Manual.html').as_uri())

    def browse(self):
        path = filedialog.askopenfilename(filetypes=[('Interfaz vJoy', 'vJoyInterface.dll'), ('Archivos DLL', '*.dll')])
        if path:
            self.fields['dll_path'].set(path)

    def scan(self, initial=False):
        old = self.instance
        self.devices = [d for d in self.input.scan() if 'vjoy' not in d[1].lower()]
        self.combo['values'] = [f'{name} · {count} botones [ID {key}]' for key, name, _, count in self.devices]
        indexes = [i for i, device in enumerate(self.devices) if device[0] == old]
        if not indexes and (initial or old is None):
            guid = self.config.get('device_guid')
            indexes = [i for i, device in enumerate(self.devices)
                       if (guid and device[2] == guid) or (not guid and 'g29' in device[1].lower())]
        if len(indexes) == 1:
            self.combo.current(indexes[0])
            self.select()
        else:
            self.combo.set('')
            self.instance = None
            self.pressed = set()

    def select(self, event=None):
        index = self.combo.current()
        if index >= 0:
            self.instance = self.devices[index][0]
            self.pressed = set()
            self.message.set('Volante seleccionado')

    def learn(self, key):
        if len(self.pressed) != 1:
            self.message.set('Mantén pulsado un solo botón o marcha y pulsa Detectar.')
            return
        button = next(iter(self.pressed))
        self.fields[key].set(str(button))
        self.message.set(f'Botón físico {button} detectado')

    def collect_profile(self):
        fields = self.fields
        profile = dict(
            speed_limit=number(fields['speed_limit'].get()),
            brake_min=number(fields['brake_min'].get()),
            clutch_min=number(fields['clutch_min'].get()),
            brake_hold_ms=int(fields['brake_hold_ms'].get()),
            auto_reverse=fields['auto_reverse'].get(),
            require_brake_for_all_reverse=fields['require_brake_for_all_reverse'].get(),
        )
        if GAMES[self.game_key].port:
            profile['port'] = int(self.port.get())
        return validate_profile(profile)

    def collect(self, require_device=False):
        device = next((device for device in self.devices if device[0] == self.instance), None)
        if require_device and device is None:
            raise ValueError('Selecciona primero el volante en Monitor.')
        profiles = {**self.config['profiles'], **self.drafts, self.game_key: self.collect_profile()}
        fields = self.fields
        data = {
            **self.config,
            **profiles.get('ac', {}),
            'profiles': profiles,
            'selected_game': self.game_key,
            'gear_buttons': [int(fields[f'gear{index}'].get()) for index in range(7)],
            'reverse_button': int(fields['reverse_button'].get()),
            'sixth_button': int(fields['sixth_button'].get()),
            'debounce_ms': int(fields['debounce_ms'].get()),
            'vjoy_id': int(fields['vjoy_id'].get()),
            'dll_path': fields['dll_path'].get().strip(),
            'device_guid': device[2] if device else self.config['device_guid'],
        }
        return validate(data, device[3] if device else 255)

    def commit_settings(self, data):
        save_config(data)
        self.config = data
        self.drafts.clear()

    def save(self):
        try:
            self.commit_settings(self.collect())
            self.message.set('Ajustes guardados')
        except (ValueError, OSError) as exc:
            messagebox.showerror('Ajustes', str(exc))

    def set_active(self, mode):
        self.active = mode
        self.combo.configure(state='disabled' if mode else 'readonly')
        self.bind_choice.configure(state='disabled' if mode else 'readonly')
        self.games_list.configure(state='disabled' if mode else 'normal')
        for widget in self.locked:
            widget.configure(state='disabled' if mode else 'normal')
        self.stop_button.configure(state='normal' if mode else 'disabled')

    def start(self, preview):
        if self.active is not None:
            return
        try:
            config = self.collect(require_device=not preview)
            profile = config['profiles'][self.game_key]
            if not preview and profile['auto_reverse'] and not config['sixth_button']:
                if not messagebox.askyesno('Marcha atrás automática', 'Al seleccionar 6.ª a baja velocidad con el embrague o el freno, la app puede interpretar R. ¿Iniciar la salida?'):
                    return
            self.reader = GAMES[self.game_key].connect(profile.get('port', 0))
            if not preview:
                self.vjoy = VJoy(config['vjoy_id'], config['dll_path'])
            self.commit_settings(config)
            self.engine = ShiftEngine(Rules(
                speed_limit=profile['speed_limit'],
                brake_min=profile['brake_min'] / 100,
                debounce_ms=config['debounce_ms'],
                auto_reverse=profile['auto_reverse'],
                require_brake_for_all_reverse=profile['require_brake_for_all_reverse'],
                brake_hold_ms=profile['brake_hold_ms'],
                clutch_min=profile['clutch_min'] / 100,
            ))
            self.last_log = None
            self.history.delete(*self.history.get_children())
            self.set_active('Vista previa' if preview else 'Salida virtual')
            self.message.set(f'{self.active} · selecciona N para activar la palanca.')
            logging.info('Started %s for %s', self.active, self.game_key)
        except Exception as exc:
            self.stop(f'No se pudo iniciar: {exc}')
            logging.exception('Start failed')
            messagebox.showerror('No se pudo iniciar', str(exc))

    def bind_start(self):
        if self.active is not None:
            return
        try:
            device_id = int(self.fields['vjoy_id'].get())
            if not 1 <= device_id <= 16:
                raise ValueError('El ID de vJoy debe estar entre 1 y 16.')
            self.vjoy = VJoy(device_id, self.fields['dll_path'].get().strip())
            self.bind_gear = self.bind_choice.current() + 1
            self.bind_at = time.monotonic() + 5.0
            self.bind_until = self.bind_at + 1.5
            self.set_active('Asignación')
            self.tabs.select(self.monitor)
            self.message.set('Abre la asignación del juego y espera el pulso del botón virtual.')
        except Exception as exc:
            self.stop(f'No se pudo emitir el botón: {exc}')
            logging.exception('Binding failed')
            messagebox.showerror('Asignación', str(exc))

    def clear_signals(self):
        for key in ('output', 'speed', 'clutch', 'brake', 'game_gear'):
            self.signal[key].set('—')
        for bar in self.pedal_bars.values():
            bar.configure(value=0)

    def stop(self, message='Salida detenida'):
        if self.vjoy is not None:
            try:
                self.vjoy.close()
            except Exception as exc:
                logging.exception('Output cleanup failed')
                message += f' · No se pudo liberar vJoy: {exc}'
            self.vjoy = None
        if self.reader is not None:
            self.reader.close()
            self.reader = None
        self.set_active(None)
        self.engine.reset()
        self.gear.set('N')
        self.clear_signals()
        self.reason.set('Salida detenida')
        self.message.set(message)
        logging.info('%s', message)

    def record(self, physical, output, reason, sample_data):
        state = (physical, output, reason)
        if state == self.last_log:
            return
        self.last_log = state
        logging.info('Physical=%s Output=%s Reason=%s Telemetry=%s',
                     gear_name(physical), gear_name(output), reason, sample_data)
        self.history.insert('', 0, values=(gear_name(physical), gear_name(output), REASONS.get(reason, reason)))
        older = self.history.get_children()[40:]
        if older:
            self.history.delete(*older)

    def update_monitor(self, inp, output, sample_data, now):
        self.signal['physical'].set(gear_name(inp.gear) if self.instance is not None else '—')
        self.signal['buttons'].set(', '.join(map(str, sorted(self.pressed))) or '—')
        self.signal['output'].set(str(output) if output else '—')
        self.gear.set(gear_name(output))
        if self.active == 'Asignación':
            self.reason.set('Emitiendo botón virtual' if output else f'Asignación en {self.bind_at - now:.1f} s')
            return
        if sample_data is None:
            for key in ('speed', 'game_gear', 'clutch', 'brake'):
                self.signal[key].set('—')
            for bar in self.pedal_bars.values():
                bar.configure(value=0)
            if self.active:
                self.reason.set(f'{REASONS.get(self.engine.reason, self.engine.reason)} · Sin telemetría activa')
            return
        self.signal['speed'].set(f'{sample_data.speed:.1f} km/h'.replace('.', ','))
        game_gear = sample_data.gear + GAMES[self.game_key].gear_offset
        self.signal['game_gear'].set('R' if game_gear < 0 else 'N' if game_gear == 0 else str(game_gear))
        for key in ('clutch', 'brake'):
            value = getattr(sample_data, key)
            self.signal[key].set(f'{value:.0%}' if 0 <= value <= 1.001 else '—')
            self.pedal_bars[key].configure(value=value * 100 if 0 <= value <= 1.001 else 0)
        self.reason.set(REASONS.get(self.engine.reason, self.engine.reason))

    def tick(self):
        now = time.monotonic()
        try:
            if self.instance is not None:
                try:
                    self.pressed = self.input.read(self.instance)
                except Exception:
                    self.stop('Volante desconectado. Pulsa Actualizar para volver a seleccionarlo.')
                    self.instance = None
                    self.pressed = set()
                    self.combo.set('')
                    logging.exception('Input lost')
            sample_data = self.reader.read(now) if self.reader is not None else None
            config = self.config
            inp = decode_buttons(self.pressed, config['gear_buttons'], config['reverse_button'], config['sixth_button'])
            output = 0
            if self.active == 'Asignación':
                if now >= self.bind_until:
                    self.stop('Pulso completado. Puedes asignar otra marcha.')
                else:
                    output = self.bind_gear if now >= self.bind_at else 0
                    self.vjoy.write(output)
            elif self.active:
                output = self.engine.update(inp, sample_data, now)
                if self.vjoy is not None:
                    self.vjoy.write(output)
                self.record(inp.gear, output, self.engine.reason, sample_data)
            if now - self.last_ui >= 0.1:
                self.last_ui = now
                self.update_monitor(inp, output, sample_data, now)
        except Exception as exc:
            self.stop(f'Error: {exc}')
            logging.exception('Runtime error')
        self.root.after(10, self.tick)

    def close(self):
        self.stop()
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
