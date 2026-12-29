from dataclasses import dataclass
from enum import Enum
from os import getenv
from queue import SimpleQueue
from re import fullmatch
from threading import Event, Thread
from time import monotonic
from urllib.parse import urlparse


URLS_STRIPE = {
    "UKUMARI_STRIPE_SUCCESS_URL": "https://andyjp123.github.io/ProteinMachine_Ukumari/pago-exitoso.html",
    "UKUMARI_STRIPE_CANCEL_URL": "https://andyjp123.github.io/ProteinMachine_Ukumari/pago-cancelado.html",
}


# Busca la clave según la configuración existente, sin incluirla en el repositorio.
def clave_stripe() -> str:
    clave = getenv("UKUMARI_STRIPE_SECRET_KEY", "").strip()
    if clave:
        return clave

    try:
        from .stripe_local import STRIPE_SECRET_KEY
    except ModuleNotFoundError as error:
        if error.name != f"{__package__}.stripe_local":
            raise
    else:
        clave = STRIPE_SECRET_KEY.strip()
        if clave:
            return clave

    try:
        import keyring
    except ImportError:
        return ""
    try:
        return (keyring.get_password("UKUMARI", "Stripe") or "").strip()
    except keyring.errors.KeyringError:
        return ""


# Representa un producto asociado a una estación y su importe en centavos.
@dataclass(frozen=True)
class Producto:
    nombre: str
    centavos: int

    @property
    def precio(self) -> str:
        return f"${self.centavos / 100:.2f}"


PRODUCTOS = {
    4: Producto("Batido Chocolate (Estación 4)", 350),
    3: Producto("Batido Vainilla (Estación 3)", 400),
    2: Producto("Batido Fresa (Estación 2)", 450),
}


# Estados que distinguen la confirmación, cancelación y otros resultados del cobro.
class EstadoPago(Enum):
    PENDIENTE = "pendiente"
    PAGADO = "pagado"
    CERRADO = "cerrado"
    INCIERTO = "incierto"
    ERROR = "error"


# Prepara el diagnóstico del error de Checkout para la interfaz.
def detalle_error_checkout(error: Exception) -> str:
    # Solo mostramos metadatos de diagnóstico, nunca el mensaje ni el cuerpo de la API.
    estado = getattr(error, "http_status", None)
    parametro = getattr(error, "param", None)
    codigo = getattr(error, "code", None)
    referencia = getattr(error, "request_id", None)
    detalles = []

    if type(estado) is int and 100 <= estado <= 599:
        detalles.append(f"HTTP {estado}")
    if isinstance(codigo, str) and fullmatch(r"[a-z][a-z0-9_]{0,79}", codigo):
        detalles.append(f"Código: {codigo}")
    if isinstance(parametro, str) and fullmatch(r"[a-z0-9_\[\].]{1,120}", parametro):
        detalles.append(f"Parámetro: {parametro}")
    if isinstance(referencia, str) and fullmatch(r"req_[A-Za-z0-9]{1,64}", referencia):
        detalles.append(f"Busca {referencia} en Stripe → Workbench → Logs.")

    variable = {
        "success_url": "UKUMARI_STRIPE_SUCCESS_URL",
        "cancel_url": "UKUMARI_STRIPE_CANCEL_URL",
    }.get(parametro if isinstance(parametro, str) else None)
    if variable:
        detalles.append(f"Revisa la URL HTTPS configurada en {variable}.")
    elif estado == 401:
        detalles.append("Verifica que la clave de Stripe esté vigente.")
    elif estado == 403:
        detalles.append("Verifica los permisos de la clave para crear sesiones de Checkout.")
    return "\n".join(detalles)


# Encapsula la creación, consulta y cierre de sesiones de Stripe del panel original.
class StripeCheckout:
    def __init__(self, *, arduino_virtual: bool=False):
        import stripe

        clave = clave_stripe()
        if not clave:
            raise ValueError("Configura la clave en dosificadora/stripe_local.py o en el almacén de credenciales.")
        prefijos = ("sk_test_", "rk_test_") if arduino_virtual else (
            "sk_test_", "rk_test_", "sk_live_", "rk_live_",
        )
        if not clave.startswith(prefijos):
            raise ValueError("Revisa la clave de Stripe. El Arduino virtual solo admite claves de prueba.")

        self._success_url = self._url("UKUMARI_STRIPE_SUCCESS_URL")
        self._cancel_url = self._url("UKUMARI_STRIPE_CANCEL_URL")
        cliente = stripe.StripeClient(
            clave,
            stripe_version="2026-09-30.endive",
            http_client=stripe.RequestsClient(timeout=8),
            max_network_retries=1,
        )
        self._sesiones = cliente.v1.checkout.sessions
        self._stripe_error = stripe.StripeError

    @staticmethod
    def _url(variable: str) -> str:
        url = getenv(variable, URLS_STRIPE[variable]).strip()
        partes = urlparse(url)
        if partes.scheme != "https" or not partes.hostname:
            raise ValueError(f"Configura {variable} con una URL HTTPS.")
        return url

    # Crea la sesión Checkout del producto y devuelve el identificador y enlace de pago.
    def crear(self, producto: Producto) -> tuple[str, str]:
        sesion = self._sesiones.create({
            "mode": "payment",
            "allowed_payment_method_types": ["card"],
            "line_items": [{
                "price_data": {
                    "currency": "usd",
                    "product_data": {"name": producto.nombre},
                    "unit_amount": producto.centavos,
                },
                "quantity": 1,
            }],
            "success_url": self._success_url,
            "cancel_url": self._cancel_url,
        })
        return sesion.id, sesion.url

    # Comprueba el estado de la sesión y la correspondencia con el producto solicitado.
    def consultar(self, sesion_id: str, producto: Producto) -> EstadoPago:
        sesion = self._sesiones.retrieve(sesion_id)
        if sesion.payment_status == "paid":
            if sesion.currency == "usd" and sesion.amount_total == producto.centavos:
                return EstadoPago.PAGADO
            return EstadoPago.INCIERTO
        if sesion.status == "expired":
            return EstadoPago.CERRADO
        return EstadoPago.PENDIENTE

    # Intenta finalizar una sesión de pago que ya no debe permanecer abierta.
    def cerrar(self, sesion_id: str, producto: Producto) -> EstadoPago:
        try:
            self._sesiones.expire(sesion_id)
        except self._stripe_error:
            # El cliente puede haber pagado justo antes de la expiración.
            estado = self.consultar(sesion_id, producto)
            return EstadoPago.INCIERTO if estado is EstadoPago.PENDIENTE else estado
        return EstadoPago.CERRADO


# Ejecuta la consulta del pago en segundo plano para mantener fluida la interfaz.
class OperacionPago:
    """Mantiene una sesión de Checkout. Tkinter recibe resultados por una cola."""

    def __init__(self, checkout: StripeCheckout, producto: Producto):
        self.checkout = checkout
        self.producto = producto
        self.mensajes: SimpleQueue[tuple[str, object]] = SimpleQueue()
        self.cancelado = Event()

    def iniciar(self) -> None:
        Thread(target=self._ejecutar, daemon=True).start()

    def cancelar(self) -> None:
        self.cancelado.set()

    # Gestiona el seguimiento del estado de Checkout y la petición de cancelación.
    def _ejecutar(self) -> None:
        try:
            sesion_id, url = self.checkout.crear(self.producto)
        except Exception as error:
            self.mensajes.put(("fin", ("", EstadoPago.ERROR, detalle_error_checkout(error))))
            return

        if url and not self.cancelado.is_set():
            self.mensajes.put(("qr", url))

        estado = EstadoPago.PENDIENTE
        limite = monotonic() + 180
        while url and monotonic() < limite and not self.cancelado.wait(2):
            try:
                estado = self.checkout.consultar(sesion_id, self.producto)
            except Exception:
                continue
            if estado is not EstadoPago.PENDIENTE:
                break

        if estado is EstadoPago.PENDIENTE:
            try:
                estado = self.checkout.cerrar(sesion_id, self.producto)
            except Exception:
                estado = EstadoPago.INCIERTO
        self.mensajes.put(("fin", (sesion_id, estado)))
