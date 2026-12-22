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

    def pagar(self, sabor="chocolate"):
        pedido = self.accion("pedido", sabor=sabor)
        self.accion("pagar", token=pedido["pedido"]["token"])
        return pedido

    def iniciar(self):
        self.pagar()
        return self.accion("vaso", presente=True)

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
        self.assertEqual(self.accion("vaso", presente=False)["paso"], "retorno")
        self.assertEqual(self.avanzar(23)["paso"], "inicio")
        self.assertEqual(self.ciclo.estado()["estacion"], 5)

    def test_pago_y_ausencia_de_opcion_de_leche_o_puerta(self):
        with self.assertRaises(AccionInvalida):
            self.accion("pedido", sabor="chocolate", leche=True)
        p = self.accion("pedido", sabor="vainilla")
        self.assertEqual(p["pedido"]["base"], "agua")
        self.assertNotIn("leche", p["pedido"])
        self.assertNotIn("puerta_cerrada", p)
        with self.assertRaises(AccionInvalida):
            self.accion("pagar", token="no-valido")
        with self.assertRaises(AccionInvalida):
            self.accion("vaso", presente=True)
        self.assertEqual(self.accion("pagar", token=p["pedido"]["token"])["paso"], "vaso")
        with self.assertRaises(AccionInvalida):
            self.accion("puerta", cerrada=False)
        self.assertEqual(self.accion("vaso", presente=True)["paso"], "preparando")

    def test_perdida_de_vaso_detiene_ciclo(self):
        self.iniciar()
        self.assertEqual(self.accion("vaso", presente=False)["paso"], "error")

    def test_fresa_estacion_dos_y_retorno(self):
        p = self.pagar("fresa")
        self.assertEqual(p["pedido"]["estacion"], 2)
        self.assertEqual(p["pedido"]["centavos"], 450)
        self.accion("vaso", presente=True)
        self.assertEqual(self.avanzar(10)["estacion"], 2)
        self.assertEqual(self.avanzar(20)["paso"], "recoger")
        self.assertEqual(self.accion("vaso", presente=False)["paso"], "retorno")
        self.assertEqual(self.avanzar(26)["paso"], "inicio")

    def test_vainilla_y_cancelacion(self):
        p = self.accion("pedido", sabor="vainilla")
        self.assertEqual(p["pedido"]["estacion"], 3)
        token = p["pedido"]["token"]
        self.accion("cancelar")
        with self.assertRaises(AccionInvalida):
            self.accion("pagar", token=token)
        self.pagar("vainilla")
        self.accion("vaso", presente=True)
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
        for path in ("/", "/static/app.js", "/static/estilo.css", "/static/qr.js", "/static/assets/chocolate.webp", "/static/assets/strawberry.webp", "/demo-pago"):
            self.assertTrue(self.get(path))
        self.assertEqual(json.loads(self.get("/api/estado"))["paso"], "inicio")
        p = self.post("pedido", sabor="fresa")
        self.assertEqual(self.post("pagar", token=p["pedido"]["token"])["paso"], "vaso")
        with self.assertRaises(HTTPError):
            self.post("cancelar")

if __name__ == "__main__":
    unittest.main()
