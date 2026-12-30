# Pruebas de estructura y comportamiento de los controles táctiles.
"""Pruebas opcionales del panel táctil contra el servidor virtual real.

Requieren Playwright para Python y Chromium (del sistema o de Playwright).
No conectan Arduino ni realizan pagos.
"""
import re
import shutil
import unittest
from threading import Thread

from dosificadora.web.admin import VirtualAdmin
from dosificadora.web.servidor import ServidorWeb

try:
    from playwright.sync_api import Error, expect, sync_playwright
except ImportError:
    sync_playwright = None


class RecordingAdmin(VirtualAdmin):
    def __init__(self):
        super().__init__()
        self.actions = []

    def accion(self, accion, datos):
        self.actions.append((accion, dict(datos)))
        return super().accion(accion, datos)


@unittest.skipUnless(sync_playwright, "Playwright no instalado (pruebas táctiles opcionales)")
class AdminTouchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        executable = shutil.which("chromium") or shutil.which("chromium-browser")
        options = {"headless": True, "args": ["--no-sandbox"]}
        if executable:
            options["executable_path"] = executable
        try:
            cls.browser = cls.pw.chromium.launch(**options)
        except Error:
            # Algunas instalaciones tienen un lanzador del sistema sin binario.
            options.pop("executable_path", None)
            try:
                cls.browser = cls.pw.chromium.launch(**options)
            except Error:
                raise unittest.SkipTest("Chromium no disponible (instala Chromium o playwright install chromium)")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.device = RecordingAdmin()
        self.server = ServidorWeb(("127.0.0.1", 0), dispositivo=self.device)
        thread = Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.context = self.browser.new_context(
            viewport={"width": 800, "height": 480}, has_touch=True
        )
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(f"http://127.0.0.1:{self.server.server_port}/admin")
        for key in "123":
            self.page.locator(f'[data-pin-key="{key}"]').tap()
        expect(self.page.locator("#pin")).to_have_value("123")
        expect(self.page.locator("#pin")).to_have_attribute("type", "password")
        self.page.locator("#loginSubmit").tap()
        expect(self.page.locator("#dashboard")).to_be_visible()
        expect(self.page.locator("#connection")).to_contain_text("Arduino virtual")
        self.page.locator("#sim_vaso").tap()
        self.page.locator('[data-tab="pesaje"]').tap()
        expect(self.page.locator('[data-action="calibrar"]')).to_be_enabled()

    def edit(self, field, keys):
        self.page.locator("#" + field).tap()
        expect(self.page.locator("#numberPanel")).to_be_visible()
        for key in keys:
            self.page.locator(f'[data-number-key="{key}"]').tap()
        self.page.locator("#numberAccept").tap()
        expect(self.page.locator("#numberPanel")).to_be_hidden()

    def test_confirmaciones_no_bloquean_y_tara(self):
        self.edit("factor", ["clear", "2", "2", "4", "decimal", "5"])
        expect(self.page.locator("#factor")).to_have_value("224.5")
        self.assertEqual(self.device.factor, 224)
        before = self.server.admin.token
        self.page.locator('[data-action="calibrar"]').tap()
        expect(self.page.locator("#confirmPanel")).to_be_visible()
        expect(self.page.locator("#confirmDetail")).to_contain_text("224.5")
        # Más de tres veces el timeout del servidor: no puede haber STOP ni logout.
        self.page.wait_for_timeout(10500)
        self.assertEqual(self.server.admin.token, before)
        self.assertFalse(any(a == "calibrar" for a, _ in self.device.actions))
        self.page.locator("#confirmAccept").tap()
        expect(self.page.locator("#tare")).to_have_text("Pendiente")
        self.assertEqual(self.device.factor, 224.5)
        self.page.locator("#tareBtn").tap()
        self.page.wait_for_timeout(3500)
        self.assertEqual(self.server.admin.token, before)
        self.page.locator("#confirmAccept").tap()
        expect(self.page.locator("#tare")).to_have_text("Realizada")
        expect(self.page.locator("#mass")).to_have_text("0.00")
        self.assertEqual([a for a, _ in self.device.actions].count("calibrar"), 1)
        self.assertEqual([a for a, _ in self.device.actions].count("tara"), 1)
        self.assertFalse(self.errors)

    def test_teclados_y_cancelar_sin_orden(self):
        self.edit("factor", ["clear", "2", "2", "4", "decimal", "5", "sign"])
        expect(self.page.locator("#factor")).to_have_value("-224.5")
        self.page.locator('[data-action="calibrar"]').tap()
        self.page.locator("#confirmCancel").tap()
        expect(self.page.locator("#confirmPanel")).to_be_hidden()
        self.page.locator('[data-tab="transporte"]').tap()
        self.page.locator("#speed").tap()
        expect(self.page.locator('[data-number-key="sign"]')).to_be_disabled()
        expect(self.page.locator('[data-number-key="decimal"]')).to_be_disabled()
        for key in ["clear", "9", "9", "9"]:
            self.page.locator(f'[data-number-key="{key}"]').tap()
        self.page.locator("#numberAccept").tap()
        expect(self.page.locator("#numberError")).to_contain_text("1 a 255")
        self.page.locator("#numberCancel").tap()
        expect(self.page.locator("#speed")).to_have_value("135")
        self.edit("speed", ["clear", "2", "0", "0", "back", "5"])
        expect(self.page.locator("#speed")).to_have_value("205")
        self.assertEqual(self.device.pwm, 135)
        self.assertFalse(any(a in ("calibrar", "velocidad") for a, _ in self.device.actions))
        self.assertFalse(self.errors)

    def test_pestanas_perfil_dosis_y_recuperacion(self):
        self.page.locator('[data-tab="dosificacion"]').tap()
        expect(self.page.locator("#doseCut")).to_be_visible()
        expect(self.page.locator("#speed")).to_be_hidden()
        self.edit("doseCut", ["clear", "2", "2"])
        self.edit("doseLimit", ["clear", "3"])
        self.edit("doseTail", ["clear", "1"])
        self.page.locator('[data-action="guardar_perfil"]').tap()
        expect(self.page.locator("#confirmPanel")).to_be_visible()
        self.page.locator("#confirmAccept").tap()
        expect(self.page.locator("#profileSaved")).to_contain_text("corte 22 g")
        self.assertEqual(self.device.perfiles_dosis[0]["corte_g"], 22)
        self.page.locator("#channel").select_option("1")
        expect(self.page.locator("#profileSaved")).to_contain_text("SIN CALIBRAR")
        self.page.locator("#channel").select_option("0")
        expect(self.page.locator("#doseCut")).to_have_value("22")
        self.assertFalse(self.errors)

    def test_banco_experimental_y_exportacion(self):
        self.page.locator('[data-tab="dosificacion"]').tap()
        self.page.locator("#sim_ir5").tap()
        self.page.locator("#sim_ir4").tap()
        self.page.locator("#sim_vaso").tap()
        self.page.locator("#expMode").select_option("2")
        self.edit("expTarget", ["clear", "1", "6"])
        self.edit("expPrime", ["clear", "0"])
        self.page.locator("#armBtn").tap()
        self.page.locator("#confirmAccept").tap()
        btn = self.page.locator('[data-action="experimentar"]')
        expect(btn).to_be_enabled()
        btn.tap()
        expect(self.page.locator("#confirmPanel")).to_be_visible()
        self.page.locator("#confirmAccept").tap()
        expect(self.page.locator("#expTitle")).to_contain_text("Dentro de tolerancia",timeout=12000)
        expect(self.page.locator("#expFinal")).to_have_text("16.000 g")
        expect(self.page.locator("#expDownload")).to_have_attribute("href",re.compile("^data:text/csv"))
        expect(self.page.locator("#expHistory")).to_contain_text("Dentro de tolerancia")
        self.assertEqual(self.device.perfiles_dosis[0]["modo_dosis"],0)
        self.assertFalse(self.errors)

    def test_stop_visible_y_caducidad_real(self):
        self.page.locator("#armBtn").tap()
        expect(self.page.locator("#confirmPanel")).to_be_visible()
        self.page.locator("#stop").tap()
        expect(self.page.locator("#confirmPanel")).to_be_hidden()
        self.assertFalse(any(a == "armar" for a, _ in self.device.actions))
        self.page.locator("#armBtn").tap()
        self.page.locator("#confirmAccept").tap()
        expect(self.page.locator("#armed")).to_have_text("ARMADO · Reposo")
        self.assertTrue(self.device.e["armado"])
        # Interrumpimos las consultas de verdad: el servidor debe mantener el
        # límite original de 3 s y desarmar el dispositivo, aunque la UI exista.
        self.page.route("**/api/admin/estado", lambda route: route.abort())
        self.page.wait_for_timeout(3800)
        self.assertIsNone(self.server.admin.token)
        self.assertFalse(self.device.e["armado"])
        self.page.unroute("**/api/admin/estado")
        expect(self.page.locator("#login")).to_be_visible(timeout=5000)
        self.assertGreaterEqual([a for a, _ in self.device.actions].count("stop"), 2)
        self.assertFalse(self.errors)


if __name__ == "__main__":
    unittest.main()
