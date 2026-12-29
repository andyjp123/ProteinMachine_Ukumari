"""Terminal de puesta en marcha del firmware UKUMARI_MEGA_V2_AGUA.
No inicia ciclos, no calibra ni arma automáticamente.
"""
import argparse
import sys
import threading
import time

FIRMWARE = "READY UKUMARI_MEGA_V2_AGUA"


# Terminal de servicio: identifica el Mega, escucha telemetría y mantiene el heartbeat.
def main():
    parser = argparse.ArgumentParser(description="Terminal USB del nuevo firmware Mega UKUMARI")
    parser.add_argument("puerto", help="COM5 en Windows o /dev/ttyACM0 en Linux")
    parser.add_argument("--telemetria", action="store_true", help="Mostrar también SENS, SAFE, MASS y XCOUNT")
    args = parser.parse_args()
    try:
        import serial
    except ImportError:
        print("Instala las dependencias existentes: python -m pip install -r requirements.txt")
        return 1

    try:
        with serial.Serial(args.puerto, 115200, timeout=.1, write_timeout=.2) as ser:
            lock = threading.Lock()
            detener = threading.Event()
            fallo = threading.Event()
            identificado = threading.Event()

            # Serializa las escrituras para no mezclar los comandos de usuario con los PING.
            def enviar(linea):
                payload = (linea + "\n").encode("ascii")
                with lock:
                    if ser.write(payload) != len(payload):
                        raise OSError("Escritura serial incompleta")

            # Reconstruye mensajes por LF y detecta la identificación exacta del firmware.
            def recibir():
                entrada = bytearray()
                try:
                    while not detener.is_set():
                        entrada.extend(ser.read(ser.in_waiting or 1))
                        if len(entrada) > 16384:
                            raise OSError("Entrada serial desbordada")
                        while b"\n" in entrada:
                            linea, resto = entrada.split(b"\n", 1)
                            entrada[:] = resto
                            mensaje = linea.decode("utf-8", errors="replace").strip()
                            if mensaje == FIRMWARE:
                                identificado.set()
                            if mensaje and (args.telemetria or not mensaje.startswith(("SENS:", "SAFE:", "DOSIF MASS ", "DOSIF XCOUNT ", "PONG"))):
                                print(f"\n{mensaje}", flush=True)
                except (OSError, serial.SerialException) as exc:
                    print(f"\nConexión perdida: {exc}", file=sys.stderr)
                    fallo.set()
                    detener.set()

            lector = threading.Thread(target=recibir, daemon=True)
            lector.start()
            # El Mega puede reiniciarse al abrir el puerto.
            time.sleep(2)
            enviar("HELLO")
            if not identificado.wait(4):
                print("No se identificó el firmware unificado; no se enviarán comandos de control.")
                detener.set()
                lector.join(timeout=1)
                return 1

            # Mantiene viva la sesión serie hasta que se solicita el cierre o falla la comunicación.
            def pulso():
                try:
                    while not detener.is_set():
                        enviar("PING")
                        detener.wait(.5)
                except (OSError, serial.SerialException) as exc:
                    print(f"\nNo se pudo mantener el heartbeat: {exc}", file=sys.stderr)
                    fallo.set()
                    detener.set()

            latido = threading.Thread(target=pulso, daemon=True)
            latido.start()
            print("Conectado. No se arma automáticamente. Escribe STATUS, DOSIF RAW, STOP o salir.")
            print("El firmware requiere verificar pinout, pesos y protecciones fijas antes de ARM.")
            try:
                while not detener.is_set():
                    linea = input("MEGA> ").strip()
                    if linea.lower() in ("salir", "exit", "quit"):
                        break
                    if detener.is_set():
                        break
                    if linea:
                        try:
                            if len(linea.encode("ascii")) > 190:
                                print("Comando demasiado largo.")
                                continue
                            enviar(linea)
                        except UnicodeEncodeError:
                            print("Usa comandos ASCII.")
            except (KeyboardInterrupt, EOFError):
                pass
            finally:
                detener.set()
                # STOP se intenta aunque el heartbeat haya fallado. Si se perdió USB, manda el watchdog.
                try:
                    enviar("STOP")
                except (OSError, serial.SerialException):
                    print("No se pudo enviar STOP; comprueba la máquina físicamente.", file=sys.stderr)
                    fallo.set()
                latido.join(timeout=1)
                lector.join(timeout=1)
            return int(fallo.is_set())
    except (OSError, serial.SerialException) as exc:
        print(f"Error serial: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
