import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Panel de la dosificadora UKUMARI")
    parser.add_argument(
        "--arduino-virtual", action="store_true",
        help="Emular el puerto y el protocolo Arduino desde el panel",
    )
    parser.add_argument("--gui", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--web", action="store_true", help="Abrir la nueva interfaz web de demostración")
    parser.add_argument("--host", default="127.0.0.1", help="Dirección del servidor web (solo demo)")
    parser.add_argument("--port", type=int, default=8765, help="Puerto del servidor web")
    parser.add_argument("--sin-navegador", action="store_true", help="No abrir automáticamente el navegador web")
    parser.add_argument("--mega-admin", metavar="PUERTO", help="Administrador web local del Mega real (COM5 o /dev/ttyACM0)")
    args = parser.parse_args()
    if args.mega_admin and (not args.web or args.arduino_virtual):
        parser.error("--mega-admin requiere --web y no admite --arduino-virtual")

    if args.web:
        from .web.servidor import main as abrir_web
        return abrir_web(host=args.host, port=args.port, abrir=not args.sin_navegador, puerto_mega=args.mega_admin)

    try:
        from .interfaz_tk import main as abrir_panel

        abrir_panel(arduino_virtual=args.arduino_virtual)
    except ImportError:
        print("El panel requiere Tkinter y las dependencias de requirements.txt.", file=sys.stderr)
        return 1
    return 0
