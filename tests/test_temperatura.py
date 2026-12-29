# Pruebas del monitor 1-Wire con directorios y lecturas controlados.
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

from dosificadora.temperatura import (MonitorTemperatura, convertir_w1_slave,
                                      guardar_asignacion, cargar_ids, bus_de_sensor)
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

    def sensor(self, rom, miligrados, crc=True, bus=None):
        # Simula /sys/bus/w1/devices: cada ROM enlaza a su master real.
        bus = bus or ("w1_bus_master2" if rom == ID1 else "w1_bus_master1")
        carpeta = self.root / bus / rom
        carpeta.mkdir(parents=True, exist_ok=True)
        enlace = self.root / rom
        if enlace.is_symlink():
            enlace.unlink()
        enlace.symlink_to(carpeta, target_is_directory=True)
        (carpeta / "w1_slave").write_text(respuesta(miligrados, crc))

    def monitor(self, **kwargs):
        return MonitorTemperatura(directorio=self.root, ids=kwargs.pop("ids", (ID1, ID2)),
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
        (self.root / ID1).unlink()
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
        sin_bus = MonitorTemperatura(directorio=self.root / "no-existe", ids=(ID1, ID2))
        sin_bus.actualizar()
        self.assertEqual(sin_bus.estado()["sensores"][0]["estado"], "sin_bus")

    def test_sin_asignar_no_confunde_los_canales(self):
        self.sensor(ID2, 19000)
        monitor = self.monitor(ids=(None, None))
        monitor.actualizar()
        self.assertEqual([d["estado"] for d in monitor.estado()["sensores"]],
                         ["sin_asignar", "sin_asignar"])

    def test_asignacion_persistente_y_master_invertido(self):
        self.sensor(ID1, 22500)
        self.sensor(ID2, 33000)
        config = self.root / "config.json"
        with patch("dosificadora.temperatura.archivo_configuracion", return_value=config), \
                patch.dict("os.environ", {"UKUMARI_TEMP_SENSOR_1": "", "UKUMARI_TEMP_SENSOR_2": ""}):
            self.assertEqual(guardar_asignacion(ID1, ID2, self.root), config)
            self.assertEqual(cargar_ids(), (ID1, ID2))
            self.sensor(ID1, 22500, bus="w1_bus_master1")
            self.sensor(ID2, 33000, bus="w1_bus_master2")
            monitor = MonitorTemperatura(directorio=self.root)
            monitor.actualizar()
            datos = monitor.estado()["sensores"]
            self.assertEqual([d["gpio"] for d in datos], [4, 17])
            self.assertEqual([d["temperatura_c"] for d in datos], [22.5, 33])
            self.assertEqual([d["bus"] for d in datos], ["w1_bus_master1", "w1_bus_master2"])
            (self.root / ID1).unlink()
            reinicio = MonitorTemperatura(directorio=self.root)
            reinicio.actualizar()
            self.assertEqual(reinicio.estado()["sensores"][0]["estado"], "desconectado")
            self.assertEqual(reinicio.estado()["sensores"][1]["temperatura_c"], 33)

    def test_bus_compartido_se_rechaza(self):
        self.sensor(ID1, 20000, bus="w1_bus_master1")
        self.sensor(ID2, 22000, bus="w1_bus_master1")
        with self.assertRaisesRegex(ValueError, "mismo bus"):
            guardar_asignacion(ID1, ID2, self.root)
        monitor = self.monitor()
        monitor.actualizar()
        self.assertEqual([d["estado"] for d in monitor.estado()["sensores"]],
                         ["bus_compartido", "bus_compartido"])
        self.assertEqual([d["temperatura_c"] for d in monitor.estado()["sensores"]],
                         [None, None])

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
            for rom, master, valor in ((ID1, "w1_bus_master1", 22500),
                                        (ID2, "w1_bus_master2", 31500)):
                real = root / master / rom
                real.mkdir(parents=True)
                (root / rom).symlink_to(real, target_is_directory=True)
                (real / "w1_slave").write_text(respuesta(valor))
            path = root / ID1 / "w1_slave"
            bloqueado, liberar = Event(), Event()
            real_read = Path.read_text

            def read(p, *args, **kwargs):
                if p == path:
                    bloqueado.set()
                    liberar.wait(15)
                return real_read(p, *args, **kwargs)

            monitor = MonitorTemperatura(directorio=root, ids=(ID1, ID2))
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
                    # El canal IO17 tiene que seguir actualizándose aunque IO4
                    # esté bloqueado dentro del kernel.
                    limite = monotonic() + 2
                    while monotonic() < limite:
                        datos = req("/api/admin/estado", token=token)
                        if datos["temperaturas"]["sensores"][1]["temperatura_c"] == 31.5:
                            break
                        sleep(.05)
                    else:
                        self.fail("El otro bus también se bloqueó")
                    nuevo = root / ID2 / "nuevo"
                    nuevo.write_text(respuesta(32000))
                    nuevo.replace(root / ID2 / "w1_slave")
                    inicio = monotonic()
                    while monotonic() - inicio < 3.3:
                        datos = req("/api/admin/estado", token=token)
                        self.assertIn("temperaturas", datos)
                        self.assertIsNone(datos["temperaturas"]["sensores"][0]["temperatura_c"])
                        sleep(.25)
                    self.assertEqual(server.admin.token, token)
                    self.assertEqual(datos["temperaturas"]["sensores"][1]["temperatura_c"], 32.0)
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
