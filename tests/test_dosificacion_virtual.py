import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dosificadora.arduino_virtual import PuertoArduinoVirtual, ConexionArduinoVirtual, PUERTO_VIRTUAL
from dosificadora.conexion_serial import EstadoConexion
from dosificadora.experimentos import perfil_dosificacion, patron_experimental
from dosificadora.interfaz_dosificacion import PanelDosificacion
from dosificadora.interfaz_tk import BandaDualApp


class Var:
    def __init__(self, value=None, **kw):
        self.value = value
    def get(self):
        return self.value
    def set(self, value):
        self.value = value


class StringVar(Var):
    def set(self, value):
        self.value = str(value)


class Widget:
    """Sustituto mínimo de Tk para probar callbacks sin un servidor gráfico."""
    def __init__(self, master=None, **kw):
        self.master = master
        self.props = dict(kw)
        self.selected = -1
        self.tabs = []
        self.items = []
        self.value = ""
    def __setitem__(self, key, value):
        self.props[key] = value
    def __getitem__(self, key):
        return self.props[key]
    def configure(self, *args, **kw):
        self.props.update(kw)
    config = configure
    def current(self, i=None):
        if i is not None:
            self.selected = i
            self.value = self.props.get("values", [])[i]
        return self.selected
    def set(self, value):
        self.selected = -1
        self.value = value
    def get(self):
        return self.value
    def winfo_width(self):
        return 420
    def winfo_toplevel(self):
        return self
    def add(self, widget, text):
        self.tabs.append(text)
    def size(self):
        return 0
    def index(self, value):
        return '1.0'
    def __getattr__(self, name):
        return lambda *a, **kw: None


def fake_tk():
    return SimpleNamespace(StringVar=StringVar, BooleanVar=Var, IntVar=Var,
                           Frame=Widget, Label=Widget, LabelFrame=Widget,
                           Canvas=Widget, Listbox=Widget, Text=Widget,
                           Button=Widget, Scale=Widget)


def fake_ttk():
    return SimpleNamespace(**{name: Widget for name in (
        'Style', 'Frame', 'Label', 'LabelFrame', 'Combobox', 'Entry', 'Button',
        'Scrollbar', 'Checkbutton', 'Scale', 'Notebook')})


class PuertoDosificacionTest(unittest.TestCase):
    def setUp(self):
        self.t = 0.0
        reloj = patch('dosificadora.arduino_virtual.monotonic', side_effect=lambda:self.t)
        reloj.start()
        self.addCleanup(reloj.stop)
        self.p = PuertoArduinoVirtual()
        self.cmd('INVERT')
        self.cmd('DOSIF HELLO')
        self.advance(2.1)
        self.cmd('DOSIF SIM_CUP 1')
        self.advance(1.2)

    @property
    def d(self):
        return self.p.dosificacion

    def read(self):
        return self.p.read(self.p.in_waiting).decode()

    def cmd(self, s):
        self.p.write((s + '\n').encode())
        return self.read()

    def advance(self, seconds, ping=True):
        out = []
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t = min(self.t + 0.1, end)
            if ping:
                out.append(self.cmd('DOSIF PING'))
            else:
                out.append(self.read())
        return ''.join(out)

    def test_perfiles(self):
        inicial = perfil_dosificacion('inicial').values()
        ultimo = perfil_dosificacion().values()
        self.assertAlmostEqual(inicial['cutoff_g'], 20.5854)
        self.assertEqual(ultimo['cutoff_g'], 14)
        self.assertEqual(ultimo['tail_steps'], 1800)
        self.assertEqual(ultimo['pre_agitation_ms'], 11000)
        self.assertEqual(ultimo['screw_dir'], -1)
        self.assertEqual(ultimo['speed'], 200)

    def test_manual_dos_motores_y_contador(self):
        self.cmd('DOSIF CYCLE 255 1 5000 500')
        self.cmd('DOSIF XRUN 0 -1 400 200 200')
        self.advance(1)
        self.assertEqual(self.d.x_dir, -1)
        self.assertEqual(self.d.dc_dir, 1)
        self.assertGreaterEqual(self.d.contador, 199)
        self.assertIn('X_DONE', self.advance(1.1))
        self.assertEqual(self.d.contador, 400)
        self.assertTrue(self.d.ocupado)
        self.advance(4)
        self.assertEqual(self.d.dc_dir, -1)
        self.assertIn('DONE', self.advance(5.5))
        self.assertFalse(self.d.ocupado)
        self.assertIn('XCOUNT', self.cmd('DOSIF XZERO'))
        self.assertEqual(self.d.contador, 0)

    def test_dosis_preagitacion_corte_idempotente_y_limite(self):
        plan = perfil_dosificacion()
        self.assertIn('D_START', self.cmd('DOSIF ' + plan.command()))
        self.advance(10.9)
        self.assertEqual(self.d.contador, 0)
        self.assertIn('D_SCREW_START', self.advance(0.2))
        self.advance(3)
        self.assertEqual(self.d.x_dir, -1)
        first = self.cmd('DOSIF FEEDOFF 1800')
        objetivo = self.d.objetivo
        self.assertIn('D_FEED_OFF', first)
        self.assertEqual(self.d.dc_pwm, 0)
        self.advance(1)
        second = self.cmd('DOSIF FEEDOFF 1800')
        self.assertEqual(first.split('D_FEED_OFF ')[1].splitlines()[0], second.split('D_FEED_OFF ')[1].splitlines()[0])
        self.assertEqual(self.d.objetivo, objetivo)
        self.assertIn('X_DONE', self.advance(9))
        self.assertFalse(self.d.ocupado)
        self.assertEqual(self.d.contador, objetivo)

    def test_bloqueo_banda_y_paro_global(self):
        self.cmd('DOSIF XRUN 1 1 1 200 200')
        self.assertIn('OCUPADO: Dosificacion activa', self.cmd('RUN 4'))
        self.assertIn('OCUPADO: Dosificacion activa', self.cmd('HOME'))
        stop = self.cmd('STOP')
        self.assertIn('X_STOPPED', stop)
        self.assertIn('Sistema detenido', stop)
        self.assertFalse(self.d.ocupado)
        self.assertIn('Bomba de agua encendida', self.cmd('RUN 4'))
        self.assertIn('ERR BAND_ACTIVE', self.cmd('DOSIF XRUN 1 1 1 200 200'))
        self.advance(22)
        self.assertFalse(self.d.ocupado)

    def test_watchdog(self):
        self.cmd('DOSIF XRUN 1 1 1 100 200')
        self.assertIn('TIMEOUT_STOPPED', self.advance(3.2, ping=False))
        self.assertFalse(self.d.ocupado)

    def test_hx_averaging_tare_y_fallos(self):
        self.assertIn('MASS ', self.advance(0.2))
        self.assertIn('TARE FAILED', self.cmd('DOSIF TARE'))
        self.assertFalse(self.d.tarado)
        self.cmd('DOSIF SIM_CUP 0')
        self.assertIn('TARE START', self.cmd('DOSIF TARE'))
        self.assertIn('TARE DONE', self.advance(1.1))
        self.assertIn('MASS ', self.advance(1.2))
        self.assertIn('HX SATURATED', self.cmd('DOSIF SIM_HX SATURATED'))
        self.assertFalse(self.d.tarado)
        self.assertIn('X_ERR TARE_REQUIRED', self.cmd('DOSIF ' + perfil_dosificacion().command()))

    def test_patron_20_vueltas(self):
        self.assertIn('P_START', self.cmd('DOSIF ' + patron_experimental().command()))
        out = self.advance(41)
        self.assertIn('P_DONE', out)
        self.assertIn('P_DC_ON -1', out)
        self.assertEqual(self.d.contador, 4000)
        self.assertFalse(self.d.ocupado)


class PanelDosificacionTest(unittest.TestCase):
    def setUp(self):
        self.t = 0.0
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for name, value in [('dosificadora.interfaz_dosificacion.tk', fake_tk()),
                           ('dosificadora.interfaz_dosificacion.ttk', fake_ttk()),
                           ('dosificadora.interfaz_dosificacion.messagebox', Mock()),
                           ('dosificadora.arduino_virtual.monotonic', lambda:self.t),
                           ('dosificadora.conexion_serial.monotonic', lambda:self.t),
                           ('time.monotonic', lambda:self.t)]:
            p = patch(name, value)
            p.start()
            self.addCleanup(p.stop)
        self.notebook = Widget()
        self.conn = ConexionArduinoVirtual(self.receive, self.connection, Mock())
        self.panel = PanelDosificacion(self.notebook, self.conn.enviar, lambda:True,
                                     virtual=True, datos=self.dir.name)
        self.conn.conectar(PUERTO_VIRTUAL, automatico=True)
        self.avanzar(4.6)
        self.panel.simular('SIM_CUP 1')
        self.avanzar(1.4)
        self.assertTrue(self.panel.tare_ready)
        self.assertTrue(self.panel.fresh())

    def connection(self, estado, detalle):
        self.panel.conexion(estado is EstadoConexion.CONECTADO)

    def receive(self, line):
        if line.startswith('DOSIF '):
            self.panel.recibir(line[6:])

    def avanzar(self, seconds):
        end = self.t + seconds
        while self.t < end - 1e-9:
            self.t = min(self.t + 0.05, end)
            self.conn.sondear()
            self.panel.poll()

    def test_pestanas_y_dosis_realista_sin_tk(self):
        self.assertEqual(self.notebook.tabs, ['Control manual', 'Dosificación', 'Experimentos'])
        self.assertEqual(self.panel.dose_vars['residual_g'].get(), '11')
        self.panel.start_dose()
        self.assertEqual(self.panel.phase, 'pending')
        self.avanzar(42)
        self.assertEqual(self.panel.phase, 'idle')
        self.assertFalse(self.panel.ocupado)
        meta = json.loads(self.panel.trial.base.with_suffix('.json').read_text())
        self.assertTrue(meta['simulated'])
        self.assertIn(meta['status'], ('target_reached', 'drain_turn_limit'))
        self.assertGreater(meta['dispensed_g'], 20)
        self.assertLess(meta['dispensed_g'], 29)
        self.assertGreaterEqual(meta['actual_pre_agitation_s'], 10.99)
        self.assertGreaterEqual(meta['cut_request_mass_g'], 14)
        self.assertGreater(meta['step_pulses'], meta['agitator_off_pulses'])
        self.assertTrue(Path(self.dir.name, 'dosificacion.json').exists())
        self.assertTrue(self.panel.trial.base.with_suffix('.csv').exists())

    def test_distribucion_fija_controles_y_grafica(self):
        p = self.panel
        self.assertEqual(p.dose_start.master, p.tab_ui[p.dose_tab]['actions'])
        self.assertEqual(p.dose_stop.master, p.tab_ui[p.dose_tab]['actions'])
        self.assertEqual(p.pattern_start.master, p.tab_ui[p.pattern_tab]['actions'])
        self.assertIs(p.dose_graph.master.master, p.tab_ui[p.dose_tab]['right'])
        self.assertIs(p.graph.master.master, p.tab_ui[p.pattern_tab]['right'])
        self.assertEqual(len(p.cup_buttons), 3)
        for cup in p.cup_buttons:
            self.assertIs(cup.props['variable'], p.vaso_virtual)
        self.assertEqual(p.phase_text.get(), 'En espera')
        p.start_dose()
        self.avanzar(1)
        self.assertEqual(p.phase_text.get(), 'Preagitación')
        self.assertEqual(p.target_entry.props['state'], 'disabled')
        self.avanzar(11)
        self.assertEqual(p.phase_text.get(), 'Alimentación')
        self.avanzar(35)
        self.assertFalse(p.ocupado)
        self.assertIn(' g', p.result_short.get())
        self.assertEqual(p.target_entry.props['state'], 'normal')

    def test_retiro_vaso_aborta(self):
        self.panel.start_dose()
        self.avanzar(3)
        self.panel.simular('SIM_CUP 0')
        self.avanzar(2)
        self.assertFalse(self.panel.ocupado)
        self.assertEqual(self.panel.trial.meta['status'], 'vessel_removed')
        self.assertIsNone(self.panel.trial.meta['dispensed_g'])

    def test_sin_flujo_limite_alimentacion(self):
        self.panel.simular('SIM_FLOW 0')
        self.panel.start_dose()
        self.avanzar(40)
        self.assertEqual(self.panel.trial.meta['status'], 'feed_limit_reached')
        self.assertLess(abs(self.panel.trial.meta['dispensed_g']), 0.3)
        self.assertFalse(self.panel.ocupado)

    def test_fallo_sensor_aborta(self):
        self.panel.start_dose()
        self.avanzar(3)
        self.panel.simular('SIM_HX TIMEOUT')
        self.avanzar(1)
        self.assertEqual(self.panel.trial.meta['status'], 'sensor_error')
        self.assertFalse(self.panel.ocupado)

    def test_patron_y_guardado(self):
        self.panel.start_pattern()
        self.avanzar(45)
        self.assertEqual(self.panel.trial.meta['status'], 'completed')
        self.assertEqual(self.panel.trial.meta['step_pulses'], 4000)
        self.assertFalse(self.panel.ocupado)
        self.panel.save_pattern()
        self.assertTrue(Path(self.dir.name, 'patrones.json').exists())

    def test_perfil_guardado_y_modo_fisico_bloqueado(self):
        self.panel.cargar_perfil('inicial')
        self.panel.guardar_perfil()
        self.assertEqual(json.loads(Path(self.dir.name, 'dosificacion.json').read_text())['residual_g'], '4.4146')
        send = Mock()
        real = PanelDosificacion(Widget(), send, lambda:True, virtual=False, datos=self.dir.name)
        real.conexion(True)
        real.start_dose()
        real.manual_dc(False)
        real.send('GDOSE')
        send.assert_not_called()
        self.assertEqual(real.dose_start.props['state'], 'disabled')

    def test_stop_global_y_desconexion(self):
        self.panel.start_dose()
        self.avanzar(2)
        self.panel.preparar_paro_global()
        self.conn.enviar('STOP')
        self.avanzar(4)
        self.assertEqual(self.panel.trial.meta['status'], 'aborted')
        self.panel.start_dose()
        self.avanzar(2)
        self.conn.desconectar()
        self.assertEqual(self.panel.trial.meta['status'], 'connection_lost')
        self.assertFalse(self.panel.ocupado)

    def test_app_completa_construccion_y_pedido_tras_ensayo(self):
        with patch('dosificadora.interfaz_tk.tk', fake_tk()), patch('dosificadora.interfaz_tk.ttk', fake_ttk()), patch.dict('os.environ', {'UKUMARI_DATOS_DOSIFICACION': self.dir.name}):
            app = BandaDualApp(Widget(), arduino_virtual=True)
            app.auto_connect()
            for _ in range(100):
                self.t += 0.05
                app.poll_connection()
            panel = app.panel_dosificacion
            self.assertTrue(panel.ready)
            self.assertFalse(panel.ocupado)
            panel.simular('SIM_CUP 1')
            for _ in range(25):
                self.t += 0.05
                app.poll_connection()
            panel.start_dose()
            for _ in range(2):
                self.t += 0.05
                app.poll_connection()
            self.assertFalse(app.iniciar_pedido(4))
            app.carro.detener()
            for _ in range(80):
                self.t += 0.05
                app.poll_connection()
            self.assertFalse(panel.ocupado)
            self.assertTrue(app.iniciar_pedido(4))
            for _ in range(450):
                self.t += 0.05
                app.poll_connection()
            self.assertFalse(app.pedido_en_curso)
            self.assertTrue(app.carro.sensores_ir[5])

    def test_interlock_controlador_de_banda(self):
        app = BandaDualApp.__new__(BandaDualApp)
        app.panel_dosificacion = self.panel
        app.pago = None
        app.pedido_en_curso = False
        app.conexion = self.conn
        app.write_terminal = Mock()
        self.panel.start_dose()
        self.assertFalse(app.enviar_banda('HOME'))
        self.assertFalse(app.enviar_banda('RUN 4'))
        self.assertTrue(app.enviar_banda('STOP'))
        self.avanzar(4)
        self.assertTrue(app.enviar_banda('HOME'))


if __name__ == '__main__':
    unittest.main()
