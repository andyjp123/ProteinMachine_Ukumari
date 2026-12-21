import json
import unittest
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest.mock import patch

from dosificadora.web.ciclo import CicloWeb, AccionInvalida
from dosificadora.web.servidor import ServidorWeb


class CicloWebTest(unittest.TestCase):
    def setUp(self):
        self.reloj = patch("dosificadora.arduino_virtual.monotonic", return_value=0).start()
        self.addCleanup(patch.stopall)
        self.ciclo = CicloWeb(reloj=lambda: self.reloj.return_value)
        self.addCleanup(self.ciclo.cerrar)

    def accion(self, accion, **datos):
        return self.ciclo.ejecutar(accion, datos)

    def avanzar(self, segundos):
        self.reloj.return_value = segundos
        return self.ciclo.estado()

    def pagar(self, sabor="chocolate", leche=True):
        pedido = self.accion("pedido", sabor=sabor, leche=leche)
        self.accion("pagar", token=pedido["pedido"]["token"])
        return pedido

    def iniciar(self):
        self.pagar()
        self.accion("puerta", cerrada=False)
        self.accion("vaso", presente=True)
        return self.accion("puerta", cerrada=True)

    def test_flujo_completo(self):
        inicio = self.iniciar()
        self.assertEqual(inicio["paso"], "preparando")
        self.assertEqual(inicio["etapa"], "liquido")
        self.assertEqual(self.avanzar(6.4)["etapa"], "hacia_polvo")
        self.assertEqual(self.avanzar(8)["etapa"], "polvo")
        self.assertEqual(self.avanzar(11)["etapa"], "hacia_entrega")
        self.assertEqual(self.avanzar(14)["etapa"], "entrega")
        fin = self.avanzar(18)
        self.assertEqual(fin["paso"], "recoger")
        self.assertEqual(fin["avance"], 100)
        self.assertEqual(fin["estacion"], 1)
        with self.assertRaises(AccionInvalida):
            self.accion("vaso", presente=False)
        self.accion("puerta", cerrada=False)
        self.accion("vaso", presente=False)
        self.assertEqual(self.accion("puerta", cerrada=True)["paso"], "retorno")
        self.assertEqual(self.avanzar(23)["paso"], "inicio")
        self.assertEqual(self.ciclo.estado()["estacion"], 5)

    def test_interbloqueos_y_pago(self):
        p = self.accion("pedido", sabor="vainilla", leche=False)
        with self.assertRaises(AccionInvalida):
            self.accion("pagar", token="no-valido")
        with self.assertRaises(AccionInvalida):
            self.accion("puerta", cerrada=False)
        self.assertEqual(self.accion("pagar", token=p["pedido"]["token"])["paso"], "vaso")
        self.assertEqual(self.accion("pagar", token=p["pedido"]["token"])["paso"], "vaso")
        with self.assertRaises(AccionInvalida):
            self.accion("vaso", presente=True)
        self.accion("puerta", cerrada=False)
        self.assertEqual(self.accion("puerta", cerrada=True)["paso"], "vaso")
        self.accion("puerta", cerrada=False)
        self.accion("vaso", presente=True)
        self.assertEqual(self.ciclo.estado()["paso"], "vaso")
        self.accion("vaso", presente=False)
        self.assertEqual(self.accion("puerta", cerrada=True)["paso"], "vaso")

    def test_puerta_abierta_detiene_ciclo(self):
        self.iniciar()
        self.avanzar(2)
        estado = self.accion("puerta", cerrada=False)
        self.assertEqual(estado["paso"], "error")
        self.assertEqual(self.avanzar(60)["paso"], "error")
        self.assertEqual(self.accion("reiniciar")["paso"], "inicio")

    def test_perdida_de_vaso_detiene_ciclo(self):
        self.iniciar()
        self.assertEqual(self.accion("vaso", presente=False)["paso"], "error")

    def test_vainilla_y_cancelacion(self):
        p = self.accion("pedido", sabor="vainilla", leche=False)
        self.assertEqual(p["pedido"]["estacion"], 3)
        token = p["pedido"]["token"]
        self.accion("cancelar")
        with self.assertRaises(AccionInvalida):
            self.accion("pagar", token=token)
        self.pagar("vainilla", False)
        self.accion("puerta", cerrada=False)
        self.accion("vaso", presente=True)
        self.accion("puerta", cerrada=True)
        self.assertEqual(self.avanzar(9)["estacion"], 3)
        self.assertEqual(self.avanzar(19)["paso"], "recoger")


class ServidorWebTest(unittest.TestCase):
    def setUp(self):
        self.server = ServidorWeb(("127.0.0.1", 0))
        self.hilo = Thread(target=self.server.serve_forever, daemon=True)
        self.hilo.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = "http://127.0.0.1:" + str(self.server.server_port)

    def get(self, path):
        with urlopen(self.url + path) as r:
            return r.read()

    def post(self, accion, **data):
        req = Request(self.url + "/api/accion", json.dumps(dict(data, accion=accion)).encode(), {"Content-Type": "application/json"})
        with urlopen(req) as r:
            return json.load(r)

    def test_archivos_y_pago(self):
        for path in ("/", "/static/app.js", "/static/estilo.css", "/static/qr.js", "/static/assets/chocolate.webp", "/demo-pago"):
            self.assertTrue(self.get(path))
        self.assertEqual(json.loads(self.get("/api/estado"))["paso"], "inicio")
        p = self.post("pedido", sabor="chocolate", leche=True)
        self.assertEqual(self.post("pagar", token=p["pedido"]["token"])["paso"], "vaso")
        with self.assertRaises(HTTPError):
            self.post("cancelar")

if __name__ == "__main__":
    unittest.main()
