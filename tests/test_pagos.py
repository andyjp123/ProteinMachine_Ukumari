import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from dosificadora.interfaz_tk import BandaDualApp
from dosificadora.pagos import EstadoPago, OperacionPago, PRODUCTOS, StripeCheckout


class PagosTest(unittest.TestCase):
    def test_checkout_usa_los_precios_de_las_estaciones(self):
        checkout = StripeCheckout.__new__(StripeCheckout)
        checkout._sesiones = Mock()
        checkout._success_url = "https://example.com/exito"
        checkout._cancel_url = "https://example.com/cancelado"
        for estacion, centavos in ((4, 350), (3, 400), (2, 450)):
            checkout.crear(PRODUCTOS[estacion])
            solicitud = checkout._sesiones.create.call_args.args[0]
            self.assertEqual(solicitud["mode"], "payment")
            self.assertEqual(solicitud["payment_method_types"], ["card"])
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
