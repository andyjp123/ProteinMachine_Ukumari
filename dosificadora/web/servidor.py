"""Servidor HTTP local, sin Flask ni dependencia de conexión externa."""
import json
import mimetypes
import os
import getpass
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread, Timer, RLock
from urllib.parse import urlsplit

from .ciclo import AccionInvalida, CicloWeb
from .admin import MegaAdmin, VirtualAdmin, SesionAdmin

STATIC = Path(__file__).with_name("static")


class ServidorWeb(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, direccion, puerto_mega=None, pin="123", dispositivo=None):
        if puerto_mega and direccion[0] != "127.0.0.1":
            raise ValueError("El banco Mega solo admite 127.0.0.1.")
        self.real = bool(puerto_mega)
        self.lock = RLock()
        self.ciclo = None if self.real else CicloWeb()
        super().__init__(direccion, Manejador)
        try:
            dispositivo = dispositivo or (MegaAdmin(puerto_mega) if self.real else VirtualAdmin())
            self.admin = SesionAdmin(dispositivo, pin)
        except Exception:
            super().server_close()
            if self.ciclo:
                self.ciclo.cerrar()
            raise
        self._detenido = Event()
        self._hilo = Thread(target=self._avance, daemon=True)
        self._hilo.start()

    def _avance(self):
        while not self._detenido.wait(.1):
            with self.lock:
                if self.ciclo:
                    self.ciclo.tick()
                self.admin.tick()

    def server_close(self):
        self._detenido.set()
        if hasattr(self, "_hilo"):
            self._hilo.join()
        self.admin.dispositivo.cerrar()
        if self.ciclo:
            self.ciclo.cerrar()
        super().server_close()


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

    def _token(self):
        return self.headers.get("Authorization", "").removeprefix("Bearer ")

    def _origen(self):
        # En modo real no se acepta DNS rebinding ni origen foráneo.
        host = self.headers.get("Host", "")
        if self.server.real and host not in (f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"):
            return False
        origen = self.headers.get("Origin")
        return not origen or (urlsplit(origen).scheme == "http" and urlsplit(origen).netloc == host)

    def do_GET(self):
        ruta = urlsplit(self.path).path
        if not self._origen():
            return self._json({"error": "Origen no permitido."}, 403)
        if ruta == "/api/admin/estado":
            with self.server.lock:
                if not self.server.admin.autenticar(self._token()):
                    return self._json({"error": "Sesión no válida."}, 401)
                estado = self.server.admin.dispositivo.estado()
            return self._json(estado)
        if ruta == "/api/estado":
            with self.server.lock:
                if self.server.real or self.server.admin.token:
                    return self._json({"error": "Modo administrador activo."}, 409)
                return self._json(self.server.ciclo.estado())
        if ruta == "/admin" or (ruta == "/" and self.server.real):
            archivo = STATIC / "admin.html"
        elif (ruta == "/" or ruta == "/demo-pago") and not self.server.real:
            archivo = STATIC / ("index.html" if ruta == "/" else "pago.html")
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

    def do_POST(self):
        ruta = urlsplit(self.path).path
        if ruta not in ("/api/accion", "/api/admin/login", "/api/admin/accion", "/api/admin/salir"):
            return self._json({"error": "Ruta no disponible."}, 404)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "Se requiere JSON."}, 415)
        # La demo no acepta solicitudes mutantes de otros orígenes web.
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
                        raise AccionInvalida("Termina el pedido de demostración antes de entrar al administrador.")
                    estado = {"token": admin.login(datos.get("pin"))}
                elif ruta.startswith("/api/admin/"):
                    if not admin.autenticar(self._token()):
                        return self._json({"error": "Sesión no válida."}, 401)
                    if ruta.endswith("/salir"):
                        admin.salir()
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
        # El sondeo de estado no llena la consola del operador.
        if self.command == "POST":
            super().log_message(formato, *args)


def main(host="127.0.0.1", port=8765, abrir=True, puerto_mega=None):
    pin = os.getenv("UKUMARI_ADMIN_PIN", "").strip()
    if puerto_mega:
        if host != "127.0.0.1":
            print("El modo Mega es exclusivamente local (127.0.0.1).")
            return 1
        if not pin:
            pin = getpass.getpass("Define el PIN de administrador para esta sesión: ").strip()
        if len(pin) < 4 or pin == "123":
            print("Define un PIN distinto del de demostración, de al menos 4 caracteres.")
            return 1
    try:
        servidor = ServidorWeb((host, port), puerto_mega, pin or "123")
    except (OSError, ValueError, ImportError) as error:
        print(f"No se pudo iniciar el servidor local: {error}. Prueba otro --port.")
        return 1
    url = f"http://{host if host != '0.0.0.0' else '127.0.0.1'}:{servidor.server_port}"
    modo = "ADMINISTRADOR MEGA (sin pedidos ni cobros)" if puerto_mega else "MODO DEMOSTRACIÓN (sin hardware ni cobros)"
    print(f"UKUMARI | {modo}\n{url}\nAdministrador: {url}/admin\nCtrl+C para cerrar.")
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
