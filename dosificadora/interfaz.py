import argparse
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description="Panel de la dosificadora UKUMARI")
    parser.add_argument(
        "--arduino-virtual", action="store_true",
        help="Emular el puerto y el protocolo Arduino desde el panel",
    )
    parser.add_argument("--gui", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    try:
        from .interfaz_tk import main as abrir_panel

        abrir_panel(arduino_virtual=args.arduino_virtual)
    except ImportError:
        print("El panel requiere Tkinter y las dependencias de requirements.txt.", file=sys.stderr)
        return 1
    return 0
