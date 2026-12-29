"""Configuración persistente y ensayos del administrador, sin Arduino ni pagos."""
import tempfile
import unittest
from pathlib import Path

from dosificadora.web.admin import MegaAdmin, Telemetria, VirtualAdmin, comandos
from dosificadora.web.ciclo import AccionInvalida
from dosificadora.web.configuracion import CAMPOS, motor_default, sentido_agitador
from test_admin_web import FakeSerial, frame


def motor(**datos):
    return dict(motor_default(), canal=0, **datos)


def config_frame():
    valores = ",".join(str(motor_default()[k]) for k in CAMPOS)
    return ("CONFIG:224.000000,135,1\n" +
            "".join(f"MOTORCFG:{c},{valores}\n" for c in range(3)) +
            "PROFILE 4 1 25.00\nPROFILE 3 0 25.00\nPROFILE 2 0 25.00\n").encode()


class ConfiguracionMotoresTest(unittest.TestCase):
    def setUp(self):
        self.now = 10.0

    def reloj(self):
        return self.now

    def test_validacion_protocolo(self):
        self.assertEqual(comandos("guardar_carro", dict(pwm=120, invertir=0, confirmar=True)),
                         ["CFG CAR 120 0"])
        self.assertEqual(comandos("guardar_motor", motor(confirmar=True)),
                         ["CFG MOTOR 4 1 1 100 0 3000 3500 500 1 0 400 200 200"])
        self.assertEqual(comandos("patron", motor())[0],
                         "DOSIF TESTPAT 4 1 1 100 0 3000 3500 500 1 0 400 200 200")
        for datos in (motor(dir_agitador=0), motor(modo=2), motor(ciclos=20),
                      motor(pausa_ms=0)):
            with self.assertRaises(AccionInvalida):
                comandos("patron", datos)
        # Una prueba aislada no debe depender del borrador del tornillo.
        self.assertEqual(comandos("patron", motor(pasos=99999, pps=1, dir_tornillo=True)),
                         comandos("patron", motor()))
        with self.assertRaises(AccionInvalida):
            comandos("conjunto", motor(pasos=99999, pps=1))
        with self.assertRaises(AccionInvalida):
            comandos("conjunto", motor(retardo_ms=2000))
        with self.assertRaises(AccionInvalida):
            comandos("guardar_motor", motor())
        with self.assertRaises(AccionInvalida):
            comandos("guardar_carro", dict(pwm=120, invertir=2, confirmar=True))

    def test_plazo_real_guardado_y_compatibilidad(self):
        for s in (0, 61, True, 2.5, "15"):
            with self.assertRaises(AccionInvalida):
                comandos("guardar_tramo", dict(tiempo_tramo_s=s, confirmar=True))
        with self.assertRaises(AccionInvalida):
            comandos("guardar_tramo", dict(tiempo_tramo_s=15))
        d = MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx = b"READY UKUMARI_MEGA_V2_AGUA\n" + frame() + config_frame()
        d.tick(False)
        self.assertIsNone(d.estado()["tramo"])
        with self.assertRaises(AccionInvalida):
            d.accion("guardar_tramo", dict(tiempo_tramo_s=25, confirmar=True))
        d.serial.rx = b"TRAVELCFG:15,1\n"
        d.tick(False)
        d.accion("guardar_tramo", dict(tiempo_tramo_s=25, confirmar=True))
        self.assertIn("CFG TRAVEL 25", d.serial.tx)
        self.assertEqual(d.estado()["tramo"]["limite_s"], 15)
        self.assertEqual(d.estado()["guardado"]["estado"], "pendiente")
        d.serial.rx = b"CFG TRAVEL OK\nTRAVELCFG:25,1\n"
        d.tick(False)
        self.assertEqual(d.estado()["tramo"]["limite_s"], 25)
        self.assertEqual(d.estado()["guardado"]["estado"], "ok")
        d.serial.rx = frame().replace(b"0 0 0 0 1\n", b"0 1 0 0 1\n")
        d.tick(False)
        with self.assertRaises(AccionInvalida):
            d.accion("guardar_tramo", dict(tiempo_tramo_s=40, confirmar=True))
        d.cerrar()

    def test_tramos_virtual_manual_y_persistencia(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "ajustes.json"
            d = VirtualAdmin(self.reloj, config_path=ruta)
            d.accion("guardar_tramo", dict(tiempo_tramo_s=2, confirmar=True))
            d = VirtualAdmin(self.reloj, config_path=ruta)
            d.tick(True)
            self.assertEqual(d.estado()["tramo"]["limite_s"], 2)
            d.accion("armar", {})
            d.accion("avance", {})
            d.accion("simular", dict(sensor="ir5", valor=0)) # controlar los IR manualmente
            self.now += 1.4
            d.accion("simular", dict(sensor="ir4", valor=1))
            d.accion("simular", dict(sensor="ir4", valor=0))
            self.now += 1.4
            d.accion("simular", dict(sensor="ir3", valor=1))
            self.assertEqual(d.e["etapa"], 7) # más de 2 s desde el inicio
            d.accion("simular", dict(sensor="ir3", valor=0))
            self.now += 1.4
            d.accion("simular", dict(sensor="ir3", valor=1)) # repetido: no reinicia
            d.accion("simular", dict(sensor="ir3", valor=0))
            self.now += .7
            d.tick(True)
            self.assertEqual(d.e["etapa"], 10)
            self.assertFalse(d.e["armado"])
            self.assertFalse(d.a["carro_pwm"])
            self.assertIn("ERROR: CARRO_TIEMPO_TRAMO", d.estado()["eventos"])

    def test_tramos_virtual_automaticos(self):
        d = VirtualAdmin(self.reloj)
        d.accion("guardar_tramo", dict(tiempo_tramo_s=1, confirmar=True))
        d.accion("armar", {})
        d.accion("avance", {})
        for est in (3, 2, 1, 0):
            self.now += .75
            d.tick(True)
            self.assertEqual(d.ir[est], 1)
        self.assertEqual(d.e["etapa"], 0)
        self.assertFalse(d.a["carro_pwm"])

    def test_giro_directo_con_firmware_v2_anterior(self):
        d = MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx = b"READY UKUMARI_MEGA_V2_AGUA\n" + frame()
        d.tick(True)
        self.assertIsNone(d.estado()["configuracion"])
        d.accion("armar", {})
        d.serial.rx = b"ARM OK\n" + frame().replace(b"0 0 0 0 1\n", b"0 1 0 0 1\n")
        d.tick(True)
        with self.assertRaises(AccionInvalida):
            d.accion("patron", motor())
        d.accion("agitador", dict(canal=2, pwm=150, sentido=-1, ms=2000))
        self.assertIn("DOSIF TESTDC 2 150 -1 2000 200", d.serial.tx)
        self.assertEqual(d.estado()["prueba_agitacion"]["estado"], "enviada")
        d.serial.rx = b"DOSIF BUSY\n"
        d.tick(True)
        self.assertEqual(d.estado()["prueba_agitacion"]["estado"], "aceptada")
        d.serial.rx = b"DOSIF DONE\n"
        d.tick(True)
        self.assertEqual(d.estado()["prueba_agitacion"]["estado"], "finalizada")
        d.cerrar()

    def test_rechazo_real_del_ensayo_visible(self):
        d = MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx = b"READY UKUMARI_MEGA_V2_AGUA\n" + frame() + config_frame()
        d.tick(True)
        d.accion("armar", {})
        d.serial.rx = b"ARM OK\n" + frame().replace(b"0 0 0 0 1\n", b"0 1 0 0 1\n") + config_frame()
        d.tick(True)
        d.accion("patron", motor(pasos=99999))
        self.assertIn("DOSIF TESTPAT 4 1 1 100 0 3000 3500 500 1 0 400 200 200", d.serial.tx)
        d.serial.rx = b"ERROR: TEST_PATRON_RECHAZADO\n"
        d.tick(True)
        self.assertEqual(d.estado()["prueba_agitacion"]["estado"], "error")
        self.assertIn("TEST_PATRON_RECHAZADO", d.estado()["prueba_agitacion"]["mensaje"])
        d.cerrar()

    def test_tres_patrones(self):
        m = motor(dir_agitador=-1, on_ms=300, pausa_ms=200, intervalo_ms=1000)
        for modo, esperado in (
            (0, [-1, 0, 0, 0, -1]),
            (1, [-1, 0, 0, 0, 1]),
            (2, [-1, 0, 1, 0, -1]),
        ):
            self.assertEqual([sentido_agitador(dict(m, modo=modo), t)
                              for t in (100, 350, 550, 850, 1100)], esperado)

    def test_persistencia_virtual_y_reinicio(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp) / "ajustes.json"
            d = VirtualAdmin(self.reloj, config_path=ruta)
            d.accion("simular", dict(sensor="vaso", valor=0))
            d.accion("calibrar", dict(factor=-221.5, confirmar=True))
            d.accion("guardar_carro", dict(pwm=155, invertir=0, confirmar=True))
            d.accion("guardar_motor", motor(dir_tornillo=-1, dir_agitador=-1, pwm=135,
                                            modo=2, intervalo_ms=8000, confirmar=True))
            d.accion("armar", {})
            d.accion("avance", {})
            self.assertEqual(d.estado()["act"]["carro_dir"], 1)
            with self.assertRaises(AccionInvalida):
                d.accion("guardar_carro", dict(pwm=180, invertir=1, confirmar=True))
            d.accion("stop", {})
            nuevo = VirtualAdmin(self.reloj, config_path=ruta)
            nuevo.tick(False)
            cfg = nuevo.estado()["configuracion"]
            self.assertEqual(cfg["factor"], -221.5)
            self.assertEqual((cfg["pwm"], cfg["invertir"]), (155, 0))
            self.assertEqual(cfg["motores"][0]["dir_tornillo"], -1)
            self.assertEqual(cfg["motores"][0]["modo"], 2)
            self.assertEqual(cfg["motores"][1], motor_default())
            self.assertFalse(nuevo.e["armado"])
            self.assertFalse(nuevo.e["tara"])
            self.assertFalse(nuevo.a["carro_pwm"])

    def test_simulacion_patron_y_stop(self):
        d = VirtualAdmin(self.reloj)
        d.accion("armar", {})
        m = motor(modo=2, dir_agitador=-1, on_ms=300, pausa_ms=200,
                  intervalo_ms=1000, ciclos=2)
        d.accion("patron", m)
        self.assertEqual(d.estado()["act"]["ag_dir"], -1)
        self.now += .35
        d.tick(True)
        self.assertEqual(d.estado()["act"]["ag_pwm"], 0)
        self.now += .2
        d.tick(True)
        self.assertEqual(d.estado()["act"]["ag_dir"], 1)
        d.accion("stop", {})
        self.assertEqual(d.a["ag_pwm"], 0)
        d.accion("armar", {})
        d.accion("conjunto", dict(m, retardo_ms=100, dir_tornillo=-1))
        self.assertEqual(d.a["ag_pwm"], 0)
        self.assertEqual(d.a["eje_dir"], -1)
        self.now += .15
        d.tick(True)
        self.assertEqual(d.a["ag_dir"], -1)
        d.tick(False)
        self.assertEqual(d.a["ag_pwm"], 0)
        self.assertFalse(d.a["eje_activo"])

    def test_telemetria_real_y_compatibilidad(self):
        t = Telemetria(self.reloj)
        t.recibir("CONFIG:224,135,1")
        self.assertIsNone(t.estado()["configuracion"])  # faltan los tres motores
        for linea in config_frame().decode().splitlines():
            t.recibir(linea)
        self.assertEqual(t.estado()["configuracion"]["perfiles"], [1, 0, 0])
        self.assertEqual(t.estado()["configuracion"]["motores"][2], motor_default())
        t.recibir("MOTORCFG:2,0,0,0,9,0,0,0,0,0,0,0,0")
        self.assertEqual(t.estado()["configuracion"]["motores"][2], motor_default())
        self.now += 2
        self.assertIsNone(t.estado()["configuracion"])

    def test_real_guardado_requiere_stop_y_firmware(self):
        d = MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx = b"READY UKUMARI_MEGA_V2_AGUA\n" + frame()
        d.tick(False)
        with self.assertRaises(AccionInvalida):
            d.accion("guardar_carro", dict(pwm=140, invertir=0, confirmar=True))
        d.serial.rx = config_frame()
        d.tick(False)
        d.accion("guardar_carro", dict(pwm=140, invertir=0, confirmar=True))
        self.assertIn("CFG CAR 140 0", d.serial.tx)
        # No se inventa el nuevo PWM hasta la confirmación por serie.
        self.assertEqual(d.estado()["configuracion"]["pwm"], 135)
        self.assertEqual(d.estado()["guardado"]["estado"], "pendiente")
        with self.assertRaises(AccionInvalida):
            d.accion("armar", {})
        d.serial.rx = b"CFG CAR OK\n" + config_frame().replace(b"224.000000,135,1", b"224.000000,140,0")
        d.tick(False)
        self.assertEqual(d.estado()["guardado"]["estado"], "ok")
        self.assertEqual(d.estado()["configuracion"]["pwm"], 140)
        d.accion("aplicar_perfil", dict(canal=0, confirmar=True))
        self.assertIn("CFG APPLY 4", d.serial.tx)
        d.serial.rx = b"CFG APPLY OK 4\n"
        d.tick(False)
        with self.assertRaises(AccionInvalida):
            d.accion("aplicar_perfil", dict(canal=1, confirmar=True))
        d.serial.rx = frame().replace(b"0 0 0 0 1\n", b"0 1 0 0 1\n") + config_frame()
        d.tick(True)
        with self.assertRaises(AccionInvalida):
            d.accion("guardar_motor", motor(confirmar=True))
        d.cerrar()
