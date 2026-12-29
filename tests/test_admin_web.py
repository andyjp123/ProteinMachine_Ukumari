# Pruebas del contrato HTTP, la telemetría y el acceso de administrador.
import json
import unittest
from threading import Thread
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from dosificadora.web.admin import Telemetria, VirtualAdmin, MegaAdmin, SesionAdmin, comandos
from dosificadora.web.ciclo import AccionInvalida
from dosificadora.web.servidor import ServidorWeb

class FakeSerial:
    def __init__(self, *args, **kwargs):
        self.rx=b""
        self.tx=[]
        self.closed=False
    @property
    def in_waiting(self): return len(self.rx)
    def read(self, n):
        res, self.rx=self.rx[:n], self.rx[n:]
        return res
    def write(self, b): self.tx.append(b.decode().strip());return len(b)
    def close(self): self.closed=True

def frame():
    return (b"SENS:0,0,0,0,1\nSAFE:1,1\nSTATE UKUMARI_MEGA_V2_AGUA 0 0 0 0 1\n"
            b"DOSIF MASS 500 105.0000 105.0000 0 0\nACT:1,0,0,0,-1,0,0,-1,0,0,0,0,200,0\nWEIGHT:1,23520,1,0\n")

class AdminTest(unittest.TestCase):
    def setUp(self): self.now=10
    def reloj(self): return self.now
    def test_virtual_pulsos_y_conflicto_ir(self):
        d=VirtualAdmin(self.reloj);s=SesionAdmin(d, "123", self.reloj);s.login("123");s.tick()
        d.accion("armar", {});d.accion("tornillo", dict(canal=2, sentido=-1, pasos=400, pps=200, spr=200))
        self.now+=1;s.tick()
        self.assertEqual(d.estado()["act"]["pasos"], 200)
        self.assertEqual(d.estado()["act"]["eje_canal"], 2)
        self.assertNotIn("carga", d.estado()["seguridad"])
        self.assertNotIn("entrega", d.estado()["simulacion"])
        with self.assertRaises(AccionInvalida): d.accion("simular", dict(sensor="carga", valor=0))
        d.accion("simular", dict(sensor="ir1", valor=1))
        self.assertEqual(d.estado()["act"]["eje_activo"], 0)
        self.assertEqual(d.estado()["estado"]["armado"], 0)
        with self.assertRaises(AccionInvalida): d.accion("armar", {})
    def test_expiracion_bomba(self):
        d=VirtualAdmin(self.reloj);s=SesionAdmin(d, "123", self.reloj);s.login("123");s.tick()
        d.accion("armar", {});d.accion("bomba", {});self.assertTrue(d.estado()["act"]["bomba"])
        self.now+=3.1;s.tick()
        self.assertIsNone(s.token);self.assertFalse(d.estado()["act"]["bomba"])
    def test_serial_sin_inventar(self):
        d=MegaAdmin("COM5", self.reloj, FakeSerial)
        self.assertFalse(d.estado()["conectado"]);d.serial.rx=b"READY UKUMARI_MEGA_V2_AGUA\n"+frame()
        d.tick(False);self.assertTrue(d.estado()["conectado"])
        self.assertEqual(d.estado()["masa"]["instantanea"], 105)
        self.assertNotIn("PING", d.serial.tx)
        self.assertTrue(d.estado()["pruebas_habilitadas"])
        self.assertNotIn("carga", d.estado()["seguridad"])
        d.accion("armar", {});self.assertIn("ARM", d.serial.tx)
        d.serial.rx=b"ARM OK\n";d.tick(True);self.assertIn("PING", d.serial.tx)
        with self.assertRaises(AccionInvalida): d.accion("bomba", {})
        self.now+=3;d.tick(True)
        self.assertFalse(d.estado()["conectado"]);self.assertTrue(d.reset)
        self.assertEqual(d.estado()["act"], None);self.assertIn("STOP", d.serial.tx)
        d.cerrar();self.assertTrue(d.serial.closed)
    def test_telemetria_invalida(self):
        t=Telemetria(self.reloj)
        t.recibir("SENS:1,2,0,0,0")
        t.recibir("DOSIF MASS 1 nan 0 0 0")
        self.assertIsNone(t.estado()["ir"]);self.assertIsNone(t.estado()["masa"])
    def test_comandos_limitados(self):
        for invalido in ("RUN 4", "STOP\nARM", {}, None):
            with self.assertRaises(AccionInvalida): comandos(invalido, {})
        self.assertEqual(comandos("tornillo", dict(canal=1, sentido=-1, pasos=400, pps=200, spr=200)), ["DOSIF TESTSTEP 3 -1 400 200 200"])
        with self.assertRaises(AccionInvalida): comandos("tornillo", dict(canal=1, sentido=1, pasos=40000, pps=200, spr=200))
    def test_version_anterior_no_autoriza(self):
        d=MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx=b"READY UKUMARI_MEGA_V1_GIW\n"+frame().replace(b"UKUMARI_MEGA_V2_AGUA", b"UKUMARI_MEGA_V1_GIW")
        d.tick(False)
        self.assertFalse(d.estado()["conectado"])
        with self.assertRaises(AccionInvalida): d.accion("armar", {})
        d.cerrar()

    def test_pinout_o_proteccion_bloqueados(self):
        d=MegaAdmin("COM5", self.reloj, FakeSerial)
        d.serial.rx=b"READY UKUMARI_MEGA_V2_AGUA\n"+frame().replace(b"ACT:1", b"ACT:0")
        d.tick(False)
        with self.assertRaises(AccionInvalida): d.accion("armar", {})
        self.assertNotIn("ARM", d.serial.tx)
        d.cerrar()

class AdminHTTPTest(unittest.TestCase):
    def setUp(self):
        self.server=ServidorWeb(("127.0.0.1", 0))
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close);self.addCleanup(self.server.shutdown)
        self.url=f"http://127.0.0.1:{self.server.server_port}"
    def req(self, path, data=None, token=None, origin=None):
        headers={"Content-Type":"application/json"}
        if token: headers["Authorization"]="Bearer "+token
        if origin: headers["Origin"]=origin
        with urlopen(Request(self.url+path, None if data is None else json.dumps(data).encode(), headers)) as r:
            return json.load(r)
    def test_exclusion_y_autenticacion(self):
        with self.assertRaises(HTTPError): self.req("/api/admin/estado")
        with self.assertRaises(HTTPError): self.req("/api/admin/login", {"pin":"123"}, origin="http://otro")
        with self.assertRaises(HTTPError): self.req("/api/admin/login", {"pin":"incorrecto"})
        token=self.req("/api/admin/login", {"pin":"123"})["token"]
        with self.assertRaises(HTTPError): self.req("/api/accion", {"accion":"pedido", "sabor":"chocolate"})
        self.req("/api/admin/accion", {"accion":"armar"}, token)
        self.req("/api/admin/salir", {}, token)
        self.assertEqual(self.req("/api/estado")["paso"], "inicio")
        with self.assertRaises(HTTPError): self.req("/api/admin/estado", token=token)
