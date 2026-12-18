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


class PanelDosificacion:
    def __init__(self, notebook, enviar, puede_iniciar, *, virtual, datos=None):
        self.root = notebook.winfo_toplevel()
        self.enviar_serial = enviar
        self.puede_iniciar = puede_iniciar
        self.virtual = virtual
        self.conectado = False
        self.datos = Path(datos or os.environ.get('UKUMARI_DATOS_DOSIFICACION', Path.home()/'.ukumari'/'dosificacion'))
        self.registros = self.datos/'registros'/('virtual' if virtual else 'real')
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
        try:
            self.scale_settings = ScaleSettings(**json.loads((self.datos/'balanza.json').read_text(encoding='utf-8'))).validate()
        except (OSError, ValueError, TypeError):
            self.scale_settings = ScaleSettings()
        try:
            self.patterns = [Pattern.from_dict(p) for p in json.loads((self.datos/'patrones.json').read_text(encoding='utf-8'))]
        except (OSError, ValueError, TypeError, KeyError):
            self.patterns = [patron_experimental()]
        self.trial = None
        self.dose = None
        self.phase = 'idle'
        self.stop_time = 0
        self.end_status = 'completed'
        self.sensor = 'Sin conexión / sin lecturas HX711'
        estilo = ttk.Style(self.root)
        estilo.configure('Go.TButton', foreground='#174D0B', padding=(8, 5))
        estilo.configure('Stop.TButton', foreground='#B91C1C', padding=(8, 5))
        self.status = tk.StringVar(value='Sin conexión')
        self.link_reason = tk.StringVar()
        self.count_text = tk.StringVar(value='Tornillo: 0 vueltas · 0 pasos enviados')
        self.mass_text = tk.StringVar(value='— g')
        self.gain_text = tk.StringVar(value='— g')
        self.sensor_text = tk.StringVar(value=self.sensor)
        self.trial_text = tk.StringVar(value='Sin ensayo activo')
        self.vessel_text = tk.StringVar(value='Esperando tara inicial con plataforma vacía')
        self.scale_vars = {k: self.var(v) for k,v in asdict(self.scale_settings).items()}
        self.vaso_virtual = tk.BooleanVar(value=False)
        self.fallo_virtual = tk.StringVar(value='Normal')
        self.flujo_virtual = tk.BooleanVar(value=True)
        self.planta_virtual = tk.StringVar(value='Ensayo posterior')
        self.manual = self.scroll_tab(notebook, 'Control manual')
        self.mass_card(self.manual)
        if self.virtual:
            self.controles_virtuales()
        self.manual_controls()
        self.scale_controls()
        self.dose_tab = self.scroll_tab(notebook, 'Dosificación')
        self.mass_card(self.dose_tab, experiment=True)
        self.dose_controls()
        self.pattern_tab = self.scroll_tab(notebook, 'Experimentos')
        self.mass_card(self.pattern_tab, experiment=True)
        self.pattern_controls()
        self.fill_patterns()
        self.update_controls()

    @property
    def ocupado(self):
        return (self.dc_busy or self.x_busy or self.controller_pattern
                or self.phase != 'idle' or self.tare_pending)

    def guardar_json(self, nombre, data):
        self.datos.mkdir(parents=True, exist_ok=True)
        target = self.datos/nombre
        temp = target.with_suffix('.tmp')
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(target)

    def cargar_perfil(self, nombre):
        if self.ocupado:
            messagebox.showinfo('Perfil', 'Detén la operación antes de cambiar el perfil.', parent=self.root)
            return
        for key, v in asdict(perfil_dosificacion(nombre)).items():
            self.dose_vars[key].set(('Horario' if v==1 else 'Antihorario') if key=='screw_dir' else str(v))
        self.preview_dose()

    def guardar_perfil(self):
        if self.ocupado:
            return
        try:
            plan, _ = self.dose_plan()
            self.guardar_json('dosificacion.json',asdict(plan))
            self.status.set('Perfil de dosificación guardado')
        except (OSError,ValueError) as exc:
            messagebox.showerror('Perfil',str(exc),parent=self.root)

    def scroll_tab(self, notebook, title):
        outer = ttk.Frame(notebook)
        notebook.add(outer, text=title)
        canvas = tk.Canvas(outer, bg='#F3F6F4', highlightthickness=0)
        bar = ttk.Scrollbar(outer, orient='vertical', command=canvas.yview)
        bar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.configure(yscrollcommand=bar.set)
        body = ttk.Frame(canvas, padding=(8,4))
        win = canvas.create_window((0,0), window=body, anchor='nw')
        body.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(win, width=e.width))
        def wheel(event):
            # No capturar el ratón de otras pestañas ni de cuadros de diálogo.
            if notebook.select() != str(outer):
                return
            w = event.widget
            while w is not None and w is not outer:
                w = getattr(w, 'master', None)
            if w is outer:
                delta = -int(event.delta/120) if event.delta else (-1 if event.num==4 else 1)
                canvas.yview_scroll(delta, 'units')
        notebook.bind_all('<MouseWheel>', wheel, add='+')
        notebook.bind_all('<Button-4>', wheel, add='+')
        notebook.bind_all('<Button-5>', wheel, add='+')
        return body

    def mass_card(self, parent, experiment=False):
        box = ttk.LabelFrame(parent, text='HX711 · Ganancia de peso')
        box.pack(fill='x', pady=(0,4))
        for title, variable in [('Total vaso + contenido', self.mass_text),
                                ('Polvo desde tara', self.gain_text)]:
            f = ttk.Frame(box)
            f.pack(side='left', padx=10, pady=3)
            ttk.Label(f, text=title, font=('Arial',9)).pack(anchor='w')
            ttk.Label(f, textvariable=variable, font=('Arial',17,'bold'), foreground='#2E8B1A').pack(anchor='w')
        tare = ttk.Button(box,text='Tara (sin vaso)',command=self.tare_scale)
        tare.pack(side='right',padx=5)
        self.tare_buttons.append(tare)
        ttk.Label(parent,textvariable=self.vessel_text,wraplength=700).pack(anchor='w')
        ttk.Label(parent,textvariable=self.count_text,foreground='#174D0B').pack(anchor='w')
        ttk.Label(parent,textvariable=self.link_reason,wraplength=700,foreground='#4B5E54').pack(anchor='w',pady=(0,4))
        ttk.Label(parent,textvariable=self.status,wraplength=700).pack(anchor='w')
        ttk.Label(parent,textvariable=self.sensor_text,wraplength=700).pack(anchor='w')

    def controles_virtuales(self):
        box = ttk.LabelFrame(self.manual,text='Banco virtual · entradas de prueba (no accionan hardware)')
        box.pack(fill='x',pady=4)
        self.cup_button = ttk.Checkbutton(box,text='Vaso colocado (102,4 g)',variable=self.vaso_virtual,
                          command=lambda: self.simular('SIM_CUP '+str(int(self.vaso_virtual.get()))))
        self.cup_button.grid(row=0,column=0,sticky='w',padx=4)
        self.flow_button = ttk.Checkbutton(box,text='Flujo de polvo disponible',variable=self.flujo_virtual,
                          command=lambda: self.simular('SIM_FLOW '+str(int(self.flujo_virtual.get()))))
        self.flow_button.grid(row=0,column=1,sticky='w',padx=4)
        ttk.Label(box,text='Sensor').grid(row=1,column=0,sticky='w')
        self.hx_box = ttk.Combobox(box,textvariable=self.fallo_virtual,values=['Normal','Sin señal','Saturación'],state='readonly',width=15)
        self.hx_box.grid(row=1,column=1,sticky='ew')
        self.hx_box.bind('<<ComboboxSelected>>',lambda e:self.simular('SIM_HX '+{'Normal':'NORMAL','Sin señal':'TIMEOUT','Saturación':'SATURATED'}[self.fallo_virtual.get()]))
        ttk.Label(box,text='Planta simulada').grid(row=2,column=0,sticky='w')
        self.plant_box = ttk.Combobox(box,textvariable=self.planta_virtual,values=['Ensayo posterior','Calibración inicial'],state='readonly',width=20)
        self.plant_box.grid(row=2,column=1,sticky='ew')
        self.plant_box.bind('<<ComboboxSelected>>',lambda e:self.simular('SIM_PLANT '+('ENSAYO' if self.planta_virtual.get()=='Ensayo posterior' else 'INICIAL')))

    def simular(self, cmd):
        if self.virtual and self.ready:
            self.send(cmd)

    def send(self, command):
        if not self.virtual or not self.conectado or (not self.ready and command!='HELLO'):
            return False
        return self.enviar_serial('DOSIF '+command)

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
                self.finish_trial('connection_lost',final=False)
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

    def preparar_paro_global(self):
        if self.dose:
            self.dose['stop_status'] = 'aborted'
        if self.phase in ('pending','running'):
            self.end_status = 'aborted'
        elif self.phase == 'settling':
            self.finish_trial('aborted',final=False)

    def recibir(self, linea):
        if not self.virtual or not self.conectado:
            return
        self.last_rx = time.monotonic()
        try:
            self.on_line(linea)
        except (ValueError, OSError, IndexError, KeyError) as exc:
            self.send('STOP')
            if self.phase != 'idle':
                self.finish_trial('protocol_or_log_error',final=False)
            self.status.set(f'Error de dosificación: {exc}')

    def poll(self):
        now = time.monotonic()
        if self.conectado and self.virtual:
            if now-self.last_ping>=0.5:
                self.last_ping = now
                self.send('PING' if self.ready else 'HELLO')
            if self.ready and self.state_capable and now-self.last_state_query>=1:
                self.last_state_query=now
                self.send('STATUS')
            if now-self.last_rx>6:
                self.send('STOP')
                self.ready = self.dc_busy = self.x_busy = self.controller_pattern = False
                self.tare_ready = self.tare_pending = False
                self.invalidate_mass()
                if self.phase!='idle':
                    self.finish_trial('connection_lost',final=False)
                self.status.set('Dosificación sin respuesta; operación cancelada')
        if self.tare_pending and now-self.tare_requested_at > 7:
            self.tare_pending = self.tare_ready = False
            self.invalidate_mass()
            self.sensor = 'Tara sin confirmar; vuelve a tarar con plataforma vacía'
        if self.trial and self.trial.baseline is not None and self.phase!='idle' and not self.fresh():
            self.send('STOP')
            self.finish_trial('mass_stale',final=False)
        if self.dose and self.phase=='running':
            if self.dose['stage']=='priming' and now-self.trial.started>self.dose['pre_agitation_ms']/1000+3:
                self.send('STOP')
                self.finish_trial('screw_start_not_confirmed',final=False)
            elif self.dose['stage']=='feeding' and self.dose['cut_requested_at'] is not None and now-self.dose['cut_requested_at']>2:
                self.send('STOP')
                self.finish_trial('agitator_cut_not_confirmed',final=False)
        if self.phase=='pending' and self.trial and now-self.trial.started>5:
            self.send('STOP')
            self.finish_trial('start_not_confirmed',final=False)
        if self.phase=='settling' and now-self.stop_time>=self.trial.pattern.settle_ms/1000:
            self.finish_trial(self.end_status)
        if now-self.last_ui>=0.2:
            self.last_ui=now
            self.mass_text.set(f'{self.last_mass:.3f} g' if self.fresh() else '— g')
            self.sensor_text.set(self.sensor if self.fresh() or self.last_sample==0 else 'Lectura desactualizada')
            if self.tare_pending:
                vessel = 'Tarando: deja la plataforma vacía'
            elif not self.tare_ready or not self.fresh():
                vessel = 'Esperando tara y lecturas válidas'
            elif self.last_mass>self.scale_settings.presence_threshold_g:
                try:
                    stable_baseline(self.mass_samples,now,self.scale_settings)
                    vessel = 'Vaso detectado · lectura estable'
                except ValueError:
                    vessel = 'Vaso detectado · esperando estabilidad'
            else:
                vessel = 'Sin vaso detectado'
            self.vessel_text.set(f'{vessel} · Umbral > {self.scale_settings.presence_threshold_g:g} g')
            self.motor_text.set(f'DC: {"activo" if self.dc_busy else "detenido"} · Tornillo: {"activo" if self.x_busy else "detenido"}')
            self.update_controls()
            self.draw_graph()

    def update_controls(self):
        habilitado = self.virtual and self.ready and self.conectado
        idle = habilitado and self.puede_iniciar() and self.phase=='idle' and not self.controller_pattern and not self.tare_pending
        def estado(w, enabled):
            w.configure(state='normal' if enabled else 'disabled')
        for button in (self.dc_start,self.dc_cycle):
            estado(button,idle and not self.dc_busy)
        estado(self.x_start,idle and not self.x_busy)
        estado(self.zero_btn,idle and not self.x_busy)
        estado(self.dc_stop,habilitado and self.phase=='idle' and self.dc_busy)
        estado(self.x_stop,habilitado and self.phase=='idle' and self.x_busy)
        ambos = idle and not self.dc_busy and not self.x_busy
        estado(self.pattern_start,ambos)
        estado(self.dose_start,ambos and self.tare_ready and self.fresh())
        estado(self.dose_stop,habilitado and self.ocupado)
        estado(self.pattern_stop,habilitado and self.ocupado)
        for button in self.tare_buttons:
            estado(button,ambos)
        if self.virtual:
            estado(self.cup_button, habilitado and not self.tare_pending and self.puede_iniciar())
            estado(self.flow_button, habilitado)
            self.hx_box.configure(state='readonly' if habilitado else 'disabled')
            self.plant_box.configure(state='readonly' if ambos else 'disabled')
        if not self.virtual:
            reason='Dosificación física pendiente de firmware unificado. Usa --arduino-virtual para ensayar.'
        elif not habilitado:
            reason='Conecta Arduino virtual desde la barra de conexión.'
        elif not self.puede_iniciar():
            reason='Banda, bomba o pago activos: espera que termine el ciclo.'
        elif self.tare_pending:
            reason='Tara en curso: plataforma vacía.'
        elif self.phase!='idle':
            reason=f'Ensayo activo: {self.phase}.'
        elif self.dc_busy or self.x_busy:
            reason='Control manual activo.'
        else:
            reason='Listo para pruebas de mantenimiento. No inicia pedidos de clientes.'
        self.link_reason.set(reason)

    def var(self, value):
        return tk.StringVar(value=str(value))


    def field(self, parent, row, title, var, options=None):
        ttk.Label(parent, text=title, wraplength=235, justify='left').grid(row=row, column=0, sticky='w', pady=3, padx=(0, 5))
        w = ttk.Combobox(parent, textvariable=var, values=options, state='readonly', width=15) if options else ttk.Entry(parent, textvariable=var, width=14)
        w.grid(row=row, column=1, sticky='ew', pady=3)
        parent.columnconfigure(1, weight=1)
        return w


    def manual_controls(self):
        row = ttk.Frame(self.manual)
        row.pack(fill='x')
        row.columnconfigure(0, weight=1, uniform='motor')
        row.columnconfigure(1, weight=1, uniform='motor')
        dc = ttk.LabelFrame(row, text='Agitador · Motor DC')
        dc.grid(row=0, column=0, sticky='nsew', padx=(0, 8))
        step = ttk.LabelFrame(row, text='Tornillo · Motor a pasos X')
        step.grid(row=0, column=1, sticky='nsew', padx=(8, 0))
        self.d_pwm, self.d_time, self.d_pause, self.d_dir = [self.var(x) for x in (150, 5, 1, 'Horario')]
        for i, (title, v) in enumerate([('PWM (0–255)', self.d_pwm), ('Encendido por sentido (s)', self.d_time), ('Pausa de inversión (s)', self.d_pause)]):
            self.field(dc, i, title, v)
        slider = ttk.Scale(dc, from_=0, to=255, command=lambda n: self.d_pwm.set(str(round(float(n)))))
        slider.set(150)
        slider.grid(row=3, columnspan=2, sticky='ew')
        self.field(dc, 4, 'Dirección', self.d_dir, ['Horario', 'Antihorario'])
        self.dc_start = ttk.Button(dc, text='Girar DC por tiempo', style='Go.TButton', command=lambda: self.manual_dc(False))
        self.dc_start.grid(row=5, columnspan=2, sticky='ew', pady=6)
        self.dc_cycle = ttk.Button(dc, text='Horario + antihorario', command=lambda: self.manual_dc(True))
        self.dc_cycle.grid(row=6, columnspan=2, sticky='ew', pady=6)
        self.dc_stop = ttk.Button(dc, text='Detener DC', style='Stop.TButton', command=lambda: self.send('DCSTOP'))
        self.dc_stop.grid(row=7, columnspan=2, sticky='ew')
        self.x_steps, self.x_speed, self.x_qty, self.x_mode, self.x_dir = [self.var(x) for x in (200, 100, 1, 'Vueltas', 'Horario')]
        for i, (title, v) in enumerate([('Pasos por vuelta', self.x_steps), ('Velocidad (pasos/s)', self.x_speed), ('Cantidad (pasos o vueltas)', self.x_qty)]):
            self.field(step, i, title, v)
        self.field(step, 3, 'Modo', self.x_mode, ['Vueltas', 'Pasos', 'Continuo'])
        self.field(step, 4, 'Dirección', self.x_dir, ['Horario', 'Antihorario'])
        self.x_start = ttk.Button(step, text='Iniciar tornillo', style='Go.TButton', command=self.manual_step)
        self.x_start.grid(row=5, columnspan=2, sticky='ew', pady=6)
        self.x_stop = ttk.Button(step, text='Detener tornillo', style='Stop.TButton', command=lambda: self.send('XSTOP'))
        self.x_stop.grid(row=6, columnspan=2, sticky='ew', pady=6)
        self.zero_btn = ttk.Button(step, text='Poner contador a cero', command=self.reset_counter)
        self.zero_btn.grid(row=7, columnspan=2, sticky='ew')
        self.motor_text = tk.StringVar(value='DC detenido · Tornillo detenido')
        ttk.Label(self.manual, textvariable=self.motor_text).pack(anchor='w', pady=16)
        ttk.Label(self.manual, text='La tara manual requiere retirar el vaso y detener los motores. El registro de ensayos está en Experimentos.', wraplength=650).pack(anchor='w')


    def pattern_controls(self):
        layout = ttk.Frame(self.pattern_tab)
        layout.pack(fill='x')
        layout.columnconfigure(0, weight=1)
        layout.columnconfigure(1, weight=1)
        editor = ttk.LabelFrame(layout, text='Patrón · Tareas simultáneas')
        editor.grid(row=0, column=0, sticky='nsew', padx=(0, 10))
        self.pattern_select = ttk.Combobox(editor, state='readonly')
        self.pattern_select.grid(row=0, columnspan=2, sticky='ew')
        self.pattern_select.bind('<<ComboboxSelected>>', self.load_pattern)
        self.p = {k: self.var(v) for k, v in [('name', 'Nuevo patrón'), ('steps', 200), ('turns', 5), ('speed', 100),
            ('x_dir', 'Horario'), ('pwm', 150), ('dc_dir', 'Horario'), ('on', 1), ('interval', 3), ('delay', 0), ('settle', 2), ('dc_mode', 'Sentido fijo'), ('reverse_pause', 0.5)]}
        fields = [('Nombre', 'name'), ('Pasos por vuelta', 'steps'), ('Vueltas del tornillo', 'turns'), ('Velocidad tornillo (pasos/s)', 'speed'),
                  ('Sentido tornillo', 'x_dir'), ('PWM agitador (0–255)', 'pwm'), ('Primer sentido agitador', 'dc_dir'), ('Modo agitador', 'dc_mode'), ('Pausa de inversión (s)', 'reverse_pause'),
                  ('Duración POR SENTIDO (s)', 'on'), ('Intervalo ENTRE INICIOS (s)', 'interval'), ('Primera activación tras (s)', 'delay'), ('Asentamiento final (s)', 'settle')]
        for i, (title, key) in enumerate(fields, 1):
            self.field(editor, i, title, self.p[key], ['Horario', 'Antihorario'] if key.endswith('dir') else ['Sentido fijo', 'Alternar activaciones', 'Ambos sentidos por ciclo'] if key == 'dc_mode' else None)
        self.agitate = tk.BooleanVar(value=True)
        ttk.Checkbutton(editor, text='Agitador activo junto al tornillo', variable=self.agitate, state='disabled').grid(row=14, columnspan=2, sticky='w')
        ttk.Button(editor, text='Guardar / actualizar por nombre', command=self.save_pattern).grid(row=15, columnspan=2, sticky='ew', pady=6)
        ttk.Button(editor, text='Eliminar patrón seleccionado', command=self.delete_pattern).grid(row=16, columnspan=2, sticky='ew')
        results = ttk.LabelFrame(layout, text='Ensayo · Registro automático')
        results.grid(row=0, column=1, sticky='nsew')
        self.without_mass = tk.BooleanVar(value=False)
        ttk.Checkbutton(results, text='Permitir prueba sin masa (datos vacíos)', variable=self.without_mass).pack(anchor='w')
        ttk.Label(results, text='Finaliza al completar las vueltas del tornillo; se apagan ambos motores.', wraplength=260, justify='left').pack(anchor='w', pady=4)
        self.pattern_start = ttk.Button(results, text='▶  Tarar vaso e iniciar experimento', style='Go.TButton', command=self.start_pattern)
        self.pattern_start.pack(fill='x', pady=8)
        self.pattern_stop = ttk.Button(results, text='Detener ensayo', style='Stop.TButton', command=self.stop_all)
        self.pattern_stop.pack(fill='x')
        ttk.Label(results, textvariable=self.trial_text, wraplength=285, justify='left').pack(anchor='w', pady=10)
        self.graph = tk.Canvas(results, bg='white', height=210, highlightthickness=0)
        self.graph.pack(fill='x', pady=8)
        self.graph.bind('<Configure>', lambda e: self.draw_graph())
        ttk.Button(results, text='Exportar CSV del último ensayo…', command=self.export_csv).pack(fill='x')
        ttk.Label(results, text='CSV y JSON: lecturas, eventos y estados de motores. La masa final se promedia tras el asentamiento.', wraplength=260, justify='left').pack(anchor='w', pady=12)
        self.events = tk.Listbox(self.pattern_tab, height=5, bg='white', fg='#29465c', relief='flat', font=('Consolas', 9))
        self.events.pack(fill='x', pady=12)


    def dose_controls(self):
        acciones = ttk.Frame(self.dose_tab)
        acciones.pack(fill='x', pady=(0, 6))
        perfiles = ttk.Frame(self.dose_tab)
        perfiles.pack(fill='x', pady=(0, 6))
        ttk.Label(perfiles, text='Cargar perfil de control:').pack(side='left')
        ttk.Button(perfiles, text='Último ensayo', command=lambda: self.cargar_perfil('ultimo')).pack(side='left', padx=5)
        ttk.Button(perfiles, text='Inicial', command=lambda: self.cargar_perfil('inicial')).pack(side='left')
        ttk.Button(perfiles, text='Guardar ajustes', command=self.guardar_perfil).pack(side='left', padx=4)
        self.dose_preview = tk.StringVar(value='Calcula la previsión o ajusta los parámetros.')
        ttk.Label(self.dose_tab, textvariable=self.dose_preview, wraplength=670).pack(anchor='w')
        ttk.Label(self.dose_tab, textvariable=self.trial_text, wraplength=670).pack(anchor='w', pady=4)
        box = ttk.LabelFrame(self.dose_tab, text='Parámetros · Alimentación y descarga residual')
        box.pack(fill='x', pady=(0, 8))
        defaults = asdict(perfil_dosificacion())
        try:
            saved = json.loads((self.datos/'dosificacion.json').read_text(encoding='utf-8'))
            saved.pop('pause_ms', None)  # Migración: el tornillo ya no tiene pausas de inversión.
            plan = FeedTailPlan(**saved)
            plan.command()
            defaults = asdict(plan)
        except (OSError, ValueError, TypeError):
            pass
        self.dose_vars = {k: self.var(('Horario' if int(v)==1 else 'Antihorario') if k=='screw_dir' else v) for k, v in defaults.items()}
        fields = [
            ('Objetivo de polvo (g del sensor)', 'target_g'),
            ('Caudal con agitación (g/vuelta, sensor)', 'feed_g_per_turn'),
            ('Residual después de cortar agitador (g, sensor)', 'residual_g'),
            ('Vueltas máximas de descarga sin agitación', 'drain_turns'),
            ('Margen adicional de corte anticipado (g)', 'cut_margin_g'),
            ('Tolerancia para evaluar el resultado (g)', 'tolerance_g'),
            ('Pasos por vuelta reales (microstepping incluido)', 'steps'),
            ('Velocidad tornillo (pasos/s)', 'speed'),
            ('Sentido fijo del tornillo', 'screw_dir'),
            ('Ciclos de agitación antes del tornillo (0–10)', 'pre_agitation_cycles'),
            ('PWM agitador (debe coincidir con los ensayos)', 'agitator_pwm'),
            ('Tiempo del agitador por sentido (ms)', 'agitator_on_ms'),
            ('Pausa de inversión del agitador (ms)', 'agitator_pause_ms'),
            ('Asentamiento final (ms)', 'settle_ms'),
            ('Multiplicador límite de vueltas de alimentación', 'feed_limit_multiplier')]
        for i, (title, key) in enumerate(fields):
            self.field(box, i, title, self.dose_vars[key], ['Horario', 'Antihorario'] if key=='screw_dir' else None)
        ttk.Button(acciones, text='Calcular previsión', command=self.preview_dose).pack(side='left', padx=3)
        self.dose_start = ttk.Button(acciones, text='Tarar vaso e iniciar dosis', style='Go.TButton', command=self.start_dose)
        self.dose_start.pack(side='left', padx=3)
        self.dose_stop = ttk.Button(acciones, text='Detener', style='Stop.TButton', command=self.stop_all)
        self.dose_stop.pack(side='left', padx=3)
        self.dose_graph = tk.Canvas(self.dose_tab, bg='white', height=210, highlightthickness=0)
        self.dose_graph.pack(fill='x', pady=8)
        self.dose_graph.bind('<Configure>', lambda e: self.draw_graph())
        ttk.Button(self.dose_tab, text='Exportar CSV del último ensayo…', command=self.export_csv).pack(anchor='w')


    def dose_plan(self):
        data = {k: v.get() for k, v in self.dose_vars.items()}
        data['screw_dir'] = self.direction(self.dose_vars['screw_dir'])
        plan = FeedTailPlan(**data)
        return plan, plan.values()


    def preview_dose(self):
        try:
            _, v = self.dose_plan()
            self.dose_preview.set(f"Apagar agitador a {v['cutoff_g']:.3f} g de polvo. "
                f"Preagitación: {v['pre_agitation_ms']/1000:g} s. Previsión de alimentación: {v['feed_time_s_estimate']:.1f} s; corte total ≈ {v['total_cutoff_time_s_estimate']:.1f} s. "
                f"después, hasta {v['drain_turns']:g} vueltas sin agitación. El corte real usa la balanza.")
        except ValueError as exc:
            messagebox.showerror('Previsión', str(exc))


    def start_dose(self):
        if not self.puede_iniciar() or not self.ready or self.phase != 'idle' or self.dc_busy or self.x_busy or self.controller_pattern:
            return
        try:
            plan, v = self.dose_plan()
            command = plan.command()
            if self.tare_pending or not self.tare_ready or not self.fresh():
                raise ValueError('Espera la tara inicial y coloca el vaso en la plataforma.')
            baseline = stable_baseline(self.mass_samples, time.monotonic(), self.scale_settings)
            total = v['feed_limit_steps']+v['tail_steps']
            p = Pattern(name=f"Dosificación {v['target_g']:g} g · Corte de agitación", steps=v['steps'],
                        turns=str(total/v['steps']), speed=v['speed'], x_dir=v['screw_dir'], agitator=True,
                        pwm=v['agitator_pwm'], on_ms=v['agitator_on_ms'], dc_mode=2,
                        interval_ms=2*(v['agitator_on_ms']+v['agitator_pause_ms']),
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
                self.finish_trial('start_failed',final=False)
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
            self.p[k].set(p[k+'_ms']/1000)
        self.p['dc_mode'].set(['Sentido fijo', 'Alternar activaciones', 'Ambos sentidos por ciclo'][p['dc_mode']])
        self.p['reverse_pause'].set(p['reverse_pause_ms']/1000)
        self.agitate.set(p['agitator'])


    def save_pattern(self):
        try:
            p = self.current_pattern()
            patterns = [v for v in self.patterns if v.name != p.name] + [p]
            self.guardar_json('patrones.json', [asdict(v) for v in patterns])
            self.patterns = patterns
            self.fill_patterns()
            self.pattern_select.current(len(patterns)-1)
            self.load_pattern()
        except (ValueError, OSError) as e:
            messagebox.showerror('Patrón', str(e))


    def delete_pattern(self):
        i = self.pattern_select.current()
        if i < 0:
            return
        try:
            patterns = self.patterns[:i]+self.patterns[i+1:]
            self.guardar_json('patrones.json', [asdict(v) for v in patterns])
            self.patterns = patterns
            self.pattern_select.set('')
            self.fill_patterns()
        except OSError as e:
            messagebox.showerror('Patrones', str(e))


    def fresh(self):
        return self.last_mass is not None and time.monotonic()-self.last_sample < 2


    def mean_mass(self):
        now = time.monotonic()
        data = [mass for t, mass in self.mass_samples if now-t <= 1]
        if not data:
            raise ValueError('No hay lecturas de masa recientes del HX711.')
        return sum(data)/len(data)


    def scale_controls(self):
        box = ttk.LabelFrame(self.manual, text='Balanza · Parámetros configurables')
        box.pack(fill='x', pady=(0, 12))
        for i, (title, key) in enumerate([
            ('Masa nominal del vaso (g)', 'vessel_mass_g'),
            ('Umbral de presencia: masa > (g)', 'presence_threshold_g'),
            ('Variación máxima para iniciar (g)', 'stability_range_g')]):
            self.field(box, i, title, self.scale_vars[key])
        ttk.Button(box, text='Aplicar y guardar parámetros', command=self.save_scale_settings).grid(row=3, columnspan=2, sticky='ew')
        ttk.Label(box, text='Factor calibrado: 224 cuentas/g. La masa inicial se mide con el vaso colocado.').grid(row=4, columnspan=2, sticky='w', pady=6)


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
                baseline_mass_samples=sum(time.monotonic()-t <= 1.1 for t, _ in self.mass_samples) if baseline is not None else 0,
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
                self.finish_trial('start_failed',final=False)
            messagebox.showerror('Ensayo', str(e))


    def stop_all(self):
        if getattr(self, 'dose', None):
            self.dose['stop_status'] = 'aborted'
        if self.phase in ('pending', 'running'):
            self.end_status = 'aborted'
        if self.phase == 'settling':
            self.finish_trial('aborted', final=False)
        self.send('STOP')


    def finish_trial(self, status, final=True):
        if not self.trial or self.trial.closed:
            self.phase = 'idle'
            return
        now = time.monotonic()
        samples = [mass for t, mass in getattr(self, 'final_samples', []) if t >= self.stop_time and now-t <= 1.1]
        final_mass = sum(samples)/len(samples) if final and len(samples)>=8 and self.fresh() else None
        for key, value in {'step_pulses': self.step_pulses, 'step_turns': self.step_pulses/self.step_spr, 'pulses_per_rev': self.step_spr, 'count_source': 'STEP pulses, not encoder'}.items():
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
            delta = gain-target if gain is not None else None
            self.trial.meta.update(target_g=target, target_error_g=delta,
                within_configured_tolerance=abs(delta)<=self.dose['tolerance_g'] if delta is not None else None)
            if gain is not None and 'cut_request_mass_g' in self.trial.meta:
                self.trial.meta['tail_gain_observed_g'] = gain-self.trial.meta['cut_request_mass_g']
                self.trial.meta['tail_gain_is_complete'] = status == 'drain_turn_limit'
            try:
                self.trial.save_meta()
            except OSError as exc:
                self.status.set(f'No se pudo guardar el resumen: {exc}')
            if gain is not None:
                tolerance = 'Dentro de la tolerancia' if abs(delta)<=self.dose['tolerance_g'] else 'Fuera de la tolerancia'
                self.trial_text.set(f'{status} · Objetivo: {target:g} g · Entregado: {gain:.3f} g · Diferencia: {delta:+.3f} g\n{tolerance} · {self.trial.base.name}.csv')
                cut_time = self.trial.meta.get('agitator_off_time_s')
                if cut_time is not None:
                    self.trial_text.set(self.trial_text.get()+f'\nAgitador apagado a los {cut_time:.2f} s desde el arranque.')
        self.dose = None
        self.phase = 'idle'
        self.end_status = 'completed'
        self.draw_graph()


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
                self.trial.row(arduino_ms=tick, event=line, quality='counter', step_pulses=count, step_turns=count/spr)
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
                self.trial.row(self.last_mass, tick, f'PWM={dc_pwm}', str(bool(x_active)), quality='valid', instant_mass=instant, step_pulses=self.step_pulses, step_turns=self.step_pulses/self.step_spr)
                if self.trial.baseline is not None:
                    self.gain_text.set(f'{self.last_mass-self.trial.baseline:.3f} g')
                if self.phase == 'settling':
                    self.final_samples.append((now, self.last_mass))
                dose = getattr(self, 'dose', None)
                if dose and self.phase == 'running' and not dose.get('stop_status'):
                    recent = [m for t, m in self.mass_samples if now-t <= 0.3]
                    control_net = sum(recent)/len(recent)-self.trial.baseline
                    if control_net >= dose['target_g']:
                        dose['stop_status'] = 'target_reached'
                        self.send('STOP')
                    elif dose['stage'] == 'feeding' and dose['cut_requested_at'] is None and control_net >= dose['cutoff_g']:
                        dose['cut_requested_at'] = now
                        self.trial.meta.update(cut_request_mass_g=control_net, cut_request_elapsed_s=now-self.trial.started)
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
                self.fallo_virtual.set({'NORMAL':'Normal','TIMEOUT':'Sin señal','SATURATED':'Saturación'}.get(fields[2], 'Normal'))
            elif len(fields) == 3 and fields[1] == 'FLOW':
                self.flujo_virtual.set(fields[2] == '1')
            elif len(fields) == 3 and fields[1] == 'PLANT':
                self.planta_virtual.set('Ensayo posterior' if fields[2]=='ENSAYO' else 'Calibración inicial')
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
                    actual_pre_agitation_s=((tick-self.trial.meta['arduino_start_ms'])%(2**32))/1000)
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
                    agitator_off_time_s=((tick-self.trial.meta['arduino_start_ms']) % (2**32))/1000,
                    agitator_off_after_screw_s=((tick-self.trial.meta.get('screw_start_ms',tick))%(2**32))/1000)
                self.trial.row(event=line, quality='control', step_pulses=count, step_turns=count/self.step_spr)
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
                self.trial.meta.update(step_pulses=self.step_pulses, step_turns=self.step_pulses/self.step_spr)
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
            self.trial.row(dc=str(self.dc_busy), x=str(self.x_busy), event=line, quality='event', step_pulses=self.step_pulses, step_turns=self.step_pulses/self.step_spr)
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
                self.trial.meta.update(step_pulses=self.step_pulses, step_turns=self.step_pulses/self.step_spr, pulses_per_rev=self.step_spr, count_source='STEP pulses, not encoder')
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
        for c in (self.graph, getattr(self, 'dose_graph', None)):
            if c is not None:
                self.draw_on_canvas(c)


    def draw_on_canvas(self, c):
        c.delete('all')
        w = max(c.winfo_width(), 250)
        h = 210
        c.create_text(14, 14, text='Ganancia acumulada (g)', anchor='nw', fill='#17334b')
        points = self.trial.points if self.trial else []
        data = [(t, gain) for t, _, gain in points if gain is not None]
        c.create_line(48, 35, 48, h-30, w-15, h-30, fill='#b8c7d0')
        if not data:
            c.create_text(w/2, h/2, text='Sin datos de masa', fill='#728895')
            return
        xmin, xmax = 0, max(data[-1][0], 1)
        ymin, ymax = min(0, min(v for _, v in data)), max(0, max(v for _, v in data))
        if ymax-ymin < 0.001:
            ymax = ymin+1
        c.create_text(44, 38, text=f'{ymax:.2f}', anchor='e', fill='#728895')
        c.create_text(44, h-30, text=f'{ymin:.2f}', anchor='e', fill='#728895')
        c.create_text(w-15, h-12, text=f'{xmax:.1f} s', anchor='e', fill='#728895')
        stride = max(1, len(data)//800)
        selected = data[::stride]
        if selected[-1] != data[-1]:
            selected.append(data[-1])
        coords = []
        for t, gain in selected:
            coords.extend((48+t/xmax*(w-63), h-30-(gain-ymin)/(ymax-ymin)*(h-70)))
        if len(coords) >= 4:
            c.create_line(*coords, fill='#087f8c', width=2)


    def export_csv(self):
        if not self.trial:
            messagebox.showinfo('CSV', 'Todavía no hay ensayos.')
            return
        if not self.trial.closed:
            messagebox.showinfo('CSV', 'Espera a que termine el ensayo y su asentamiento.')
            return
        path = filedialog.asksaveasfilename(defaultextension='.csv', initialfile=self.trial.base.name+'.csv', filetypes=[('CSV', '*.csv')])
        if path:
            try:
                source = self.trial.base.with_suffix('.csv')
                if Path(path).resolve() != source.resolve():
                    shutil.copyfile(source, path)
            except OSError as e:
                messagebox.showerror('CSV', str(e))


