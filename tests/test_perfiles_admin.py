"""Comunicación real emulada, perfiles por sabor y persistencia independiente."""
import json
import tempfile
import unittest
from pathlib import Path

from dosificadora.web.admin import MegaAdmin, VirtualAdmin, Telemetria, comandos
from dosificadora.web.ciclo import AccionInvalida
from dosificadora.web.configuracion import (
    PERFIL_CAMPOS, perfil_default, motor_default, editar_perfil, guardar_virtual,
)
from test_admin_web import FakeSerial, frame
from test_configuracion_motores import config_frame


def dosis(canal=0, **kwargs):
    d = dict(canal=canal, modo_dosis=1, objetivo_g=25, corte_g=22, tolerancia_g=1,
             limite_pasos=600, cola_pasos=100, velocidad_pps=200, previos=0, confirmar=True)
    d.update(kwargs)
    return d


def perfil_frame(perfiles):
    return "".join("DOSECFG:" + str(c) + "," + ",".join(str(p[k]) for k in PERFIL_CAMPOS) + "\n"
                   for c, p in enumerate(perfiles)).encode()


class PerfilAdminTest(unittest.TestCase):
    def setUp(self):
        self.now = 10.0

    def reloj(self):
        return self.now

    def test_validacion_comando_y_masas(self):
        self.assertEqual(comandos("guardar_perfil", dosis()),
                         ["CFG DOSE 4 1 25.000000 22.000000 1.000000 600 100 200 0"])
        for cambio in (dict(corte_g=26), dict(corte_g=float("nan")), dict(objetivo_g=0),
                       dict(limite_pasos=0), dict(cola_pasos=1000000), dict(modo_dosis=2),
                       dict(tolerancia_g=26), dict(confirmar=False)):
            with self.assertRaises(AccionInvalida):
                comandos("guardar_perfil", dosis(**cambio))
        with self.assertRaises(AccionInvalida):
            editar_perfil(perfil_default(), dosis(limite_pasos=1000000, velocidad_pps=1), motor_default())

    def test_real_recupera_y_guarda_sin_inventar_datos(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)/"mega.json"
            d = MegaAdmin("COM5", self.reloj, FakeSerial, config_path=ruta)
            d.serial.rx = b"READY UKUMARI_MEGA_V2_AGUA\n" + frame() + config_frame()
            d.tick(False)
            with self.assertRaises(AccionInvalida):
                d.accion("guardar_perfil", dosis())
            p = [perfil_default() for _ in range(3)]
            p[0] = editar_perfil(p[0], dosis(corte_g=20), motor_default())
            d.serial.rx = perfil_frame(p) + b"TRAVELCFG:15,1\n"
            d.tick(False)
            self.assertEqual(d.estado()["perfiles_dosis"][0]["corte_g"],20)
            self.assertEqual(json.loads(ruta.read_text())["perfiles_dosis"][0]["corte_g"],20)
            d.accion("guardar_perfil", dosis())
            self.assertEqual(d.estado()["guardado"]["estado"],"pendiente")
            self.assertEqual(d.estado()["perfiles_dosis"][0]["corte_g"],20)
            self.assertIn("CFG DOSE 4 1 25.000000 22.000000 1.000000 600 100 200 0",d.serial.tx)
            p[0]["corte_g"] = 22
            self.now += 2.1
            d.serial.rx = b"CFG DOSE OK 4\n" + frame() + config_frame() + perfil_frame(p) + b"TRAVELCFG:15,1\n"
            d.tick(False)
            self.assertEqual(d.estado()["guardado"]["estado"],"ok")
            self.assertEqual(d.estado()["perfiles_dosis"][0]["corte_g"],22)
            self.assertEqual(json.loads(ruta.read_text())["perfiles_dosis"][0]["corte_g"],22)
            self.assertEqual(json.loads(ruta.read_text())["perfiles_dosis"][1]["modo_dosis"],0)
            d.serial.rx = frame().replace(b"0 0 0 0 1\n", b"0 1 0 0 1\n")
            d.tick(True)
            with self.assertRaises(AccionInvalida):
                d.accion("guardar_perfil", dosis(corte_g=21))
            d.cerrar()

    def test_virtual_migracion_y_perfiles_independientes(self):
        with tempfile.TemporaryDirectory() as tmp:
            ruta = Path(tmp)/"virtual.json"
            guardar_virtual(ruta, dict(factor=224,pwm=143,invertir=0,
                                       motores=[motor_default() for _ in range(3)]))
            d = VirtualAdmin(self.reloj, config_path=ruta)
            self.assertEqual(d.pwm,143)
            self.assertEqual(d.perfiles_dosis[0]["modo_dosis"],0)
            d.accion("guardar_perfil", dosis(corte_g=21))
            d.accion("guardar_perfil", dosis(1, corte_g=19))
            d.accion("guardar_perfil", dosis(0, corte_g=22))
            nuevo = VirtualAdmin(self.reloj, config_path=ruta)
            self.assertEqual([p["corte_g"] for p in nuevo.perfiles_dosis],[22,19,25])
            self.assertEqual(nuevo.perfiles_dosis[2]["modo_dosis"],0)
            self.assertEqual(nuevo.pwm,143)
            self.assertFalse(nuevo.e["armado"])
            self.assertFalse(nuevo.e["tara"])

    def test_virtual_dosis_corte_y_cola(self):
        d = VirtualAdmin(self.reloj)
        d.accion("guardar_perfil", dosis())
        d.accion("armar", {})
        with self.assertRaises(AccionInvalida):
            d.accion("probar_dosis", dict(canal=0, confirmar=True))
        d.accion("simular", dict(sensor="ir5",valor=0))
        d.accion("simular", dict(sensor="ir4",valor=1))
        d.accion("probar_dosis", dict(canal=0, confirmar=True))
        self.now += 1
        d.tick(True)
        self.assertEqual(d.a["ag_pwm"],100)
        self.assertTrue(d.a["eje_activo"])
        self.now += 2
        d.tick(True)
        self.assertEqual(d.a["ag_pwm"],0)
        self.assertTrue(d.a["eje_activo"])
        self.assertAlmostEqual(d.masa,127)
        self.now += .5
        d.tick(True)
        self.assertFalse(d.a["eje_activo"])
        self.assertAlmostEqual(d.masa,130)
        self.now += 2.5
        d.tick(True)
        self.assertEqual(d.e["etapa"],0)
        self.assertIsNone(d.dosis_virtual)
        self.assertIn("Dosis virtual finalizada",d.estado()["eventos"])

    def test_telemetria_protegida(self):
        t = Telemetria(self.reloj)
        p = editar_perfil(perfil_default(), dosis(corte_g=21), motor_default())
        t.recibir(perfil_frame([p,p,p]).decode().splitlines()[0])
        self.assertEqual(t.estado()["perfiles_dosis"][0]["corte_g"],21)
        t.recibir("DOSECFG:0,1,25,26,1,100,0,200,0,1,100,0,1,3000,500,3500")
        self.assertEqual(t.estado()["perfiles_dosis"][0]["corte_g"],21)
        self.now += 2.1
        self.assertIsNone(t.estado()["perfiles_dosis"][0])


if __name__ == "__main__":
    unittest.main()
