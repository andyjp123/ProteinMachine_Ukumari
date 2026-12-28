"""Pruebas sin Raspberry Pi: sysfs temporal y servidor web local."""
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event, Thread
from time import monotonic, sleep
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from dosificadora.temperatura import MonitorTemperatura, convertir_w1_slave
from dosificadora.web.servidor import ServidorWeb

ID1 = "28-000000000001"
ID2 = "28-000000000002"


def respuesta(miligrados, crc=True):
    return ("10 20 30 40 50 60 70 80 90 : crc=90 " +
            ("YES" if crc else "NO") +
            f"\n10 20 30 40 50 60 70 80 90 t={miligrados}\n")


class TemperaturaTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = 0

    def sensor(self, rom, miligrados, crc=True):
        carpeta = self.root / rom
        carpeta.mkdir(exist_ok=True)
        (carpeta / "w1_slave").write_text(respuesta(miligrados, crc))

    def monitor(self, **kwargs):
        return MonitorTemperatura(directorio=self.root, ids=kwargs.pop("ids", ("", "")),
                                  reloj=lambda: self.now, **kwargs)

    def test_conversion_crc_rango(self):
        self.assertEqual(convertir_w1_slave(respuesta(23750)), 23.75)
        self.assertEqual(convertir_w1_slave(respuesta(-625)), -.625)
        self.assertEqual(convertir_w1_slave(respuesta(0)), 0)
        for texto in (respuesta(24000, False), respuesta(-127000),
                      respuesta(125001), "YES\nsin temperatura", ""):
            with self.subTest(texto=texto):
                with self.assertRaises(ValueError):
                    convertir_w1_slave(texto)

    def test_deteccion_dos_y_desconexion_sin_reasignar(self):
        self.sensor(ID2, 32500)
        self.sensor(ID1, 20000)
        monitor = self.monitor()
        monitor.actualizar()
        datos = monitor.estado()["sensores"]
        self.assertEqual([d["id"] for d in datos], [ID1, ID2])
        self.assertEqual([d["temperatura_c"] for d in datos], [20, 32.5])
        (self.root / ID1 / "w1_slave").unlink()
        (self.root / ID1).rmdir()
        monitor.actualizar()
        datos = monitor.estado()["sensores"]
        self.assertEqual(datos[0]["id"], ID1)
        self.assertEqual(datos[0]["estado"], "desconectado")
        self.assertIsNone(datos[0]["temperatura_c"])
        self.assertEqual(datos[1]["temperatura_c"], 32.5)
        self.sensor(ID1, 21000)
        monitor.actualizar()
        self.assertEqual(monitor.estado()["sensores"][0]["temperatura_c"], 21)

    def test_ids_explicitos_y_un_sensor(self):
        self.sensor(ID2, 19000)
        monitor = self.monitor(ids=(ID1, ID2))
        monitor.actualizar()
        datos = monitor.estado()["sensores"]
        self.assertEqual(datos[0]["estado"], "desconectado")
        self.assertEqual(datos[1]["temperatura_c"], 19)

    def test_caducidad_crc_y_bus_ausente(self):
        self.sensor(ID1, 24000)
        monitor = self.monitor()
        monitor.actualizar()
        self.now += 6.1
        dato = monitor.estado()["sensores"][0]
        self.assertEqual(dato["estado"], "sin_actualizar")
        self.assertIsNone(dato["temperatura_c"])
        self.sensor(ID1, 23000, False)
        monitor.actualizar()
        dato = monitor.estado()["sensores"][0]
        self.assertEqual(dato["estado"], "error_CRC")
        self.assertIsNone(dato["temperatura_c"])
        sin_bus = MonitorTemperatura(directorio=self.root / "no-existe", ids=("", ""))
        sin_bus.actualizar()
        self.assertEqual(sin_bus.estado()["sensores"][0]["estado"], "sin_bus")

    def test_demo_y_configuracion_invalida(self):
        self.sensor(ID1, 20000)
        demo = self.monitor(habilitado=False)
        demo.iniciar()
        demo.actualizar()
        self.assertEqual(demo.estado()["origen"], "deshabilitado")
        self.assertIsNone(demo.estado()["sensores"][0]["temperatura_c"])
        for ids in (("invalido", ""), (ID1, ID1)):
            monitor = self.monitor(ids=ids)
            monitor.actualizar()
            self.assertEqual(monitor.estado()["sensores"][0]["estado"], "error_configuracion")
        # No debe ejecutar código de lectura en el modo demostración.
        demo.cerrar()


class TemperaturaHTTPTest(unittest.TestCase):
    def test_bus_bloqueado_no_interrumpe_sondeo(self):
        # Incluso una conversión que dure más de tres segundos no puede
        # bloquear el servidor ni invalidar la sesión del administrador.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / ID1 / "w1_slave"
            path.parent.mkdir()
            path.write_text(respuesta(22500))
            bloqueado, liberar = Event(), Event()
            real_read = Path.read_text

            def read(p, *args, **kwargs):
                if p == path:
                    bloqueado.set()
                    liberar.wait(15)
                return real_read(p, *args, **kwargs)

            monitor = MonitorTemperatura(directorio=root, ids=(ID1, ""))
            with patch.object(Path, "read_text", read):
                server = ServidorWeb(("127.0.0.1", 0), monitor_temperatura=monitor)
                hilo = Thread(target=server.serve_forever, daemon=True)
                hilo.start()
                base = f"http://127.0.0.1:{server.server_port}"
                try:
                    self.assertTrue(bloqueado.wait(2))
                    def req(ruta, data=None, token=None):
                        h = {"Content-Type": "application/json"}
                        if token:
                            h["Authorization"] = "Bearer " + token
                        peticion = Request(base + ruta,
                                           None if data is None else json.dumps(data).encode(), h)
                        with urlopen(peticion, timeout=1) as r:
                            return json.load(r)
                    with self.assertRaises(HTTPError) as error:
                        req("/api/admin/estado")
                    self.assertEqual(error.exception.code, 401)
                    token = req("/api/admin/login", {"pin": "123"})["token"]
                    inicio = monotonic()
                    while monotonic() - inicio < 3.3:
                        datos = req("/api/admin/estado", token=token)
                        self.assertIn("temperaturas", datos)
                        self.assertIsNone(datos["temperaturas"]["sensores"][0]["temperatura_c"])
                        sleep(.25)
                    self.assertEqual(server.admin.token, token)
                    liberar.set()
                    limite = monotonic() + 2
                    while monotonic() < limite:
                        datos = req("/api/admin/estado", token=token)
                        if datos["temperaturas"]["sensores"][0]["temperatura_c"] == 22.5:
                            break
                        sleep(.1)
                    else:
                        self.fail("La lectura no apareció al desbloquear el bus")
                    self.assertEqual(server.admin.token, token)
                finally:
                    liberar.set()
                    server.shutdown()
                    server.server_close()


if __name__ == "__main__":
    unittest.main()
