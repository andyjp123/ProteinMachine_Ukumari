"""Vistas embebidas del banco GIW de UKUMARI.
No crea una ventana raíz ni abre otro puerto. El transporte pertenece a BandaDualApp.
La comunicación de mantenimiento usa DOSIF <comando> en el modo virtual.
"""
import json
import math
import os
import shutil
import time
from collections import deque
from dataclasses import asdict
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

from .experimentos import (
    Pattern, Trial, FeedTailPlan, ScaleSettings, stable_baseline,
    integer, ms, pulses, perfil_dosificacion, patron_experimental,
)

# Paleta administrativa coherente con la vista de usuario de UKUMARI.
FONDO = '#F3F6F4'
BLANCO = '#FFFFFF'
TINTA = '#142019'
MUTED = '#53665A'
BORDE = '#D7E1D9'
VERDE = '#216B2C'
VERDE_SUAVE = '#E7F5E7'
ROJO = '#B91C1C'
AMBAR = '#A05B11'


# Panel Tkinter de ensayos GIW: configuración, controles, diagnóstico y registros.
class PanelDosificacion:
    def __init__(self, notebook, enviar, puede_iniciar, *, virtual, datos=None):
        self.root = notebook.winfo_toplevel()
        self.enviar_serial = enviar
        self.puede_iniciar = puede_iniciar
        self.virtual = virtual
        self.conectado = False
        self.datos = Path(datos or os.environ.get('UKUMARI_DATOS_DOSIFICACION', Path.home() / '.ukumari' / 'dosificacion'))
        self.registros = self.datos / 'registros' / ('virtual' if virtual else 'real')
        self.ready = self.dc_busy = self.x_busy = False
        self.last_rx = self.opened = self.last_ping = 0
        self.last_state_query = 0
        self.last_ui = 0
        self.state_capable = self.controller_pattern = False
        self.firmware_version = ''
        self.mass_samples = deque(maxlen=150)
        self.last_mass = None
        self.last_sample = 0
        self.step_pulses = 0
        self.step_spr = 200
        self.step_target = 0
        self.cal = {'source': 'Arduino HX711 virtual' if virtual else 'Arduino HX711',
                    'factor_counts_per_g': 224.0, 'average_samples': 10}
        self.tare_ready = self.tare_pending = False
        self.tare_requested_at = 0
        self.tare_buttons = []
        self.cup_buttons = []
        self.tab_ui = {}
        self.phase_widgets = []
        try:
            self.scale_settings = ScaleSettings(**json.loads((self.datos / 'balanza.json').read_text(encoding='utf-8'))).validate()
        except (OSError, ValueError, TypeError):
            self.scale_settings = ScaleSettings()
        try:
            self.patterns = [Pattern.from_dict(p) for p in json.loads((self.datos / 'patrones.json').read_text(encoding='utf-8'))]
        except (OSError, ValueError, TypeError, KeyError):
            self.patterns = [patron_experimental()]
        self.trial = None
        self.dose = None
        self.phase = 'idle'
        self.stop_time = 0
        self.end_status = 'completed'
        self.sensor = 'Sin conexión / sin lecturas HX711'
        estilo = ttk.Style(self.root)
        estilo.configure('Banco.TEntry', font=('Arial', 10), padding=(4, 3))
        estilo.configure('Banco.TCombobox', font=('Arial', 10), padding=(4, 3))
        estilo.configure('Banco.TCheckbutton', font=('Arial', 10), background=BLANCO, foreground=TINTA)
        self.status = tk.StringVar(value='Sin conexión')
        self.link_reason = tk.StringVar()
        self.count_text = tk.StringVar(value='Tornillo: 0 vueltas · 0 pasos enviados')
        self.turn_text = tk.StringVar(value='0.00')
        self.phase_text = tk.StringVar(value='Sin conexión')
        self.vessel_short = tk.StringVar(value='Sin lectura del vaso')
        self.result_short = tk.StringVar(value='Sin ensayo todavía')
        self.motor_text = tk.StringVar(value='DC detenido · Tornillo detenido')
        self.mass_text = tk.StringVar(value='— g')
        self.gain_text = tk.StringVar(value='— g')
        self.sensor_text = tk.StringVar(value=self.sensor)
        self.trial_text = tk.StringVar(value='Sin ensayo activo')
        self.vessel_text = tk.StringVar(value='Esperando tara inicial con plataforma vacía')
        self.scale_vars = {k: self.var(v) for k, v in asdict(self.scale_settings).items()}
        self.vaso_virtual = tk.BooleanVar(value=False)
        self.fallo_virtual = tk.StringVar(value='Normal')
        self.flujo_virtual = tk.BooleanVar(value=True)
        self.planta_virtual = tk.StringVar(value='Ensayo posterior')
        self.manual = self.scroll_tab(notebook, 'Control manual')
        self.mass_card(self.manual)
        self.manual_controls()
        if self.virtual:
            self.controles_virtuales()
        self.scale_controls()
        self.diagnostics(self.manual)
        self.dose_tab = self.scroll_tab(notebook, 'Dosificación', graficas=True)
        self.mass_card(self.dose_tab, experiment=True)
        self.dose_controls()
        self.pattern_tab = self.scroll_tab(notebook, 'Experimentos', graficas=True)
        self.mass_card(self.pattern_tab, experiment=True)
        self.pattern_controls()
        self.fill_patterns()
        self.update_controls()

    @property
    def ocupado(self):
        return (self.dc_busy or self.x_busy or self.controller_pattern
                or self.phase != 'idle' or self.tare_pending)

    # Persiste configuraciones del banco en JSON local.
    def guardar_json(self, nombre, data):
        self.datos.mkdir(parents=True, exist_ok=True)
        target = self.datos / nombre
        temp = target.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(target)

    # Lee la configuración de dosificación seleccionada y actualiza sus campos.
    def cargar_perfil(self, nombre):
        if self.ocupado:
            messagebox.showinfo('Perfil', 'Detén la operación antes de cambiar el perfil.', parent=self.root)
            return
        for key, v in asdict(perfil_dosificacion(nombre)).items():
            self.dose_vars[key].set(('Horario' if v == 1 else 'Antihorario') if key == 'screw_dir' else str(v))
        self.preview_dose()

    # Valida y conserva el perfil de ensayo editable del operador.
    def guardar_perfil(self):
        if self.ocupado:
            return
        try:
            plan, _ = self.dose_plan()
            self.guardar_json('dosificacion.json', asdict(plan))
            self.status.set('Perfil de dosificación guardado')
        except (OSError, ValueError) as exc:
            messagebox.showerror('Perfil', str(exc), parent=self.root)

    def button(self, parent, text, command, kind='secondary', **kwargs):
        colors = {
            'primary': (VERDE, BLANCO, '#185322'),
            'stop': (ROJO, BLANCO, '#8C1717'),
            'secondary': (VERDE_SUAVE, '#174D23', '#D4EAD6'),
        }
        bg, fg, active = colors[kind]
        options = dict(bg=bg, fg=fg, activebackground=active, activeforeground=fg,
                       disabledforeground='#AFC0B0' if kind != 'secondary' else '#829184',
                       relief='flat', bd=0, font=('Arial', 10, 'bold'), padx=9, pady=5,
                       cursor='hand2')
        options.update(kwargs)
        return tk.Button(parent, text=text, command=command, **options)

    def card(self, parent, title=None, hint=None):
        outer = tk.Frame(parent, bg=BLANCO, highlightthickness=1,
                         highlightbackground=BORDE)
        if title:
            header = tk.Frame(outer, bg=BLANCO)
            header.pack(fill='x', padx=10, pady=(7, 4))
            tk.Label(header, text=title, font=('Arial', 11, 'bold'),
                     bg=BLANCO, fg=TINTA).pack(anchor='w')
            if hint:
                tk.Label(header, text=hint, font=('Arial', 9), bg=BLANCO,
                         fg=MUTED, wraplength=330, justify='left').pack(anchor='w')
        return outer

    def scroll_tab(self, notebook, title, graficas=False):
        outer = tk.Frame(notebook, bg=FONDO)
        notebook.add(outer, text=title)
        # Los indicadores y las acciones de operación no se desplazan con los parámetros.
        hud = tk.Frame(outer, bg=FONDO)
        hud.pack(fill='x', padx=8, pady=(7, 2))
        actions = tk.Frame(outer, bg=FONDO)
        actions.pack(fill='x', padx=8, pady=(3, 6))
        area = tk.Frame(outer, bg=FONDO)
        area.pack(fill='both', expand=True, padx=8, pady=(0, 6))
        area.rowconfigure(0, weight=1)
        area.columnconfigure(0, weight=3 if graficas else 1)
        scroll = tk.Frame(area, bg=FONDO)
        scroll.grid(row=0, column=0, sticky='nsew', padx=(0, 6 if graficas else 0))
        right = None
        if graficas:
            area.columnconfigure(1, weight=2, minsize=265)
            right = tk.Frame(area, bg=FONDO)
            right.grid(row=0, column=1, sticky='nsew')
        canvas = tk.Canvas(scroll, bg=FONDO, highlightthickness=0, width=1, height=1,
                           yscrollincrement=16)
        bar = ttk.Scrollbar(scroll, orient='vertical', command=canvas.yview)
        bar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.configure(yscrollcommand=bar.set)
        body = tk.Frame(canvas, bg=FONDO)
        win = canvas.create_window((0, 0), window=body, anchor='nw')
        body.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(win, width=e.width))
        self.tab_ui[body] = {'hud': hud, 'actions': actions, 'right': right,
                             'canvas': canvas}

        def wheel(event):
            if notebook.select() != str(outer):
                return
            w = event.widget
            while w is not None and w is not scroll:
                w = getattr(w, 'master', None)
            if w is not scroll:
                return
            # No cambiar el scroll de un ComboBox abierto.
            delta = (-max(1, abs(int(event.delta / 120))) if event.delta > 0 else
                     max(1, abs(int(event.delta / 120)))) if event.delta else (-1 if event.num == 4 else 1)
            canvas.yview_scroll(delta, 'units')
        notebook.bind_all('<MouseWheel>', wheel, add='+')
        notebook.bind_all('<Button-4>', wheel, add='+')
        notebook.bind_all('<Button-5>', wheel, add='+')
        return body

    def mass_card(self, parent, experiment=False):
        hud = self.tab_ui[parent]['hud']
        indicators = tk.Frame(hud, bg=FONDO)
        indicators.pack(fill='x')
        for col, (title, var, color) in enumerate((
                ('MASA TOTAL', self.mass_text, TINTA),
                ('POLVO DOSIFICADO', self.gain_text, VERDE),
                ('VUELTAS', self.turn_text, TINTA),
                ('ESTADO', self.phase_text, VERDE))):
            indicators.columnconfigure(col, weight=1, uniform='metricas')
            tile = tk.Frame(indicators, bg=VERDE_SUAVE if col == 1 else BLANCO,
                            highlightthickness=1, highlightbackground=BORDE)
            tile.grid(row=0, column=col, sticky='nsew', padx=(0, 5 if col < 3 else 0))
            bg = VERDE_SUAVE if col == 1 else BLANCO
            tk.Label(tile, text=title, bg=bg, fg=MUTED, font=('Arial', 9, 'bold')).pack(
                anchor='w', padx=8, pady=(5, 0))
            value = tk.Label(tile, textvariable=var, bg=bg, fg=color,
                             font=('Arial', 13 if col == 3 else 20, 'bold'),
                             anchor='w')
            value.pack(fill='x', padx=8, pady=(0, 5 if col != 3 else 10))
            if col == 3:
                self.phase_widgets.append(value)
        status = tk.Frame(hud, bg=BLANCO, highlightthickness=1, highlightbackground=BORDE)
        status.pack(fill='x', pady=(4, 0))
        tk.Label(status, textvariable=self.vessel_short, bg=BLANCO, fg=TINTA,
                 font=('Arial', 10, 'bold')).pack(side='left', padx=8, pady=3)
        if self.virtual:
            cup = ttk.Checkbutton(status, text='Vaso colocado', variable=self.vaso_virtual,
                                  style='Banco.TCheckbutton',
                                  command=lambda: self.simular('SIM_CUP ' + str(int(self.vaso_virtual.get()))))
            cup.pack(side='left', padx=(2, 6))
            self.cup_buttons.append(cup)
        tare = self.button(status, 'Tara (sin vaso)', self.tare_scale, pady=3)
        tare.pack(side='right', padx=4, pady=2)
        self.tare_buttons.append(tare)
        # Motivo de bloqueo visible aunque se esté desplazando por parámetros.
        tk.Label(hud, textvariable=self.link_reason, bg=FONDO, fg=MUTED,
                 font=('Arial', 9), anchor='w', justify='left', wraplength=720).pack(fill='x', pady=(2, 0))

    def diagnostics(self, parent):
        box = self.card(parent, 'Diagnóstico y mensajes')
        box.pack(fill='x', pady=(0, 8))
        for variable in (self.vessel_text, self.count_text, self.motor_text,
                         self.sensor_text, self.status, self.trial_text):
            tk.Label(box, textvariable=variable, bg=BLANCO, fg=MUTED,
                     font=('Arial', 9), justify='left', anchor='w',
                     wraplength=320 if self.tab_ui[parent]['right'] is not None else 690
                     ).pack(fill='x', padx=10, pady=3)

    # Expone únicamente en simulación las opciones de modificación de la planta virtual.
    def controles_virtuales(self):
        box = self.card(self.manual, 'Simulación y fallos', 'Estas entradas no accionan hardware real.')
        box.pack(fill='x', pady=(0, 8))
        fields = tk.Frame(box, bg=BLANCO)
        fields.pack(fill='x', padx=10, pady=(0, 8))
        self.cup_button = self.cup_buttons[0]
        self.flow_button = ttk.Checkbutton(fields, text='Flujo de polvo disponible', variable=self.flujo_virtual,
                            style='Banco.TCheckbutton',
                            command=lambda: self.simular('SIM_FLOW ' + str(int(self.flujo_virtual.get()))))
        self.flow_button.grid(row=0, column=0, columnspan=2, sticky='w', pady=3)
        tk.Label(fields, text='Sensor HX711', bg=BLANCO, fg=TINTA, font=('Arial', 10)).grid(row=1, column=0, sticky='w')
        self.hx_box = ttk.Combobox(fields, textvariable=self.fallo_virtual, values=['Normal', 'Sin señal', 'Saturación'],
                                    state='readonly', width=16, style='Banco.TCombobox')
        self.hx_box.grid(row=1, column=1, sticky='ew', padx=8, pady=3)
        self.hx_box.bind('<<ComboboxSelected>>', lambda e:self.simular('SIM_HX ' + {'Normal': 'NORMAL', 'Sin señal': 'TIMEOUT', 'Saturación': 'SATURATED'}[self.fallo_virtual.get()]))
        tk.Label(fields, text='Planta simulada', bg=BLANCO, fg=TINTA, font=('Arial', 10)).grid(row=2, column=0, sticky='w')
        self.plant_box = ttk.Combobox(fields, textvariable=self.planta_virtual, values=['Ensayo posterior', 'Calibración inicial'],
                                       state='readonly', width=20, style='Banco.TCombobox')
        self.plant_box.grid(row=2, column=1, sticky='ew', padx=8, pady=3)
        self.plant_box.bind('<<ComboboxSelected>>', lambda e:self.simular('SIM_PLANT ' + ('ENSAYO' if self.planta_virtual.get() == 'Ensayo posterior' else 'INICIAL')))
        fields.columnconfigure(1, weight=1)

    def simular(self, cmd):
        if self.virtual and self.ready:
            self.send(cmd)

    # Canal común de envío de comandos del banco; comunica errores a la interfaz.
    def send(self, command):
        if not self.virtual or not self.conectado or (not self.ready and command != 'HELLO'):
            return False
        return self.enviar_serial('DOSIF ' + command)

    # Actualiza la disponibilidad de controles según la conexión serie.
    def conexion(self, conectado):
        self.conectado = conectado
        if not conectado:
            self.ready = self.dc_busy = self.x_busy = self.controller_pattern = False
            self.tare_pending = self.tare_ready = self.state_capable = False
            self.invalidate_mass()
            self.sensor = 'Sin conexión'
            self.vaso_virtual.set(False)
            self.fallo_virtual.set('Normal')
            self.flujo_virtual.set(True)
            self.planta_virtual.set('Ensayo posterior')
            if self.phase != 'idle':
                self.finish_trial('connection_lost', final=False)
            self.status.set('Desconectado')
        elif self.virtual:
            self.ready = False
            self.last_rx = self.opened = time.monotonic()
            self.last_ping = self.last_state_query = 0
            self.status.set('Identificando Arduino virtual…')
            self.send('HELLO')
        else:
            self.status.set('Firmware de dosificación física pendiente de integración')
        self.update_controls()

    # Coordina la limpieza de estados del panel al solicitar el paro general.
    def preparar_paro_global(self):
        if self.dose:
            self.dose['stop_status'] = 'aborted'
        if self.phase in ('pending', 'running'):
            self.end_status = 'aborted'
        elif self.phase == 'settling':
            self.finish_trial('aborted', final=False)

    # Recibe los eventos seriales del banco y los deriva al procesador de líneas.
    def recibir(self, linea):
        if not self.virtual or not self.conectado:
            return
        self.last_rx = time.monotonic()
        try:
            self.on_line(linea)
        except (ValueError, OSError, IndexError, KeyError) as exc:
            self.send('STOP')
            if self.phase != 'idle':
                self.finish_trial('protocol_or_log_error', final=False)
            self.status.set(f'Error de dosificación: {exc}')

    # Actualiza la adquisición y las transiciones de ensayo de forma periódica.
    def poll(self):
        now = time.monotonic()
        if self.conectado and self.virtual:
            if now - self.last_ping >= 0.5:
                self.last_ping = now
                self.send('PING' if self.ready else 'HELLO')
            if self.ready and self.state_capable and now - self.last_state_query >= 1:
                self.last_state_query = now
                self.send('STATUS')
            if now - self.last_rx > 6:
                self.send('STOP')
                self.ready = self.dc_busy = self.x_busy = self.controller_pattern = False
                self.tare_ready = self.tare_pending = False
                self.invalidate_mass()
                if self.phase != 'idle':
                    self.finish_trial('connection_lost', final=False)
                self.status.set('Dosificación sin respuesta; operación cancelada')
        if self.tare_pending and now - self.tare_requested_at > 7:
            self.tare_pending = self.tare_ready = False
            self.invalidate_mass()
            self.sensor = 'Tara sin confirmar; vuelve a tarar con plataforma vacía'
        if self.trial and self.trial.baseline is not None and self.phase != 'idle' and not self.fresh():
            self.send('STOP')
            self.finish_trial('mass_stale', final=False)
        if self.dose and self.phase == 'running':
            if self.dose['stage'] == 'priming' and now - self.trial.started > self.dose['pre_agitation_ms'] / 1000 + 3:
                self.send('STOP')
                self.finish_trial('screw_start_not_confirmed', final=False)
            elif self.dose['stage'] == 'feeding' and self.dose['cut_requested_at'] is not None and now - self.dose['cut_requested_at'] > 2:
                self.send('STOP')
                self.finish_trial('agitator_cut_not_confirmed', final=False)
        if self.phase == 'pending' and self.trial and now - self.trial.started > 5:
            self.send('STOP')
            self.finish_trial('start_not_confirmed', final=False)
        if self.phase == 'settling' and now - self.stop_time >= self.trial.pattern.settle_ms / 1000:
            self.finish_trial(self.end_status)
        if now - self.last_ui >= 0.2:
            self.last_ui = now
            self.mass_text.set(f'{self.last_mass:.3f} g' if self.fresh() else '— g')
            self.sensor_text.set(self.sensor if self.fresh() or self.last_sample == 0 else 'Lectura desactualizada')
            if self.tare_pending:
                vessel = 'Tarando: deja la plataforma vacía'
            elif not self.tare_ready or not self.fresh():
                vessel = 'Esperando tara y lecturas válidas'
            elif self.last_mass > self.scale_settings.presence_threshold_g:
                try:
                    stable_baseline(self.mass_samples, now, self.scale_settings)
                    vessel = 'Vaso detectado · lectura estable'
                except ValueError:
                    vessel = 'Vaso detectado · esperando estabilidad'
            else:
                vessel = 'Sin vaso detectado'
            self.vessel_text.set(f'{vessel} · Umbral > {self.scale_settings.presence_threshold_g:g} g')
            self.vessel_short.set(
                'Dosificación física no disponible' if not self.virtual else
                'HX711: fallo de lectura' if not self.fresh() and self.fallo_virtual.get() != 'Normal' else vessel)
            self.turn_text.set(f'{self.step_pulses/self.step_spr:.2f}')
            self.motor_text.set(f'DC: {"activo" if self.dc_busy else "detenido"} · Tornillo: {"activo" if self.x_busy else "detenido"}')
            self.update_controls()
            self.draw_graph()

    # Recalcula los controles disponibles conforme a la conexión y al estado de la prueba.
    def update_controls(self):
        habilitado = self.virtual and self.ready and self.conectado
        idle = habilitado and self.puede_iniciar() and self.phase == 'idle' and not self.controller_pattern and not self.tare_pending
        def estado(w, enabled):
            w.configure(state='normal' if enabled else 'disabled')
        for button in (self.dc_start, self.dc_cycle):
            estado(button, idle and not self.dc_busy)
        estado(self.x_start, idle and not self.x_busy)
        estado(self.zero_btn, idle and not self.x_busy)
        estado(self.dc_stop, habilitado and self.phase == 'idle' and self.dc_busy)
        estado(self.x_stop, habilitado and self.phase == 'idle' and self.x_busy)
        ambos = idle and not self.dc_busy and not self.x_busy
        estado(self.pattern_start, ambos)
        estado(self.dose_start, ambos and self.tare_ready and self.fresh())
        estado(self.target_entry, not self.ocupado)
        estado(self.dose_stop, habilitado and self.ocupado)
        estado(self.pattern_stop, habilitado and self.ocupado)
        for button in self.tare_buttons:
            estado(button, ambos)
        if self.virtual:
            for cup in self.cup_buttons:
                estado(cup, habilitado and not self.tare_pending and self.puede_iniciar())
            estado(self.flow_button, habilitado)
            self.hx_box.configure(state='readonly' if habilitado else 'disabled')
            self.plant_box.configure(state='readonly' if ambos else 'disabled')
        if not self.virtual:
            reason = 'Dosificación física pendiente · usa Arduino virtual para ensayar.'
        elif not habilitado:
            reason = 'Conecta Arduino virtual para activar los controles.'
        elif not self.puede_iniciar():
            reason = 'Banda, bomba o pago en curso · controles bloqueados.'
        elif self.tare_pending:
            reason = 'Tara en curso: plataforma vacía.'
        elif self.phase != 'idle':
            reason = 'Ensayo activo · puedes detenerlo sin salir de la pestaña.'
        elif self.dc_busy or self.x_busy:
            reason = 'Control manual activo.'
        else:
            reason = 'Listo para pruebas de mantenimiento.'
        self.link_reason.set(reason)
        self.actualizar_panel_visual(habilitado)

    def actualizar_panel_visual(self, habilitado):
        """Presentación del estado: no cambia el protocolo ni decide el control."""
        if not habilitado:
            phase, color = ('No disponible' if not self.virtual else 'Sin conexión'), MUTED
        elif self.tare_pending:
            phase, color = 'Tarando', AMBAR
        elif self.phase == 'pending':
            phase, color = 'Iniciando', AMBAR
        elif self.phase == 'settling':
            phase, color = 'Asentamiento', AMBAR
        elif self.phase == 'running':
            phase = {'priming': 'Preagitación', 'feeding': 'Alimentación',
                     'draining': 'Descarga residual'}.get(self.dose.get('stage') if self.dose else '', 'Ensayo activo')
            color = VERDE
        elif self.dc_busy or self.x_busy:
            phase, color = 'Control manual', VERDE
        elif not self.puede_iniciar():
            phase, color = 'Bloqueado', AMBAR
        elif not self.tare_ready or not self.fresh():
            phase, color = 'Sin masa válida', AMBAR
        else:
            phase, color = 'En espera', VERDE
        self.phase_text.set(phase)
        for label in self.phase_widgets:
            label.configure(fg=color)
        if self.trial and self.trial.closed:
            meta = self.trial.meta
            status = {'completed': 'Ensayo finalizado', 'target_reached': 'Objetivo alcanzado',
                      'drain_turn_limit': 'Límite de descarga', 'feed_limit_reached': 'Límite de alimentación',
                      'aborted': 'Ensayo detenido', 'vessel_removed': 'Vaso retirado',
                      'sensor_error': 'Fallo del sensor', 'mass_stale': 'Masa no actualizada',
                      'connection_lost': 'Conexión perdida', 'timeout': 'Tiempo agotado',
                      'start_failed': 'Error al iniciar', 'send_failed': 'Error de envío',
                      'start_not_confirmed': 'Inicio sin confirmar', 'screw_start_not_confirmed': 'Tornillo sin confirmar',
                      'agitator_cut_not_confirmed': 'Corte sin confirmar',
                      'protocol_or_log_error': 'Error de registro o protocolo',
                      'error': 'Ensayo interrumpido'}.get(meta.get('status'), 'Ensayo interrumpido')
            dose = meta.get('dispensed_g')
            error = meta.get('target_error_g')
            if dose is None:
                detail = 'Sin medición final'
            elif error is not None:
                within = 'Dentro de tolerancia' if meta.get('within_configured_tolerance') is True else 'Fuera de tolerancia'
                detail = f'{dose:.3f} g · Error {error:+.3f} g\n{within}'
            else:
                detail = f'{dose:.3f} g · {self.step_pulses/self.step_spr:.2f} vueltas'
            self.result_short.set(f'{status}\n{detail}')
        elif self.phase != 'idle':
            self.result_short.set(f'{phase} · registrando…')
        else:
            self.result_short.set('Sin ensayo todavía')

    def var(self, value):
        return tk.StringVar(value=str(value))


    def field(self, parent, row, title, var, options=None, width=13):
        tk.Label(parent, text=title, bg=BLANCO, fg=TINTA, font=('Arial', 10),
                 wraplength=170, justify='left').grid(row=row, column=0, sticky='w', pady=4, padx=(0, 6))
        if options:
            w = ttk.Combobox(parent, textvariable=var, values=options, state='readonly',
                             width=width, font=('Arial', 10), style='Banco.TCombobox')
        else:
            w = ttk.Entry(parent, textvariable=var, width=width, font=('Arial', 10),
                          style='Banco.TEntry')
        w.grid(row=row, column=1, sticky='ew', pady=4)
        parent.columnconfigure(1, weight=1)
        return w

    def form_card(self, parent, title):
        box = self.card(parent, title)
        box.pack(fill='x', pady=(0, 7))
        form = tk.Frame(box, bg=BLANCO)
        form.pack(fill='x', padx=10, pady=(0, 8))
        return form

    # Construye los formularios de accionamiento manual de agitador y tornillo.
    def manual_controls(self):
        # Acciones fijas; el ajuste de parámetros puede desplazarse.
        actions = self.tab_ui[self.manual]['actions']
        for col in (0, 1):
            actions.columnconfigure(col, weight=1, uniform='motor')
        dc_actions = tk.Frame(actions, bg=FONDO)
        dc_actions.grid(row=0, column=0, sticky='ew', padx=(0, 5))
        x_actions = tk.Frame(actions, bg=FONDO)
        x_actions.grid(row=0, column=1, sticky='ew')
        self.dc_start = self.button(dc_actions, 'Girar DC', lambda:self.manual_dc(False), 'primary')
        self.dc_cycle = self.button(dc_actions, 'Alternar', lambda:self.manual_dc(True))
        self.dc_stop = self.button(dc_actions, 'Detener DC', lambda:self.send('DCSTOP'), 'stop')
        for b in (self.dc_start, self.dc_cycle, self.dc_stop):
            b.pack(side='left', fill='x', expand=True, padx=(0, 3))
        self.x_start = self.button(x_actions, 'Iniciar tornillo', self.manual_step, 'primary')
        self.x_stop = self.button(x_actions, 'Detener tornillo', lambda:self.send('XSTOP'), 'stop')
        self.x_start.pack(side='left', fill='x', expand=True, padx=(0, 3))
        self.x_stop.pack(side='left', fill='x', expand=True)
        row = tk.Frame(self.manual, bg=FONDO)
        row.pack(fill='x', pady=(0, 6))
        for col in (0, 1):
            row.columnconfigure(col, weight=1, uniform='motor')
        dc_box = self.card(row, 'Agitador DC')
        dc_box.grid(row=0, column=0, sticky='nsew', padx=(0, 5))
        step_box = self.card(row, 'Tornillo sinfín')
        step_box.grid(row=0, column=1, sticky='nsew')
        dc = tk.Frame(dc_box, bg=BLANCO)
        dc.pack(fill='x', padx=10, pady=(0, 8))
        step = tk.Frame(step_box, bg=BLANCO)
        step.pack(fill='x', padx=10, pady=(0, 8))
        self.d_pwm, self.d_time, self.d_pause, self.d_dir = [self.var(x) for x in (150, 5, 1, 'Horario')]
        self.field(dc, 0, 'PWM (0–255)', self.d_pwm)
        slider = ttk.Scale(dc, from_=0, to=255, command=lambda n: self.d_pwm.set(str(round(float(n)))))
        slider.set(150)
        slider.grid(row=1, columnspan=2, sticky='ew', pady=(0, 4))
        self.field(dc, 2, 'Tiempo por sentido (s)', self.d_time)
        self.field(dc, 3, 'Pausa de inversión (s)', self.d_pause)
        self.field(dc, 4, 'Sentido', self.d_dir, ['Horario', 'Antihorario'])
        self.x_steps, self.x_speed, self.x_qty, self.x_mode, self.x_dir = [self.var(x) for x in (200, 100, 1, 'Vueltas', 'Horario')]
        for i, (title, var) in enumerate([('Pasos por vuelta', self.x_steps), ('Velocidad (pasos/s)', self.x_speed),
                                       ('Cantidad (pasos o vueltas)', self.x_qty)]):
            self.field(step, i, title, var)
        self.field(step, 3, 'Modo', self.x_mode, ['Vueltas', 'Pasos', 'Continuo'])
        self.field(step, 4, 'Sentido', self.x_dir, ['Horario', 'Antihorario'])
        self.zero_btn = self.button(step, 'Poner contador a cero', self.reset_counter)
        self.zero_btn.grid(row=5, columnspan=2, sticky='ew', pady=(3, 0))

    def graph_panel(self, parent):
        right = self.tab_ui[parent]['right']
        box = self.card(right)
        box.pack(fill='both', expand=True)
        header = tk.Frame(box, bg=BLANCO)
        header.pack(fill='x', padx=9, pady=(7, 2))
        tk.Label(header, text='Ganancia de peso', bg=BLANCO, fg=TINTA,
                 font=('Arial', 11, 'bold')).pack(side='left')
        tk.Label(header, text='g · tiempo (s)', bg=BLANCO, fg=MUTED, font=('Arial', 9)).pack(side='right')
        footer = tk.Frame(box, bg=BLANCO)
        footer.pack(side='bottom', fill='x', padx=8, pady=(3, 7))
        tk.Label(footer, textvariable=self.result_short, bg=BLANCO, fg=TINTA,
                 font=('Arial', 10, 'bold'), justify='left', wraplength=255).pack(anchor='w', pady=(0, 4))
        self.button(footer, 'Exportar CSV', self.export_csv).pack(fill='x')
        graph = tk.Canvas(box, bg=BLANCO, height=100, width=1, highlightthickness=0)
        graph.pack(fill='both', expand=True, padx=4)
        graph.bind('<Configure>', lambda e:self.draw_graph())
        return graph

    # Construye la edición de patrones temporales de ensayo.
    def pattern_controls(self):
        actions = self.tab_ui[self.pattern_tab]['actions']
        self.without_mass = tk.BooleanVar(value=False)
        ttk.Checkbutton(actions, text='Ensayo sin masa', variable=self.without_mass).pack(side='left', padx=4)
        self.pattern_stop = self.button(actions, 'Detener ensayo', self.stop_all, 'stop')
        self.pattern_stop.pack(side='right', padx=(3, 0))
        self.pattern_start = self.button(actions, 'Iniciar experimento', self.start_pattern, 'primary')
        self.pattern_start.pack(side='right')
        self.graph = self.graph_panel(self.pattern_tab)
        box = self.card(self.pattern_tab, 'Patrón experimental')
        box.pack(fill='x', pady=(0, 7))
        self.pattern_select = ttk.Combobox(box, state='readonly', style='Banco.TCombobox', font=('Arial', 10))
        self.pattern_select.pack(fill='x', padx=10, pady=(0, 5))
        self.pattern_select.bind('<<ComboboxSelected>>', self.load_pattern)
        self.p = {k: self.var(v) for k, v in [('name', 'Nuevo patrón'), ('steps', 200), ('turns', 5), ('speed', 100),
            ('x_dir', 'Horario'), ('pwm', 150), ('dc_dir', 'Horario'), ('on', 1), ('interval', 3), ('delay', 0),
            ('settle', 2), ('dc_mode', 'Sentido fijo'), ('reverse_pause', 0.5)]}
        named = tk.Frame(box, bg=BLANCO)
        named.pack(fill='x', padx=10, pady=(0, 4))
        self.field(named, 0, 'Nombre', self.p['name'])
        buttons = tk.Frame(box, bg=BLANCO)
        buttons.pack(fill='x', padx=10, pady=(0, 8))
        self.button(buttons, 'Guardar patrón', self.save_pattern).pack(side='left', expand=True, fill='x', padx=(0, 3))
        self.button(buttons, 'Eliminar', self.delete_pattern).pack(side='left')
        torque = self.form_card(self.pattern_tab, 'Tornillo')
        fields = [('Pasos por vuelta', 'steps'), ('Vueltas objetivo', 'turns'), ('Velocidad (pasos/s)', 'speed'), ('Sentido', 'x_dir')]
        for i, (title, key) in enumerate(fields):
            self.field(torque, i, title, self.p[key], ['Horario', 'Antihorario'] if key == 'x_dir' else None)
        ag = self.form_card(self.pattern_tab, 'Agitación simultánea')
        fields = [('PWM (0–255)', 'pwm'), ('Primer sentido', 'dc_dir'), ('Modo', 'dc_mode'), ('Pausa de inversión (s)', 'reverse_pause'),
                  ('Duración por sentido (s)', 'on'), ('Intervalo entre inicios (s)', 'interval'), ('Primera activación tras (s)', 'delay'),
                  ('Asentamiento final (s)', 'settle')]
        for i, (title, key) in enumerate(fields):
            self.field(ag, i, title, self.p[key], ['Horario', 'Antihorario'] if key == 'dc_dir' else
                ['Sentido fijo', 'Alternar activaciones', 'Ambos sentidos por ciclo'] if key == 'dc_mode' else None,
                width=20 if key == 'dc_mode' else 13)
        self.agitate = tk.BooleanVar(value=True)
        ttk.Checkbutton(ag, text='Agitador activo junto al tornillo', variable=self.agitate,
                        state='disabled', style='Banco.TCheckbutton').grid(row=8, columnspan=2, sticky='w')
        self.diagnostics(self.pattern_tab)
        log = self.card(self.pattern_tab, 'Eventos del ensayo')
        log.pack(fill='x', pady=(0, 6))
        self.events = tk.Listbox(log, height=5, bg=BLANCO, fg=TINTA, relief='flat', font=('Consolas', 9))
        self.events.pack(fill='x', padx=8, pady=(0, 8))

    # Construye los campos de parámetros del control gravimétrico.
    def dose_controls(self):
        defaults = asdict(perfil_dosificacion())
        try:
            saved = json.loads((self.datos / 'dosificacion.json').read_text(encoding='utf-8'))
            saved.pop('pause_ms', None)
            plan = FeedTailPlan(**saved)
            plan.command()
            defaults = asdict(plan)
        except (OSError, ValueError, TypeError):
            pass
        self.dose_vars = {k: self.var(('Horario' if int(v) == 1 else 'Antihorario') if k == 'screw_dir' else v)
                          for k, v in defaults.items()}
        actions = self.tab_ui[self.dose_tab]['actions']
        tk.Label(actions, text='Objetivo (g)', bg=FONDO, fg=TINTA,
                 font=('Arial', 10, 'bold')).pack(side='left', padx=(0, 4))
        self.target_entry = ttk.Entry(actions, textvariable=self.dose_vars['target_g'],
                                      width=6, font=('Arial', 12, 'bold'), style='Banco.TEntry')
        self.target_entry.pack(side='left', padx=(0, 6))
        self.dose_stop = self.button(actions, 'Detener dosis', self.stop_all, 'stop')
        self.dose_stop.pack(side='right', padx=(3, 0))
        self.dose_start = self.button(actions, 'Iniciar dosis', self.start_dose, 'primary')
        self.dose_start.pack(side='right', padx=(3, 0))
        self.button(actions, 'Previsión', self.preview_dose).pack(side='right')
        self.dose_graph = self.graph_panel(self.dose_tab)
        profiles = self.card(self.dose_tab, 'Perfil de dosificación')
        profiles.pack(fill='x', pady=(0, 7))
        row = tk.Frame(profiles, bg=BLANCO)
        row.pack(fill='x', padx=9, pady=(0, 5))
        self.button(row, 'Último ensayo', lambda:self.cargar_perfil('ultimo')).pack(side='left', padx=(0, 3))
        self.button(row, 'Inicial', lambda:self.cargar_perfil('inicial')).pack(side='left', padx=(0, 3))
        self.button(row, 'Guardar', self.guardar_perfil).pack(side='left')
        self.dose_preview = tk.StringVar(value='Consulta la previsión del corte según el perfil.')
        tk.Label(profiles, textvariable=self.dose_preview, bg=BLANCO, fg=VERDE,
                 font=('Arial', 10), wraplength=320, justify='left', anchor='w').pack(fill='x', padx=10, pady=(0, 7))
        groups = [
            ('Corte por masa', [('Caudal (g/vuelta)', 'feed_g_per_turn'), ('Residual previsto (g)', 'residual_g'),
                               ('Descarga máxima (vueltas)', 'drain_turns'), ('Margen (g)', 'cut_margin_g'),
                               ('Tolerancia (g)', 'tolerance_g')]),
            ('Tornillo', [('Pasos por vuelta', 'steps'), ('Velocidad (pasos/s)', 'speed'), ('Sentido fijo', 'screw_dir'),
                         ('Factor límite alimentación', 'feed_limit_multiplier')]),
            ('Agitador y asentamiento', [('Ciclos previos (0–10)', 'pre_agitation_cycles'), ('PWM (1–255)', 'agitator_pwm'),
                      ('Tiempo por sentido (ms)', 'agitator_on_ms'), ('Pausa de inversión (ms)', 'agitator_pause_ms'),
                      ('Asentamiento final (ms)', 'settle_ms')])]
        for name, fields in groups:
            form = self.form_card(self.dose_tab, name)
            for i, (title, key) in enumerate(fields):
                self.field(form, i, title, self.dose_vars[key], ['Horario', 'Antihorario'] if key == 'screw_dir' else None)
        self.diagnostics(self.dose_tab)
        self.preview_dose()

    # Valida los campos del formulario y crea un plan de alimentación y descarga.
    def dose_plan(self):
        data = {k: v.get() for k, v in self.dose_vars.items()}
        data['screw_dir'] = self.direction(self.dose_vars['screw_dir'])
        plan = FeedTailPlan(**data)
        return plan, plan.values()


    def preview_dose(self):
        try:
            _, v = self.dose_plan()
            self.dose_preview.set(f"Corte del agitador: {v['cutoff_g']:.3f} g\n"
                f"Preagitación: {v['pre_agitation_ms']/1000:g} s · Alimentación ≈ {v['feed_time_s_estimate']:.1f} s\n"
                f"Corte total ≈ {v['total_cutoff_time_s_estimate']:.1f} s · Descarga ≤ {v['drain_turns']:g} vueltas. "
                "El corte real usa la balanza.")
        except ValueError as exc:
            messagebox.showerror('Previsión', str(exc))


    # Inicia el ensayo gravimétrico cuando las condiciones del banco lo permiten.
    def start_dose(self):
        if not self.puede_iniciar() or not self.ready or self.phase != 'idle' or self.dc_busy or self.x_busy or self.controller_pattern:
            return
        try:
            plan, v = self.dose_plan()
            command = plan.command()
            if self.tare_pending or not self.tare_ready or not self.fresh():
                raise ValueError('Espera la tara inicial y coloca el vaso en la plataforma.')
            baseline = stable_baseline(self.mass_samples, time.monotonic(), self.scale_settings)
            total = v['feed_limit_steps'] + v['tail_steps']
            p = Pattern(name=f"Dosificación {v['target_g']:g} g · Corte de agitación", steps=v['steps'],
                        turns=str(total / v['steps']), speed=v['speed'], x_dir=v['screw_dir'], agitator=True,
                        pwm=v['agitator_pwm'], on_ms=v['agitator_on_ms'], dc_mode=2,
                        interval_ms=2*(v['agitator_on_ms'] + v['agitator_pause_ms']),
                        reverse_pause_ms=v['agitator_pause_ms'], settle_ms=v['settle_ms'])
            self.guardar_json('dosificacion.json', asdict(plan))
            self.trial = Trial(self.registros, p, baseline, dict(self.cal))
            self.trial.meta.update(simulated=self.virtual, operation='feed_then_drain', target_g=v['target_g'],
                control_model=v, scale_settings=asdict(self.scale_settings), vessel_baseline_g=baseline,
                control_mass_filter='mean of instantaneous samples in last 0.3 seconds',
                calibration_warning='Sensor underreads external balance in supplied experiments; factor224 unchanged')
            self.trial.save_meta()
            self.dose = dict(v, stop_status=None, stage='priming', cut_requested_at=None)
            self.phase = 'pending'
            self.gain_text.set('0.000 g')
            self.trial_text.set(f"Tara aplicada: 0 g. Primero agitación previa; cortar agitación a {v['cutoff_g']:.3f} g.")
            self.preview_dose()
            if self.send(command):
                self.x_busy = self.dc_busy = True
            else:
                self.finish_trial('send_failed', final=False)
        except (ValueError, OSError) as exc:
            if self.trial and not self.trial.closed:
                self.send('STOP')
                self.finish_trial('start_failed', final=False)
            messagebox.showerror('Dosificación', str(exc))


    @staticmethod
    def direction(var):
        return 1 if var.get() == 'Horario' else -1


    def current_pattern(self):
        p = Pattern(name=self.p['name'].get().strip() or 'Sin nombre',
            steps=integer(self.p['steps'].get(), 1, 10000, 'Pasos/vuelta'), turns=self.p['turns'].get(),
            speed=integer(self.p['speed'].get(), 1, 1000, 'Velocidad'), x_dir=self.direction(self.p['x_dir']),
            pwm=integer(self.p['pwm'].get(), 0, 255, 'PWM'), dc_dir=self.direction(self.p['dc_dir']),
            on_ms=ms(self.p['on'].get(), 100), interval_ms=ms(self.p['interval'].get(), 100),
            delay_ms=ms(self.p['delay'].get()), agitator=True, settle_ms=ms(self.p['settle'].get(), 500, 30000),
            dc_mode=['Sentido fijo', 'Alternar activaciones', 'Ambos sentidos por ciclo'].index(self.p['dc_mode'].get()),
            reverse_pause_ms=ms(self.p['reverse_pause'].get(), 200, 30000))
        p.command()
        return p


    def fill_patterns(self):
        self.pattern_select['values'] = [p.name for p in self.patterns]
        if self.patterns:
            self.pattern_select.current(0)
            self.load_pattern()


    def load_pattern(self, *_):
        index = self.pattern_select.current()
        if index < 0:
            return
        p = asdict(self.patterns[index])
        for k in ('name', 'steps', 'turns', 'speed', 'pwm'):
            self.p[k].set(p[k])
        for k in ('x_dir', 'dc_dir'):
            self.p[k].set('Horario' if p[k] == 1 else 'Antihorario')
        for k in ('on', 'interval', 'delay', 'settle'):
            self.p[k].set(p[k + '_ms'] / 1000)
        self.p['dc_mode'].set(['Sentido fijo', 'Alternar activaciones', 'Ambos sentidos por ciclo'][p['dc_mode']])
        self.p['reverse_pause'].set(p['reverse_pause_ms'] / 1000)
        self.agitate.set(p['agitator'])


    def save_pattern(self):
        try:
            p = self.current_pattern()
            patterns = [v for v in self.patterns if v.name != p.name] + [p]
            self.guardar_json('patrones.json', [asdict(v) for v in patterns])
            self.patterns = patterns
            self.fill_patterns()
            self.pattern_select.current(len(patterns) - 1)
            self.load_pattern()
        except (ValueError, OSError) as e:
            messagebox.showerror('Patrón', str(e))


    def delete_pattern(self):
        i = self.pattern_select.current()
        if i < 0:
            return
        try:
            patterns = self.patterns[:i] + self.patterns[i + 1:]
            self.guardar_json('patrones.json', [asdict(v) for v in patterns])
            self.patterns = patterns
            self.pattern_select.set('')
            self.fill_patterns()
        except OSError as e:
            messagebox.showerror('Patrones', str(e))


    # Comprueba que las mediciones disponibles sean suficientemente recientes.
    def fresh(self):
        return self.last_mass is not None and time.monotonic() - self.last_sample < 2


    # Calcula la referencia a partir de la ventana de muestras de masa disponible.
    def mean_mass(self):
        now = time.monotonic()
        data = [mass for t, mass in self.mass_samples if now - t <= 1]
        if not data:
            raise ValueError('No hay lecturas de masa recientes del HX711.')
        return sum(data) / len(data)


    # Construye los parámetros y controles de calibración y tara.
    def scale_controls(self):
        box = self.form_card(self.manual, 'Balanza · HX711')
        for i, (title, key) in enumerate([('Masa nominal del vaso (g)', 'vessel_mass_g'),
                                      ('Umbral presencia (g)', 'presence_threshold_g'),
                                      ('Variación máxima (g)', 'stability_range_g')]):
            self.field(box, i, title, self.scale_vars[key])
        self.button(box, 'Aplicar y guardar', self.save_scale_settings).grid(row=3, columnspan=2, sticky='ew', pady=4)
        tk.Label(box, text='Factor de calibración: 224 cuentas/g. Tara física con plataforma vacía.',
                 bg=BLANCO, fg=MUTED, font=('Arial', 9), wraplength=650, justify='left').grid(row=4, columnspan=2, sticky='w')

    def save_scale_settings(self):
        if self.phase != 'idle' or self.dc_busy or self.x_busy or self.controller_pattern or self.tare_pending:
            messagebox.showinfo('Balanza', 'Termina el ensayo y detén los motores antes de cambiar parámetros.')
            return
        try:
            settings = ScaleSettings(**{k: float(v.get().replace(',', '.')) for k, v in self.scale_vars.items()}).validate()
            self.guardar_json('balanza.json', asdict(settings))
            self.scale_settings = settings
            self.status.set('Parámetros de balanza guardados')
        except (ValueError, OSError) as exc:
            messagebox.showerror('Balanza', str(exc))


    def invalidate_mass(self):
        self.mass_samples.clear()
        self.last_mass = None
        self.last_sample = 0


    # Solicita tara con confirmación de plataforma vacía y espera el resultado del firmware.
    def tare_scale(self):
        if not self.puede_iniciar() or not self.ready or self.phase != 'idle' or self.dc_busy or self.x_busy or self.controller_pattern or self.tare_pending:
            return
        if not messagebox.askokcancel('Tarear balanza', 'Retira el vaso y cualquier objeto. Deja el carro detenido y la plataforma vacía.\n¿Realizar la tara ahora?'):
            return
        if self.send('TARE'):
            self.tare_ready = False
            self.tare_pending = True
            self.tare_requested_at = time.monotonic()
            self.invalidate_mass()
            self.sensor = 'Esperando confirmación de tara…'


    # Valida el ensayo y solicita movimiento del agitador en un sentido o en ciclo.
    def manual_dc(self, cycle):
        if not self.puede_iniciar() or not self.ready or self.dc_busy or self.tare_pending or self.phase != 'idle':
            return
        try:
            pwm = integer(self.d_pwm.get(), 0, 255, 'PWM')
            duration = ms(self.d_time.get(), 100)
            pause = ms(self.d_pause.get(), 200, 30000)
            if self.send(f'{"CYCLE" if cycle else "RUN"} {pwm} {1 if cycle else self.direction(self.d_dir)} {duration} {pause}'):
                self.dc_busy = True
        except ValueError as e:
            messagebox.showerror('DC', str(e))


    # Convierte la cantidad solicitada en pulsos y solicita la prueba del tornillo.
    def manual_step(self):
        if not self.puede_iniciar() or not self.ready or self.x_busy or self.tare_pending or self.phase != 'idle':
            return
        try:
            n = pulses(self.x_qty.get(), self.x_steps.get(), self.x_mode.get())
            speed = integer(self.x_speed.get(), 1, 1000, 'Velocidad')
            continuous = int(self.x_mode.get() == 'Continuo')
            spr = integer(self.x_steps.get(), 1, 10000, 'Pasos/vuelta')
            if self.send(f'XRUN {continuous} {self.direction(self.x_dir)} {n} {speed} {spr}'):
                self.x_busy = True
        except ValueError as e:
            messagebox.showerror('Tornillo', str(e))


    def reset_counter(self):
        if self.ready and not self.x_busy and self.phase == 'idle':
            self.send('XZERO')
        else:
            messagebox.showinfo('Contador', 'Detén el tornillo y termina el ensayo antes de poner el contador a cero.')


    # Inicia el patrón de ensayo y su registro de resultados.
    def start_pattern(self):
        if not self.puede_iniciar() or not self.ready or self.phase != 'idle' or self.dc_busy or self.x_busy:
            return
        try:
            p = self.current_pattern()
            baseline = None
            no_mass = self.without_mass.get()
            if self.tare_pending:
                raise ValueError('Espera a que termine la tara.')
            if not no_mass:
                if not self.tare_ready or not self.fresh():
                    raise ValueError('Necesitas una tara confirmada y lecturas recientes antes de colocar el vaso.')
                baseline = stable_baseline(self.mass_samples, time.monotonic(), self.scale_settings)
            self.trial = Trial(self.registros, p, baseline, dict(self.cal), no_mass)
            self.trial.meta.update(simulated=self.virtual, scale_settings=asdict(self.scale_settings),
                baseline_mass_samples=sum(time.monotonic() - t <= 1.1 for t, _ in self.mass_samples) if baseline is not None else 0,
                vessel_baseline_g=baseline)
            self.trial.save_meta()
            self.phase = 'pending'
            self.trial.row(event='COMMAND', quality='event')
            self.gain_text.set('0.000 g' if baseline is not None else '— g')
            self.trial_text.set('Tara del experimento aplicada: 0 g de polvo. Esperando inicio…')
            if self.send(p.command()):
                self.dc_busy = self.x_busy = True
            else:
                self.finish_trial('send_failed', final=False)
        except (ValueError, OSError) as e:
            if self.trial and not self.trial.closed:
                self.send('STOP')
                self.finish_trial('start_failed', final=False)
            messagebox.showerror('Ensayo', str(e))


    # Solicita el paro del banco y actualiza la fase de la prueba.
    def stop_all(self):
        if getattr(self, 'dose', None):
            self.dose['stop_status'] = 'aborted'
        if self.phase in ('pending', 'running'):
            self.end_status = 'aborted'
        if self.phase == 'settling':
            self.finish_trial('aborted', final=False)
        self.send('STOP')


    # Finaliza el registro experimental y muestra el resultado de masa.
    def finish_trial(self, status, final=True):
        if not self.trial or self.trial.closed:
            self.phase = 'idle'
            return
        now = time.monotonic()
        samples = [mass for t, mass in getattr(self, 'final_samples', []) if t >= self.stop_time and now - t <= 1.1]
        final_mass = sum(samples) / len(samples) if final and len(samples) >= 8 and self.fresh() else None
        for key, value in {'step_pulses': self.step_pulses, 'step_turns': self.step_pulses / self.step_spr, 'pulses_per_rev': self.step_spr, 'count_source': 'STEP pulses, not encoder'}.items():
            self.trial.meta.setdefault(key, value)
        try:
            self.trial.finish(status, final_mass, len(samples) if final_mass is not None else 0)
        except OSError as exc:
            self.trial.file.close()
            self.trial.closed = True
            self.phase = 'idle'
            self.dose = None
            self.trial_text.set(f'Error al guardar el ensayo: {exc}. Revisa los archivos parciales.')
            return
        gain = self.trial.meta['dispensed_g']
        self.gain_text.set(f'{gain:.3f} g' if gain is not None else '— g')
        self.trial_text.set(f'{status} · Dispensado: {gain:.3f} g\n{self.trial.base.name}.csv' if gain is not None else f'{status} · Sin resultado de masa válido\n{self.trial.base.name}.csv')
        if getattr(self, 'dose', None):
            target = self.dose['target_g']
            delta = gain - target if gain is not None else None
            self.trial.meta.update(target_g=target, target_error_g=delta,
                within_configured_tolerance=abs(delta) <= self.dose['tolerance_g'] if delta is not None else None)
            if gain is not None and 'cut_request_mass_g' in self.trial.meta:
                self.trial.meta['tail_gain_observed_g'] = gain - self.trial.meta['cut_request_mass_g']
                self.trial.meta['tail_gain_is_complete'] = status == 'drain_turn_limit'
            try:
                self.trial.save_meta()
            except OSError as exc:
                self.status.set(f'No se pudo guardar el resumen: {exc}')
            if gain is not None:
                tolerance = 'Dentro de la tolerancia' if abs(delta) <= self.dose['tolerance_g'] else 'Fuera de la tolerancia'
                self.trial_text.set(f'{status} · Objetivo: {target:g} g · Entregado: {gain:.3f} g · Diferencia: {delta:+.3f} g\n{tolerance} · {self.trial.base.name}.csv')
                cut_time = self.trial.meta.get('agitator_off_time_s')
                if cut_time is not None:
                    self.trial_text.set(self.trial_text.get() +f'\nAgitador apagado a los {cut_time:.2f} s desde el arranque.')
        self.dose = None
        self.phase = 'idle'
        self.end_status = 'completed'
        self.draw_graph()


    # Interpreta los mensajes serie: señales, masa, contador y fases de prueba.
    def on_line(self, line):
        now = time.monotonic()
        # El reconocimiento no depende de que haya HX711 ni de sus valores de masa.
        line = line.strip()
        if line == 'CAP STATE':
            self.state_capable = True
            if self.ready:
                self.send('STATUS')
            return
        if line.startswith('STATE '):
            fields = line.split()
            if len(fields) == 5 and fields[1] == 'BANCO_V9_GIW' and self.ready:
                if any(value not in ('0', '1') for value in fields[2:]):
                    return
                self.dc_busy, self.x_busy, self.controller_pattern = [value == '1' for value in fields[2:]]
            return
        if line.startswith('READY '):
            version = ' '.join(line.split()[1:])
            self.firmware_version = version
            if version != 'BANCO_V9_GIW':
                self.ready = False
                self.status.set(f'Firmware incompatible: {version}')
                return
            line = 'READY BANCO_V9_GIW'
        if line.startswith('XCOUNT '):
            parts = line.split()
            if len(parts) != 5:
                return
            tick, count, spr, target = map(int, parts[1:])
            if count < 0 or spr <= 0 or target < 0:
                return
            self.step_pulses, self.step_spr, self.step_target = count, spr, target
            target_text = f' / {target / spr:g} previstas' if target else ''
            self.count_text.set(f'Tornillo: {count / spr:.3f} vueltas{target_text} · {count} pasos enviados')
            if self.trial and self.phase != 'idle':
                self.trial.row(arduino_ms=tick, event=line, quality='counter', step_pulses=count, step_turns=count / spr)
            return
        if line.startswith('TARE '):
            state = line.split()[1]
            self.invalidate_mass()
            if self.trial and self.phase != 'idle':
                self.send('STOP')
                self.finish_trial('tare_changed', final=False)
            self.tare_ready = state == 'DONE'
            self.tare_pending = state == 'START'
            self.tare_requested_at = now
            self.sensor = {'START': 'Tarando: plataforma vacía, no colocar el vaso',
                           'DONE': 'Tara confirmada; esperando lecturas nuevas',
                           'REQUIRED': 'Se requiere tara con plataforma vacía',
                           'FAILED': 'Falló la tara; revisa HX711 y vuelve a tarar',
                           'BUSY': 'Tara rechazada: detén los motores y vuelve a tarar',
                           'UNAVAILABLE': 'HX711 no disponible para tara'}.get(state, line)
            return
        if line.startswith('CAL '):
            parts = line.split()
            if len(parts) != 2:
                raise ValueError('Configuración HX711 incompatible.')
            factor = float(parts[1])
            if not math.isfinite(factor) or factor == 0:
                self.tare_ready = False
                self.invalidate_mass()
                return
            self.cal['factor_counts_per_g'] = factor
            return
        if line.startswith('MASS '):
            if not self.ready or not self.tare_ready or self.tare_pending:
                return
            parts = line.split()
            if len(parts) != 6:
                return
            try:
                tick = int(parts[1])
                instant, averaged = float(parts[2]), float(parts[3])
                dc_pwm, x_active = int(parts[4]), int(parts[5])
                if not math.isfinite(instant) or not math.isfinite(averaged):
                    return
            except ValueError:
                return
            self.last_sample = now
            self.mass_samples.append((now, instant))
            self.last_mass = averaged
            self.sensor = f'HX711 · Instantánea: {instant:.3f} g · Promedio móvil: {averaged:.3f} g'
            if self.trial and self.trial.baseline is not None and self.phase in ('pending', 'running', 'settling') and instant <= self.scale_settings.presence_threshold_g:
                self.send('STOP')
                self.finish_trial('vessel_removed', final=False)
                self.status.set('Ensayo detenido: masa por debajo del umbral de presencia')
                return
            if self.trial and self.phase in ('pending', 'running', 'settling'):
                self.trial.row(self.last_mass, tick, f'PWM={dc_pwm}', str(bool(x_active)), quality='valid', instant_mass=instant, step_pulses=self.step_pulses, step_turns=self.step_pulses / self.step_spr)
                if self.trial.baseline is not None:
                    self.gain_text.set(f'{self.last_mass-self.trial.baseline:.3f} g')
                if self.phase == 'settling':
                    self.final_samples.append((now, self.last_mass))
                dose = getattr(self, 'dose', None)
                if dose and self.phase == 'running' and not dose.get('stop_status'):
                    recent = [m for t, m in self.mass_samples if now - t <= 0.3]
                    control_net = sum(recent) / len(recent) - self.trial.baseline
                    if control_net >= dose['target_g']:
                        dose['stop_status'] = 'target_reached'
                        self.send('STOP')
                    elif dose['stage'] == 'feeding' and dose['cut_requested_at'] is None and control_net >= dose['cutoff_g']:
                        dose['cut_requested_at'] = now
                        self.trial.meta.update(cut_request_mass_g=control_net, cut_request_elapsed_s=now - self.trial.started)
                        self.trial.save_meta()
                        self.send(f"FEEDOFF {dose['tail_steps']}")

            return
        if line == 'PONG':
            return
        if line.startswith('SIM '):
            fields = line.split()
            if len(fields) == 3 and fields[1] == 'CUP':
                self.vaso_virtual.set(fields[2] == '1')
            elif len(fields) == 3 and fields[1] == 'HX':
                self.fallo_virtual.set({'NORMAL': 'Normal', 'TIMEOUT': 'Sin señal', 'SATURATED': 'Saturación'}.get(fields[2], 'Normal'))
            elif len(fields) == 3 and fields[1] == 'FLOW':
                self.flujo_virtual.set(fields[2] == '1')
            elif len(fields) == 3 and fields[1] == 'PLANT':
                self.planta_virtual.set('Ensayo posterior' if fields[2] == 'ENSAYO' else 'Calibración inicial')
            elif line == 'SIM BUSY':
                self.status.set('Cambio virtual rechazado: operación activa')
            return
        if line.startswith('HX '):
            self.sensor = {'HX DISABLED': 'Sensor no configurado · Activa HX_ENABLED en Arduino', 'HX TIMEOUT': 'HX711 sin respuesta', 'HX SATURATED': 'HX711 saturado · Revisa carga y cableado', 'HX BAD_CAL': 'Referencias HX711 inválidas en Arduino'}.get(line, line)
            if line in ('HX TIMEOUT', 'HX SATURATED', 'HX DISABLED', 'HX BAD_CAL'):
                self.invalidate_mass()
                if line == 'HX SATURATED':
                    self.tare_ready = False
                if self.trial and self.trial.baseline is not None and self.phase != 'idle':
                    self.send('STOP')
                    self.finish_trial('sensor_error', final=False)
            return
        if line.startswith('D_SCREW_START '):
            if getattr(self, 'dose', None) and self.phase == 'running' and self.dose['stage'] == 'priming':
                tick = int(line.split()[1])
                self.dose['stage'] = 'feeding'
                self.trial.meta.update(screw_start_ms=tick,
                    actual_pre_agitation_s=((tick - self.trial.meta['arduino_start_ms']) % (2**32)) / 1000)
                self.trial.row(event=line, quality='control')
                self.trial.save_meta()
                self.trial_text.set('Alimentando: agitador y tornillo activos · Agitación previa completada')
            return
        if line.startswith('D_FEED_OFF '):
            if getattr(self, 'dose', None) and self.phase == 'running' and self.dose['stage'] == 'feeding':
                fields = line.split()
                tick, count = int(fields[1]), int(fields[2])
                self.dose['stage'] = 'draining'
                self.dc_busy = False
                self.trial.meta.update(agitator_off_ms=tick, agitator_off_pulses=count,
                    agitator_off_time_s=((tick - self.trial.meta['arduino_start_ms']) % (2**32)) / 1000,
                    agitator_off_after_screw_s=((tick - self.trial.meta.get('screw_start_ms', tick)) % (2**32)) / 1000)
                self.trial.row(event=line, quality='control', step_pulses=count, step_turns=count / self.step_spr)
                self.trial.save_meta()
                self.trial_text.set('Agitador detenido · Tornillo descargando en el mismo sentido seleccionado')
            return
        if line == 'D_FEED_LIMIT':
            if getattr(self, 'dose', None):
                self.dose['stop_status'] = 'feed_limit_reached'
            return
        if line.startswith('D_START '):
            if getattr(self, 'dose', None) and self.phase == 'pending':
                self.phase = 'running'
                self.x_busy = self.dc_busy = True
                self.trial.meta.update(status='running', arduino_start_ms=int(line.split()[1]))
                self.trial.save_meta()
                self.trial_text.set('Agitación previa · Tornillo detenido hasta completar la configuración')
            return
        if getattr(self, 'dose', None) and line in ('X_DONE', 'X_STOPPED'):
            if self.phase in ('pending', 'running'):
                self.x_busy = self.dc_busy = False
                self.end_status = self.dose.get('stop_status') or ('drain_turn_limit' if line == 'X_DONE' else 'aborted')
                self.trial.meta.update(step_pulses=self.step_pulses, step_turns=self.step_pulses / self.step_spr)
                self.stop_time = now
                self.final_samples = []
                self.phase = 'settling'
                self.trial_text.set('Tornillo detenido · Midiendo la masa final tras el asentamiento…')
            return
        self.events.insert('end', f'{time.strftime("%H:%M:%S")}  {line}')
        if self.events.size() > 80:
            self.events.delete(0)
        self.events.see('end')
        if self.trial and self.phase != 'idle':
            self.trial.row(dc=str(self.dc_busy), x=str(self.x_busy), event=line, quality='event', step_pulses=self.step_pulses, step_turns=self.step_pulses / self.step_spr)
        if line == 'READY BANCO_V9_GIW':
            if self.phase != 'idle':
                self.finish_trial('controller_reset', final=False)
            self.tare_ready = self.tare_pending = False
            self.invalidate_mass()
            self.ready = True
            self.controller_pattern = False
            self.dc_busy = self.x_busy = False
            self.status.set('Arduino virtual · BANCO_V9_GIW')
        elif line.startswith('P_START '):
            if self.trial and self.phase == 'pending':
                self.phase = 'running'
                self.controller_pattern = True
                self.end_status = 'completed'
                self.trial.meta['status'] = 'running'
                self.trial.meta['arduino_start_ms'] = int(line.split()[1])
                self.trial.save_meta()
                self.dc_busy = False
                self.x_busy = True
                self.trial_text.set('Ensayo en marcha · Registros guardándose')
        elif line.startswith('P_DC_ON') or line == 'P_DC_OFF':
            self.dc_busy = line.startswith('P_DC_ON')
        elif line.startswith(('P_DONE ', 'P_ABORT ', 'P_TIMEOUT ')):
            self.controller_pattern = False
            self.dc_busy = self.x_busy = False
            if self.trial and self.phase != 'idle':
                self.end_status = 'completed' if line.startswith('P_DONE') else 'aborted' if line.startswith('P_ABORT') else 'timeout'
                self.trial.meta.update(step_pulses=self.step_pulses, step_turns=self.step_pulses / self.step_spr, pulses_per_rev=self.step_spr, count_source='STEP pulses, not encoder')
                self.trial.meta['arduino_stop_ms'] = int(line.split()[1])
                self.stop_time = now
                self.final_samples = []
                self.phase = 'settling'
                self.trial_text.set('Motores apagados · Esperando asentamiento de la masa…')
        elif line in ('DONE', 'STOPPED'):
            self.dc_busy = False
        elif line in ('WAIT_START', 'BUSY', 'RETURN'):
            self.dc_busy = True
        elif line == 'PAUSE':
            self.dc_busy = True  # ciclo DC todavía activo durante la pausa
        elif line == 'X_BUSY':
            self.x_busy = True
        elif line in ('X_DONE', 'X_STOPPED'):
            self.x_busy = False
        elif line.startswith(('ERR', 'X_ERR')):
            if self.phase != 'idle':
                self.send('STOP')
                self.finish_trial('error', final=False)
            if line.startswith('X_ERR'):
                self.x_busy = line == 'X_ERR BUSY'
            elif line != 'ERR BUSY':
                self.dc_busy = False
            self.status.set(line)


    def draw_graph(self):
        for c in (getattr(self, 'graph', None), getattr(self, 'dose_graph', None)):
            if c is not None:
                self.draw_on_canvas(c)


    # Dibuja las series de masa y eventos en el lienzo Tkinter.
    def draw_on_canvas(self, c):
        c.delete('all')
        w, h = c.winfo_width(), c.winfo_height()
        if not isinstance(h, (int, float)):  # dobles de prueba sin servidor gráfico
            h = 140
        if w < 100 or h < 70:
            return
        left, right, top, bottom = 36, w - 9, 10, h - 22
        points = self.trial.points if self.trial else []
        data = [(t, gain) for t, _, gain in points if gain is not None and math.isfinite(gain)]
        c.create_line(left, top, left, bottom, right, bottom, fill=BORDE)
        if not data:
            c.create_text(w / 2, h / 2, text='Sin datos de masa', fill=MUTED, font=('Arial', 10))
            return
        xmax = max(data[-1][0], 1)
        objetivo = self.trial.meta.get('target_g') if self.trial else None
        ymin = min(0, min(g for _, g in data))
        ymax = max(0, max(g for _, g in data), objetivo if objetivo is not None else 0)
        if ymax - ymin < 0.001:
            ymax = ymin + 1
        def xy(t, g):
            return left + t / xmax*(right - left), bottom - (g - ymin) / (ymax - ymin)*(bottom - top)
        for fraction in (0, 0.5, 1):
            g = ymin + (ymax - ymin)*fraction
            y = xy(0, g)[1]
            c.create_line(left, y, right, y, fill='#E5ECE6')
            c.create_text(left - 4, y, text=f'{g:.1f}', anchor='e', fill=MUTED, font=('Arial', 8))
        for fraction in (0, 0.5, 1):
            t = xmax*fraction
            x = xy(t, ymin)[0]
            c.create_text(x, bottom + 8, text=f'{t:.0f}', anchor='n', fill=MUTED, font=('Arial', 8))
        if objetivo is not None:
            y = xy(0, objetivo)[1]
            c.create_line(left, y, right, y, fill='#A05B11', dash=(4, 3), width=1)
            c.create_text(right - 3, max(top + 5, y - 7), text=f'Objetivo {objetivo:g} g',
                          anchor='e', fill=AMBAR, font=('Arial', 8))
        selected = data[::max(1, len(data) // 650)]
        if selected[-1] != data[-1]:
            selected.append(data[-1])
        coords = [v for t, gain in selected for v in xy(t, gain)]
        if len(coords) >= 4:
            c.create_line(*coords, fill=VERDE, width=2)
        x, y = xy(*data[-1])
        c.create_oval(x - 2, y - 2, x + 2, y + 2, fill=VERDE, outline='')

    # Permite exportar los datos experimentales registrados.
    def export_csv(self):
        if not self.trial:
            messagebox.showinfo('CSV', 'Todavía no hay ensayos.')
            return
        if not self.trial.closed:
            messagebox.showinfo('CSV', 'Espera a que termine el ensayo y su asentamiento.')
            return
        path = filedialog.asksaveasfilename(defaultextension='.csv', initialfile=self.trial.base.name + '.csv', filetypes=[('CSV', '*.csv')])
        if path:
            try:
                source = self.trial.base.with_suffix('.csv')
                if Path(path).resolve() != source.resolve():
                    shutil.copyfile(source, path)
            except OSError as e:
                messagebox.showerror('CSV', str(e))


