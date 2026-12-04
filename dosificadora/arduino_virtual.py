from collections import deque
from time import monotonic

from .conexion_serial import ConexionSerial
from .sistema_agua import SistemaAgua

PUERTO_VIRTUAL = "Arduino virtual"


class PuertoArduinoVirtual:
    """Doble del puerto serie basado en el protocolo visible desde Tkinter."""

    def __init__(self):
        self._entrada = bytearray()
        self._eventos = deque()
        self._retorno = True
        self._estacion = 5
        self._marcar_estacion(5)

    def _emitir(self, linea: str) -> None:
        self._entrada.extend((linea + "\n").encode())

    def _marcar_estacion(self, estacion: int) -> None:
        self._estacion = estacion
        self._emitir("SENS:" + ",".join(str(int(n == estacion)) for n in range(1, 6)))

    def _programar(self, cuando: float, mensaje: str, estacion: int | None = None) -> None:
        self._eventos.append((cuando, mensaje, estacion))

    @property
    def in_waiting(self) -> int:
        ahora = monotonic()
        while self._eventos and self._eventos[0][0] <= ahora:
            _, mensaje, estacion = self._eventos.popleft()
            if estacion is not None:
                self._marcar_estacion(estacion)
            self._emitir(mensaje)
        return len(self._entrada)

    def read(self, cantidad: int) -> bytes:
        datos = bytes(self._entrada[:cantidad])
        del self._entrada[:cantidad]
        return datos

    def write(self, datos: bytes) -> int:
        comando = datos.decode().strip()
        ahora = monotonic()
        if comando == "STOP":
            self._eventos.clear()
            self._emitir("Sistema detenido")
        elif comando in ("RETURN_ON", "RETURN_OFF"):
            self._retorno = comando == "RETURN_ON"
            self._emitir(comando)
        elif comando.startswith("SPEED ") or comando == "INVERT":
            self._emitir(comando)
        elif self._eventos:
            self._emitir("ERROR: operación en curso")
        elif comando in ("HOME", "REVERSE", "FORWARD"):
            destino = 1 if comando == "FORWARD" else 5
            self._programar(ahora + 0.5, f"LLEGADO A ESTACION {destino}", destino)
        elif comando == "PUMP":
            self._emitir("Bomba encendida")
            self._programar(ahora + SistemaAgua.DURACION_S, "Bomba apagada")
        elif comando in ("RUN 4", "RUN 3", "RUN 2"):
            self._pedido(ahora, int(comando[-1]))
        else:
            self._emitir("ERROR: comando desconocido")
        return len(datos)

    def _pedido(self, ahora: float, estacion: int) -> None:
        if self._estacion != 5:
            self._emitir("Buscando inicio")
            ahora += 0.5
        self._programar(ahora, "Bomba de agua encendida", 5)
        fin_agua = ahora + SistemaAgua.DURACION_S
        self._programar(fin_agua, "Bomba apagada")
        self._programar(fin_agua, "Avanzando de 5")
        self._programar(fin_agua + 0.5, f"LLEGADO A ESTACION {estacion}", estacion)
        self._programar(fin_agua + 1.0, "Continuando hacia Estacion 1")
        self._programar(fin_agua + 1.5, "LLEGADO A ESTACION 1", 1)
        if self._retorno:
            self._programar(fin_agua + 2.0, "Regresando a Estacion 5")
            self._programar(fin_agua + 2.5, "CICLO COMPLETADO", 5)
        else:
            self._programar(fin_agua + 2.0, "CICLO COMPLETADO")

    def close(self) -> None:
        self._eventos.clear()
        self._entrada.clear()


class ConexionArduinoVirtual(ConexionSerial):
    @staticmethod
    def listar_puertos() -> list[str]:
        return [PUERTO_VIRTUAL]

    @staticmethod
    def _abrir(puerto: str) -> PuertoArduinoVirtual:
        if puerto != PUERTO_VIRTUAL:
            raise OSError("Puerto virtual desconocido.")
        return PuertoArduinoVirtual()
