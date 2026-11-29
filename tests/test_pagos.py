import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dosificadora.interfaz_tk import BandaDualApp
from dosificadora.pagos import EstadoPago, OperacionPago, PRODUCTOS, StripeCheckout, clave_stripe


class PagosTest(unittest.TestCase):
    def test_clave_del_almacen_y_prioridad_de_la_variable_de_entorno(self):
        keyring = Mock()
        keyring.get_password.return_value = "rk_test_local"
        modulos = {"keyring": keyring, "dosificadora.stripe_local": None}
        with patch.dict("sys.modules", modulos), patch.dict("os.environ", {}, clear=True):
            self.assertEqual(clave_stripe(), "rk_test_local")
            keyring.get_password.assert_called_once_with("UKUMARI", "Stripe")
            keyring.get_password.reset_mock()
            with patch.dict("os.environ", {"UKUMARI_STRIPE_SECRET_KEY": "sk_test_entorno"}):
                self.assertEqual(clave_stripe(), "sk_test_entorno")
            keyring.get_password.assert_not_called()

    def test_checkout_carga_la_clave_del_archivo_local(self):
        stripe = Mock()
        keyring = Mock()
        modulos = {
            "stripe": stripe,
            "keyring": keyring,
            "dosificadora.stripe_local": SimpleNamespace(STRIPE_SECRET_KEY=" sk_test_archivo "),
        }
        with patch.dict("sys.modules", modulos), patch.dict("os.environ", {}, clear=True):
            StripeCheckout(arduino_virtual=True)
            self.assertEqual(stripe.StripeClient.call_args.args[0], "sk_test_archivo")
            keyring.get_password.assert_not_called()
            with patch.dict("os.environ", {"UKUMARI_STRIPE_SECRET_KEY": "sk_test_entorno"}):
                StripeCheckout(arduino_virtual=True)
                self.assertEqual(stripe.StripeClient.call_args.args[0], "sk_test_entorno")

    def test_urls_de_github_pages_y_variable_de_entorno(self):
        with patch.dict("os.environ", {}, clear=True):
            self.assertEqual(StripeCheckout._url("UKUMARI_STRIPE_SUCCESS_URL"),
                             "https://andyjp123.github.io/ProteinMachine_Ukumari/pago-exitoso.html")
            self.assertEqual(StripeCheckout._url("UKUMARI_STRIPE_CANCEL_URL"),
                             "https://andyjp123.github.io/ProteinMachine_Ukumari/pago-cancelado.html")
            with patch.dict("os.environ", {"UKUMARI_STRIPE_SUCCESS_URL": "https://example.com/exito"}):
                self.assertEqual(StripeCheckout._url("UKUMARI_STRIPE_SUCCESS_URL"),
                                 "https://example.com/exito")

    def test_checkout_usa_los_precios_de_las_estaciones(self):
        checkout = StripeCheckout.__new__(StripeCheckout)
        checkout._sesiones = Mock()
        checkout._success_url = "https://example.com/exito"
        checkout._cancel_url = "https://example.com/cancelado"
        for estacion, centavos in ((4, 350), (3, 400), (2, 450)):
            checkout.crear(PRODUCTOS[estacion])
            solicitud = checkout._sesiones.create.call_args.args[0]
            self.assertEqual(solicitud["mode"], "payment")
            self.assertEqual(solicitud["allowed_payment_method_types"], ["card"])
            self.assertNotIn("payment_method_types", solicitud)
            precio = solicitud["line_items"][0]["price_data"]
            self.assertEqual((precio["currency"], precio["unit_amount"]), ("usd", centavos))

    def test_confirma_solo_pago_con_importe_correcto(self):
        checkout = StripeCheckout.__new__(StripeCheckout)
        checkout._sesiones = Mock()
        sesion = checkout._sesiones.retrieve.return_value
        sesion.status, sesion.payment_status = "complete", "unpaid"
        producto = PRODUCTOS[3]
        self.assertIs(checkout.consultar("sesion", producto), EstadoPago.PENDIENTE)

        sesion.payment_status, sesion.currency, sesion.amount_total = "paid", "usd", 350
        self.assertIs(checkout.consultar("sesion", producto), EstadoPago.INCIERTO)
        sesion.amount_total = 400
        self.assertIs(checkout.consultar("sesion", producto), EstadoPago.PAGADO)

    def test_cancelar_durante_apertura_cierra_sesion_sin_mostrar_qr(self):
        checkout = Mock()
        checkout.crear.return_value = ("sesion", "https://checkout.stripe.com/prueba")
        checkout.cerrar.return_value = EstadoPago.CERRADO
        operacion = OperacionPago(checkout, PRODUCTOS[2])
        operacion.cancelar()
        operacion._ejecutar()
        checkout.cerrar.assert_called_once_with("sesion", PRODUCTOS[2])
        checkout.consultar.assert_not_called()
        self.assertEqual(operacion.mensajes.get_nowait(), ("fin", ("sesion", EstadoPago.CERRADO)))
        self.assertTrue(operacion.mensajes.empty())

    def test_error_400_muestra_parametro_y_referencia_sin_el_mensaje_de_stripe(self):
        error = RuntimeError("Contenido de la respuesta: sk_test_secreto")
        error.http_status = 400
        error.code = "url_invalid"
        error.param = "success_url"
        error.request_id = "req_Ejemplo123"
        checkout = Mock()
        checkout.crear.side_effect = error
        operacion = OperacionPago(checkout, PRODUCTOS[4])
        operacion._ejecutar()

        evento, valor = operacion.mensajes.get_nowait()
        self.assertEqual(evento, "fin")
        self.assertEqual(valor[:2], ("", EstadoPago.ERROR))
        self.assertTrue(operacion.mensajes.empty())

        panel = Mock()
        with patch("dosificadora.interfaz_tk.messagebox.showwarning") as advertir:
            BandaDualApp.finalizar_pago(panel, 4, *valor, cancelado=False)
        mensaje = advertir.call_args.args[1]
        for texto in ("HTTP 400", "url_invalid", "success_url", "req_Ejemplo123", "UKUMARI_STRIPE_SUCCESS_URL"):
            self.assertIn(texto, mensaje)
        self.assertNotIn("sk_test_secreto", mensaje)
        self.assertNotIn("sk_test_secreto", panel.write_terminal.call_args.args[0])
        panel.iniciar_pedido.assert_not_called()

    def test_pago_que_coincide_con_cancelacion_no_envia_run(self):
        checkout = StripeCheckout.__new__(StripeCheckout)
        checkout._sesiones = Mock()
        checkout._stripe_error = RuntimeError
        checkout._sesiones.expire.side_effect = RuntimeError("La sesión ya se completó")
        checkout._sesiones.retrieve.return_value = SimpleNamespace(
            payment_status="paid", currency="usd", amount_total=450,
        )
        estado = checkout.cerrar("sesion", PRODUCTOS[2])
        self.assertIs(estado, EstadoPago.PAGADO)

        panel = Mock()
        panel.cerrando = False
        with patch("dosificadora.interfaz_tk.messagebox.showwarning") as advertir:
            BandaDualApp.finalizar_pago(panel, 2, "sesion", estado, cancelado=True)
        panel.iniciar_pedido.assert_not_called()
        advertir.assert_called_once()
