"""Servidor HTTP local, sin Flask ni dependencia de conexión externa."""
import json
import mimetypes
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread, Timer
from urllib.parse import urlsplit

from .ciclo import AccionInvalida, CicloWeb

STATIC = Path(__file__).with_name("static")


class ServidorWeb(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, direccion):
        self.ciclo = CicloWeb()
        self._detenido = Event()
        super().__init__(direccion, Manejador)
        self._hilo = Thread(target=self._avance, daemon=True)
        self._hilo.start()

    def _avance(self):
        while not self._detenido.wait(.1):
            self.ciclo.tick()

    def server_close(self):
        self._detenido.set()
        if hasattr(self, "_hilo"):
            self._hilo.join()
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

    def do_GET(self):
        ruta = urlsplit(self.path).path
        if ruta == "/api/estado":
            return self._json(self.server.ciclo.estado())
        if ruta == "/" or ruta == "/demo-pago":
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
        if ruta != "/api/accion":
            return self._json({"error": "Ruta no disponible."}, 404)
        if self.headers.get_content_type() != "application/json":
            return self._json({"error": "Se requiere JSON."}, 415)
        # La demo no acepta solicitudes mutantes de otros orígenes web.
        origen = self.headers.get("Origin")
        if origen and urlsplit(origen).netloc != self.headers.get("Host"):
            return self._json({"error": "Origen no permitido."}, 403)
        try:
            largo = int(self.headers.get("Content-Length", "0"))
            if not 0 < largo <= 4096:
                raise ValueError("Tamaño inválido.")
            datos = json.loads(self.rfile.read(largo))
            if not isinstance(datos, dict):
                raise ValueError("Solicitud inválida.")
            estado = self.server.ciclo.ejecutar(datos.get("accion"), datos)
        except (ValueError, UnicodeDecodeError) as error:
            return self._json({"error": str(error)}, 409 if isinstance(error, AccionInvalida) else 400)
        return self._json(estado)

    def log_message(self, formato, *args):
        # El sondeo de estado no llena la consola del operador.
        if self.command == "POST":
            super().log_message(formato, *args)


def main(host="127.0.0.1", port=8765, abrir=True):
    try:
        servidor = ServidorWeb((host, port))
    except OSError as error:
        print(f"No se pudo iniciar el servidor local: {error}. Prueba otro --port.")
        return 1
    url = f"http://{host if host != '0.0.0.0' else '127.0.0.1'}:{servidor.server_port}"
    print(f"UKUMARI | MODO DEMOSTRACIÓN (sin hardware ni cobros)\n{url}\nCtrl+C para cerrar.")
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
