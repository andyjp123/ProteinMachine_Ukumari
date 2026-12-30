"""Servidor HTTP local, sin Flask; soporta demo, admin Mega V2 y Mega V2 unificado con Stripe."""
from io import BytesIO
import getpass
import json
import mimetypes
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, RLock, Thread, Timer
from urllib.parse import parse_qs, urlsplit

from ..pagos import StripeCheckout, clave_stripe
from ..temperatura import MonitorTemperatura
from .admin import MegaAdmin, SesionAdmin, VirtualAdmin
from .ciclo import AccionInvalida, CicloWeb
from .configuracion import ruta_virtual, ruta_mega

STATIC = Path(__file__).with_name("static")


# Renderizar la URL de Checkout; usar SVG si no es posible generar PNG.
def _generar_qr(url: str) -> tuple[bytes, str]:
    import qrcode

    qr = qrcode.QRCode(
        box_size=8,
        border=2,
        error_correction=qrcode.constants.ERROR_CORRECT_L,
    )
    qr.add_data(url)
    qr.make(fit=True)
    buf = BytesIO()
    try:
        img = qr.make_image(fill_color="black", back_color="white")
        img.save(buf, format="PNG")
        return buf.getvalue(), "image/png"
    except Exception:
        from qrcode.image.svg import SvgPathImage

        buf = BytesIO()
        img = qr.make_image(image_factory=SvgPathImage)
        img.save(buf)
        return buf.getvalue(), "image/svg+xml"


# Relaciona la API HTTP con el ciclo, la sesión administrativa y la temperatura.
class ServidorWeb(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        direccion,
        puerto_mega=None,
        pin="123",
        dispositivo=None,
        *,
        arduino_virtual=True,
        mega_unificado=False,
        monitor_temperatura=None,
    ):
        if (puerto_mega or mega_unificado) and direccion[0] != "127.0.0.1":
            raise ValueError("El modo Mega solo admite 127.0.0.1.")
        if mega_unificado and not (puerto_mega or dispositivo):
            raise ValueError("El modo unificado requiere un puerto Mega.")
        self.mega_unificado = bool(mega_unificado)
        self.real = bool(puerto_mega) and not self.mega_unificado
        self.lock = RLock()
        self.ciclo = None

        mega_disp = None
        if self.mega_unificado:
            from .ciclo_mega import CicloMega

            mega_disp = dispositivo or MegaAdmin(puerto_mega, config_path=ruta_mega())
            try:
                checkout = StripeCheckout(arduino_virtual=False)
                stripe_modo = "real" if clave_stripe().startswith(("sk_live_", "rk_live_")) else "prueba"
                self.ciclo = CicloMega(mega_disp, checkout, stripe_modo=stripe_modo)
            except Exception:
                mega_disp.cerrar()
                raise
        elif not self.real:
            if arduino_virtual:
                self.ciclo = CicloWeb()
            else:
                raise ValueError(
                    "En la versión V2 solo se admite --arduino-virtual o UkumariMega (--mega-admin / --mega-unificado)."
                )

        try:
            super().__init__(direccion, Manejador)
        except Exception:
            if self.ciclo:
                self.ciclo.cerrar()
            if mega_disp:
                mega_disp.cerrar()
            raise
        try:
            if self.mega_unificado:
                disp = mega_disp
            else:
                disp = dispositivo or (MegaAdmin(puerto_mega, config_path=ruta_mega()) if self.real else VirtualAdmin(config_path=ruta_virtual()))
            self.admin = SesionAdmin(disp, pin)
        except Exception:
            super().server_close()
            if self.ciclo:
                self.ciclo.cerrar()
            if mega_disp:
                mega_disp.cerrar()
            raise
        # La lectura del bus 1-Wire se realiza en un hilo independiente.
        # No entra en el lock de control del Mega ni en _avance().
        self.temperatura = monitor_temperatura if monitor_temperatura is not None else MonitorTemperatura(
            habilitado=self.real or self.mega_unificado)
        self.temperatura.iniciar()
        self._detenido = Event()
        self._hilo = Thread(target=self._avance, daemon=True)
        self._hilo.start()

    # Actualizar los dispositivos y la sesión de forma periódica.
    def _avance(self):
        while not self._detenido.wait(.1):
            with self.lock:
                if self.mega_unificado and not self.admin.token and self.ciclo.necesita_heartbeat():
                    tiene_act = self.admin.dispositivo.estado().get("act") is not None
                    self.admin.dispositivo.tick(tiene_act)
                else:
                    self.admin.tick()
                if self.ciclo:
                    self.ciclo.tick()

    # Detener el sondeo y cerrar los recursos antes de cerrar el servidor.
    def server_close(self):
        self._detenido.set()
        if hasattr(self, "_hilo"):
            self._hilo.join()
        if self.ciclo:
            self.ciclo.cerrar()
        if hasattr(self, "admin"):
            self.admin.dispositivo.cerrar()
        if hasattr(self, "temperatura"):
            self.temperatura.cerrar()
        super().server_close()


# Rutas del cliente web y de la API local.
class Manejador(BaseHTTPRequestHandler):
    def _respuesta(self, contenido, tipo, codigo=200):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(contenido)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(contenido)

    def _json(self, obj, codigo=200):
        self._respuesta(json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", codigo)

    # Extraer la credencial de sesión de la petición.
    def _token(self):
        return self.headers.get("Authorization", "").removeprefix("Bearer ")

    # Comprobar el origen de las solicitudes del navegador.
    def _origen(self):
        host = self.headers.get("Host", "")
        if (self.server.real or self.server.mega_unificado) and host not in (
            f"127.0.0.1:{self.server.server_port}",
            f"localhost:{self.server.server_port}",
        ):
            return False
        origen = self.headers.get("Origin")
        return not origen or (urlsplit(origen).scheme == "http" and urlsplit(origen).netloc == host)

    # Servir recursos, telemetría y el QR de un pedido.
    def do_GET(self):
        partes = urlsplit(self.path)
        ruta = partes.path
        if not self._origen():
            return self._json({"error": "Origen no permitido."}, 403)
        if ruta == "/api/admin/estado":
            with self.server.lock:
                if not self.server.admin.autenticar(self._token()):
                    return self._json({"error": "Sesión no válida."}, 401)
                estado = self.server.admin.dispositivo.estado()
            # estado() solo copia el snapshot; nunca lee un sensor desde HTTP.
            estado["temperaturas"] = self.server.temperatura.estado()
            return self._json(estado)
        if ruta == "/api/estado":
            with self.server.lock:
                if self.server.real or self.server.admin.token:
                    return self._json({"error": "Modo administrador activo."}, 409)
                return self._json(self.server.ciclo.estado())
        if ruta == "/api/qr":
            token = parse_qs(partes.query).get("token", [""])[0]
            with self.server.lock:
                if self.server.real or self.server.admin.token:
                    return self._json({"error": "Modo administrador activo."}, 409)
                if not hasattr(self.server.ciclo, "qr_url_para"):
                    return self._json({"error": "QR no disponible."}, 404)
                url = self.server.ciclo.qr_url_para(token)
            if not url:
                return self._json({"error": "QR no disponible."}, 404)
            try:
                contenido, tipo = _generar_qr(url)
            except Exception as error:
                print(f"[QR] No se pudo generar el QR: {error}", flush=True)
                return self._json({"error": "No se pudo generar el QR."}, 500)
            return self._respuesta(contenido, tipo)
        if ruta == "/abrir-pago":
            token = parse_qs(partes.query).get("token", [""])[0]
            with self.server.lock:
                if (
                    self.server.real
                    or self.server.admin.token
                    or not getattr(self.server.ciclo, "usar_stripe", False)
                    or getattr(self.server.ciclo, "stripe_modo", "") != "prueba"
                ):
                    return self._json({"error": "Ruta no disponible."}, 404)
                url = self.server.ciclo.qr_url_para(token)
            if not url:
                return self._json({"error": "Enlace de pago no disponible."}, 404)
            self.send_response(302)
            self.send_header("Location", url)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        if ruta == "/admin" or (ruta == "/" and self.server.real):
            archivo = STATIC / "admin.html"
        elif ruta == "/demo-pago":
            if self.server.real or getattr(self.server.ciclo, "usar_stripe", False):
                return self._json({"error": "Ruta no disponible."}, 404)
            archivo = STATIC / "pago.html"
        elif ruta == "/" and not self.server.real:
            archivo = STATIC / "index.html"
        elif ruta.startswith("/static/"):
            archivo = (STATIC / ruta.removeprefix("/static/")).resolve()
            if not archivo.is_relative_to(STATIC.resolve()):
                return self._json({"error": "Ruta no disponible."}, 404)
        else:
            return self._json({"error": "Ruta no disponible."}, 404)
        if not archivo.is_file():
            return self._json({"error": "Archivo no encontrado."}, 404)
        tipo = mimetypes.guess_type(archivo.name)[0] or "application/octet-stream"
        return self._respuesta(archivo.read_bytes(), tipo + ("; charset=utf-8" if tipo.startswith("text/") else ""))

    # Recibir acciones, validar las sesiones y coordinar el acceso al Mega.
    def do_POST(self):
        ruta = urlsplit(self.path).path
        if ruta not in ("/api/accion", "/api/admin/login", "/api/admin/accion", "/api/admin/salir"):
            return self._json({"error": "Ruta no disponible."}, 404)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "Se requiere JSON."}, 415)
        if not self._origen():
            return self._json({"error": "Origen no permitido."}, 403)
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= 4096:
                raise ValueError("Tamaño inválido.")
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict):
                raise ValueError("Solicitud inválida.")
            with self.server.lock:
                admin = self.server.admin
                if ruta == "/api/admin/login":
                    if self.server.ciclo and self.server.ciclo.estado()["paso"] != "inicio":
                        raise AccionInvalida("Termina el pedido antes de entrar al administrador.")
                    estado = {"token": admin.login(datos.get("pin"))}
                elif ruta.startswith("/api/admin/"):
                    if not admin.autenticar(self._token()):
                        return self._json({"error": "Sesión no válida."}, 401)
                    if ruta.endswith("/salir"):
                        admin.salir()
                        if self.server.mega_unificado:
                            admin.dispositivo.autorizado = False
                            admin.dispositivo.arm_pendiente = False
                            if not admin.dispositivo.fallo:
                                try:
                                    admin.dispositivo.enviar("STOP")
                                except (AccionInvalida, OSError, ValueError):
                                    pass
                        estado = {"ok": True}
                    else:
                        admin.dispositivo.accion(datos.get("accion"), datos)
                        estado = {"enviado": True}
                else:
                    if self.server.real or admin.token:
                        raise AccionInvalida("Modo administrador activo.")
                    estado = self.server.ciclo.ejecutar(datos.get("accion"), datos)
        except (ValueError, UnicodeDecodeError) as error:
            return self._json({"error": str(error)}, 409 if isinstance(error, AccionInvalida) else 400)
        return self._json(estado)

    def log_message(self, formato, *args):
        if self.command == "POST":
            super().log_message(formato, *args)


# Arrancar el servidor y, opcionalmente, abrir el navegador.
def main(
    host="127.0.0.1",
    port=8765,
    abrir=True,
    arduino_virtual=True,
    puerto_mega=None,
    mega_unificado=False,
):
    pin = os.getenv("UKUMARI_ADMIN_PIN", "").strip()
    if puerto_mega or mega_unificado:
        if host != "127.0.0.1":
            print("El modo Mega es exclusivamente local (127.0.0.1).")
            return 1
        if not pin:
            pin = getpass.getpass("Define el PIN de administrador para esta sesión: ").strip()
        if len(pin) < 4 or pin == "123":
            print("Define un PIN distinto del de demostración, de al menos 4 caracteres.")
            return 1
    try:
        servidor = ServidorWeb(
            (host, port),
            puerto_mega,
            pin or "123",
            arduino_virtual=arduino_virtual,
            mega_unificado=mega_unificado,
        )
    except (OSError, RuntimeError, ValueError, ImportError) as error:
        print(f"No se pudo iniciar el servidor web:\n{error}")
        return 1
    url = f"http://{host if host != '0.0.0.0' else '127.0.0.1'}:{servidor.server_port}"
    if mega_unificado:
        modo = "COBRO REAL" if servidor.ciclo.stripe_modo == "real" else "STRIPE MODO PRUEBA"
        print(
            f"UKUMARI | MEGA V2 UNIFICADO ({puerto_mega}) + {modo} + /admin REAL\n"
            f"Ventas: {url}\nAdministrador real: {url}/admin\nCtrl+C para cerrar.",
            flush=True,
        )
    elif puerto_mega:
        print(
            f"UKUMARI | ADMINISTRADOR MEGA V2 ({puerto_mega}) (sin pedidos ni cobros)\n"
            f"{url}\nAdministrador: {url}/admin\nCtrl+C para cerrar.",
            flush=True,
        )
    else:
        print(
            f"UKUMARI | MODO DEMOSTRACIÓN (sin hardware ni cobros)\n"
            f"{url}\nAdministrador: {url}/admin\nCtrl+C para cerrar.",
            flush=True,
        )
    if abrir:
        temporizador = Timer(.4, lambda: webbrowser.open(url))
        temporizador.daemon = True
        temporizador.start()
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        servidor.server_close()
    return 0
