import argparse
import sys


# Selecciona entre Tkinter, simulación web y conexión al Mega.
def main() -> int:
    # Opciones de arranque y selección explícita del modo de conexión.
    parser = argparse.ArgumentParser(description="Panel de la dosificadora UKUMARI")
    parser.add_argument(
        "--arduino-virtual", action="store_true",
        help="Emular el puerto y el protocolo Arduino desde el panel",
    )
    parser.add_argument("--gui", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--web", action="store_true", help="Abrir la interfaz web")
    parser.add_argument("--host", default="127.0.0.1", help="Dirección del servidor web")
    parser.add_argument("--port", type=int, default=8765, help="Puerto del servidor web")
    parser.add_argument("--sin-navegador", action="store_true", help="No abrir automáticamente el navegador web")
    parser.add_argument("--mega-admin", metavar="PUERTO", help="Administrador web local del Mega V2 real (COM5 o /dev/ttyACM0)")
    parser.add_argument("--mega-unificado", metavar="PUERTO", help="Ventas + Stripe QR + /admin real sobre UkumariMega V2")
    args = parser.parse_args()
    # Los modos físicos y la simulación son mutuamente excluyentes.
    if args.mega_admin and args.mega_unificado:
        parser.error("Usa solo uno: --mega-admin o --mega-unificado")
    if (args.mega_admin or args.mega_unificado) and (not args.web or args.arduino_virtual):
        parser.error("--mega-admin/--mega-unificado requieren --web y no admiten --arduino-virtual")
    if args.web and not (args.arduino_virtual or args.mega_admin or args.mega_unificado):
        parser.error("En la versión V2, --web requiere --arduino-virtual, --mega-admin PUERTO o --mega-unificado PUERTO.")

    # El servidor web es una alternativa al panel original.
    if args.web:
        from .web.servidor import main as abrir_web
        return abrir_web(
            host=args.host,
            port=args.port,
            abrir=not args.sin_navegador,
            arduino_virtual=args.arduino_virtual,
            puerto_mega=args.mega_admin or args.mega_unificado,
            mega_unificado=bool(args.mega_unificado),
        )

    # Mantener el arranque de la interfaz clásica Tkinter.
    try:
        from .interfaz_tk import main as abrir_panel

        abrir_panel(arduino_virtual=args.arduino_virtual)
    except ImportError:
        print("El panel requiere Tkinter y las dependencias de requirements.txt.", file=sys.stderr)
        return 1
    return 0
