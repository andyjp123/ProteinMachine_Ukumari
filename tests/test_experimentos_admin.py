"""Ensayo temporal, telemetría sincronizada y protecciones real/virtual."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from dosificadora.web.admin import MegaAdmin, VirtualAdmin, comandos
from dosificadora.web.ciclo import AccionInvalida
from dosificadora.web.configuracion import PERFIL_CAMPOS, perfil_default, motor_default
from test_admin_web import FakeSerial, frame


def ensayo(**cambios):
    p = dict(perfil_default(), modo_dosis=1, objetivo_g=25, corte_g=22,
             tolerancia_g=1, limite_pasos=600, cola_pasos=100, velocidad_pps=200,
             previos=0, spr=200, canal=0, confirmar=True)
    p.update(cambios)
    return p


class ExperimentoTest(unittest.TestCase):
    def setUp(self):
        self.now = 10.0

    def reloj(self):
        return self.now

    def avanzar(self, d, segundos):
        self.now += segundos
        d.tick(True)

    def virtual(self, **kwargs):
        d = VirtualAdmin(self.reloj, **kwargs)
        d.accion("simular", dict(sensor="ir5", valor=0))
        d.accion("simular", dict(sensor="ir4", valor=1))
        d.accion("armar", {})
        return d

    def real(self, cap=True):
        d = MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx = b"READY UKUMARI_MEGA_V2_AGUA\n" + frame().replace(b"0,0,0,0,1", b"0,0,0,1,0")
        if cap:
            d.serial.rx += b"EXP CAP 1\n"
        d.tick(False)
        d.accion("armar", {})
        d.serial.rx = b"ARM OK\nSTATE UKUMARI_MEGA_V2_AGUA 0 1 0 0 1\n"
        d.tick(True)
        return d

    def test_comando_atomico_y_validacion(self):
        p = ensayo()
        cmd = comandos("experimentar",p,17)[0]
        self.assertEqual(cmd.split()[:4], ["DOSIF","EXP","17","4"])
        self.assertEqual(len(cmd.split()),20)
        self.assertLess(len(cmd),192)
        for cambios in (dict(confirmar=False), dict(modo_dosis=0), dict(corte_g=26),
                        dict(spr=0), dict(dir_tornillo=0), dict(intervalo_ms=100),
                        dict(limite_pasos=1000000, velocidad_pps=1),
                        dict(modo_dosis=2, cola_pasos=1)):
            with self.subTest(cambios=cambios), self.assertRaises(AccionInvalida):
                comandos("experimentar",ensayo(**cambios))

    def test_virtual_iterar_sin_guardar_y_residual(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)/"virtual.json"
            d = self.virtual(config_path=ruta)
            antes = deepcopy(d.configuracion())
            d.accion("experimentar",ensayo())
            self.avanzar(d, .5)
            self.avanzar(d, 1)
            self.assertEqual(d.a["ag_pwm"],150)
            self.assertTrue(d.a["eje_activo"])
            self.avanzar(d, 1.75)
            self.assertEqual(d.a["ag_pwm"],0)
            self.assertTrue(d.a["eje_activo"])
            self.assertAlmostEqual(d.estado()["experimento"]["corte"]["ganancia"],22)
            self.avanzar(d, .5)
            self.assertFalse(d.a["eje_activo"])
            self.avanzar(d, 2.5)
            a = d.estado()["experimento"]
            self.assertEqual(a["estado"],"ok")
            self.assertAlmostEqual(a["masa_final"],25)
            self.assertAlmostEqual(a["residual_g"],3)
            self.assertEqual(a["pasos"],625)
            self.assertEqual(d.configuracion(),antes)
            self.assertFalse(ruta.exists())
            # Segundo ensayo por vueltas: diferencia de masa medible, sin corte GIW.
            d.accion("experimentar",ensayo(modo_dosis=2,corte_g=25,cola_pasos=0,limite_pasos=500))
            self.avanzar(d,6)
            a = d.estado()["experimento"]
            self.assertEqual(a["estado"],"fuera_tolerancia")
            self.assertAlmostEqual(a["masa_final"],20)
            self.assertEqual(a["error_g"],-5)
            self.assertIsNone(a["corte"])
            self.assertEqual(len(d.estado()["historial_experimentos"]),2)
            self.assertEqual(d.configuracion(),antes)

    def test_virtual_seguridad_y_cancelacion(self):
        d = VirtualAdmin(self.reloj)
        d.accion("armar",{})
        with self.assertRaises(AccionInvalida):
            d.accion("experimentar",ensayo())
        d = self.virtual()
        d.accion("experimentar",ensayo(previos=1))
        self.avanzar(d,.6)
        with self.assertRaises(AccionInvalida):
            d.accion("experimentar",ensayo())
        d.accion("simular",dict(sensor="hx",valor=0))
        self.assertFalse(d.e["armado"])
        self.assertFalse(d.a["ag_pwm"])
        self.assertIsNone(d.estado()["experimento"]["masa_final"])
        self.assertEqual(d.estado()["experimento"]["estado"],"error")
        d = self.virtual()
        d.accion("experimentar",ensayo())
        d.accion("stop",{})
        self.assertEqual(d.estado()["experimento"]["estado"],"cancelado")
        self.assertIsNone(d.estado()["experimento"]["masa_final"])
        self.assertFalse(d.a["eje_activo"])

    def test_real_sin_perfil_y_resultado_estable_fuera_de_tolerancia(self):
        d = self.real()
        d.accion("experimentar",ensayo(dir_tornillo=-1,pwm=91))
        a = d.estado()["experimento"]
        i = a["id"]
        self.assertEqual(a["estado"],"enviada")
        self.assertEqual(a["parametros"]["pwm"],91)
        self.assertTrue(d.serial.tx[-1].startswith(f"DOSIF EXP {i} 4 "))
        with self.assertRaises(AccionInvalida):
            d.accion("tornillo",dict(canal=0,sentido=1,pasos=200,pps=100,spr=200))
        d.serial.rx = (f"EXP START {i+1}\nEXP START {i}\nEXP DATA {i} 250 1 0 0 0 0 0 0 0\n"
                       f"EXP DATA {i} 500 3 1 21.8 21.5 600 91 1 1\n"
                       f"EXP DATA {i} 750 4 1 nan 22 620 0 0 1\n"
                       f"EXP CUT {i} 22.2 605 600\n"
                       f"ERROR: DOSIFICACION MASA_FUERA_TOLERANCIA\nEXP END {i} 2 1 23 700 4200\n").encode()
        d.tick(True)
        a = d.estado()["experimento"]
        self.assertEqual(a["estado"],"fuera_tolerancia")
        self.assertEqual(a["masa_final"],23)
        self.assertAlmostEqual(a["residual_g"],.8)
        self.assertIsNone(a["muestras"][0]["ganancia"])
        self.assertEqual(len(a["muestras"]),2)
        self.assertEqual(a["muestras"][1]["pwm"],91)
        self.assertEqual(d.estado()["historial_experimentos"][0]["masa_final"],23)
        self.assertFalse(any(x.startswith("CFG") for x in d.serial.tx))

    def test_real_firmware_anterior_y_timeout(self):
        d=self.real(cap=False)
        with self.assertRaises(AccionInvalida):
            d.accion("experimentar",ensayo())
        d=self.real()
        d.accion("experimentar",ensayo())
        self.avanzar(d,2.6)
        self.assertEqual(d.estado()["experimento"]["estado"],"error")
        self.assertIsNone(d.estado()["experimento"]["masa_final"])
        self.assertIn("STOP",d.serial.tx)
        self.assertFalse(d.autorizado)


if __name__ == "__main__":
    unittest.main()
