from enum import Enum, auto
from time import monotonic

from .conexion_serial import ConexionSerial
from .sistema_agua import SistemaAgua
from .dosificacion_virtual import DosificacionVirtual

PUERTO_VIRTUAL = "Arduino virtual"
PAUSA_ESTACION_MS = 3000
LIMITE_MOVIMIENTO_MS = 15000
RAMPA_PWM_MS = 12
TELEMETRIA_MS = 250
PWM_INICIAL = 135
# Distancia entre estaciones recorrida en 0,5 s a PWM 135.
VIAJE_ESTACION_MS = 500


# Estados del transporte simulado, equivalentes al protocolo del firmware original.
class EstadoProceso(Enum):
    IDLE = auto()
    HOMING = auto()
    BOMBEO = auto()
    HACIA_PROTEINA = auto()
    PAUSA_PROTEINA = auto()
    HACIA_ENTREGA = auto()
    PAUSA_ENTREGA = auto()
    RETORNO = auto()
    MANUAL = auto()


# Emula un puerto serie de Arduino sin hardware; genera eventos de sensores, bomba y transporte.
class PuertoArduinoVirtual:
    """Emula el firmware de la carpeta firmware/arduino_control por puerto serie."""

    def __init__(self):
        self._entrada = bytearray()
        self._comando = bytearray()
        self._ahora = round(monotonic() * 1000)
        self._ultimo_telemetria = self._ahora
        self._estado = EstadoProceso.IDLE
        self._inicio_estado = self._ahora
        self._posicion = 5.0
        self._seleccion = None
        self._destino = None
        self._direccion = 0
        self._pwm_objetivo = PWM_INICIAL
        self._pwm = 0
        self._ultima_rampa = self._ahora
        self._bomba_manual = None
        self._retorno = True
        self._invertido = True
        self.dosificacion = DosificacionVirtual(lambda linea: self._emitir("DOSIF " + linea), self._ahora)
        self._emitir("LISTO: Sistema listo. Coloca el objeto en Estacion 5 y elige 4, 3 o 2.")
        self._telemetria()

    def _emitir(self, linea: str) -> None:
        self._entrada.extend((linea + "\n").encode("utf-8"))

    def _sensor(self, estacion: int) -> bool:
        return abs(self._posicion - estacion) <= 0.04

    # Publica los cinco sensores IR en el formato serie esperado por la interfaz.
    def _telemetria(self) -> None:
        self._emitir("SENS:" + ",".join(str(int(self._sensor(n))) for n in range(1, 6)))
        self._ultimo_telemetria = self._ahora

    def _cambiar_estado(self, estado: EstadoProceso) -> None:
        self._estado = estado
        self._inicio_estado = self._ahora

    def _detener_motor(self) -> None:
        self._direccion = 0
        self._destino = None
        self._pwm = 0

    def _cancelar_bomba(self) -> None:
        if self._bomba_manual is not None or self._estado is EstadoProceso.BOMBEO:
            self._emitir("Bomba apagada.")
        self._bomba_manual = None

    def _detener(self) -> None:
        self._bomba_manual = None
        self._detener_motor()
        self._seleccion = None
        self._cambiar_estado(EstadoProceso.IDLE)
        self._emitir("Sistema detenido manualmente (Motor y Bomba OFF)")

    # Reserva el movimiento hacia una estación y configura la dirección del carro virtual.
    def _mover(self, estado: EstadoProceso, destino: int, direccion: int) -> None:
        self._cambiar_estado(estado)
        self._destino = destino
        # El cableado virtual está calibrado tras el INVERT inicial del panel.
        self._direccion = -direccion if self._invertido else direccion
        self._pwm = 0
        self._ultima_rampa = self._ahora

    def _bombear(self, mensaje: str) -> None:
        self._detener_motor()
        self._cambiar_estado(EstadoProceso.BOMBEO)
        self._emitir(mensaje)

    def _inicio(self, estacion: int | None=None) -> None:
        self._cancelar_bomba()
        self._seleccion = estacion
        if self._sensor(5):
            self._detener_motor()
            if estacion is None:
                self._cambiar_estado(EstadoProceso.IDLE)
                self._emitir("LISTO: Objeto ya esta en Estacion 5")
            else:
                self._bombear("Iniciando en Estacion 5: Bomba de agua encendida (6.4s)...")
        else:
            self._mover(EstadoProceso.HOMING, 5, 1)
            self._emitir("Buscando inicio en Estacion 5..." if estacion is None
                         else "Moviendo primero al inicio (Estacion 5)...")

    def _manual(self, destino: int) -> None:
        self._cancelar_bomba()
        self._seleccion = None
        if self._sensor(destino):
            self._detener_motor()
            self._cambiar_estado(EstadoProceso.IDLE)
            self._emitir(f"LISTO: Objeto ya esta en Estacion {destino}")
        else:
            self._mover(EstadoProceso.MANUAL, destino, -1 if destino == 1 else 1)
            self._emitir("Manual: Avanzando hacia 1" if destino == 1
                         else "Manual: Regresando hacia 5")

    # Aplica la transición del ciclo correspondiente a la estación alcanzada.
    def _llegada(self) -> None:
        estado = self._estado
        estacion = self._destino
        self._detener_motor()
        self._telemetria()
        if estado is EstadoProceso.HOMING and self._seleccion is not None:
            self._bombear("En Estacion 5: Bomba de agua encendida (6.4s)...")
        elif estado is EstadoProceso.HACIA_PROTEINA:
            self._cambiar_estado(EstadoProceso.PAUSA_PROTEINA)
            self._emitir(f"LLEGADO A ESTACION {estacion} (Pausa 3s)...")
        elif estado is EstadoProceso.HACIA_ENTREGA:
            self._cambiar_estado(EstadoProceso.PAUSA_ENTREGA)
            self._emitir("LLEGADO A ESTACION 1 (Fin - Pausa 3s)...")
        else:
            self._seleccion = None
            self._cambiar_estado(EstadoProceso.IDLE)
            if estado is EstadoProceso.RETORNO:
                self._emitir("CICLO COMPLETADO - DE REGRESO EN ESTACION 5")
            else:
                self._emitir(f"LISTO: Objeto en Estacion {estacion}")

    # Actualiza la posición y la rampa de velocidad según el tiempo transcurrido.
    def _avanzar_motor(self) -> None:
        if self._ahora - self._inicio_estado >= LIMITE_MOVIMIENTO_MS:
            self._detener()
            self._emitir("ERROR: Tiempo agotado durante el movimiento")
            return
        if self._ahora - self._ultima_rampa >= RAMPA_PWM_MS:
            self._ultima_rampa = self._ahora
            if self._pwm < self._pwm_objetivo:
                self._pwm += 1
            elif self._pwm > self._pwm_objetivo:
                self._pwm -= 1
        self._posicion += self._direccion * self._pwm / (PWM_INICIAL * VIAJE_ESTACION_MS)
        self._posicion = min(5.0, max(1.0, self._posicion))
        if self._sensor(self._destino):
            self._posicion = float(self._destino)
            self._llegada()

    def _paso(self) -> None:
        tiempo_estado = self._ahora - self._inicio_estado
        if self._direccion:
            self._avanzar_motor()
        elif self._estado is EstadoProceso.BOMBEO and tiempo_estado >= SistemaAgua.DURACION_MS:
            self._mover(EstadoProceso.HACIA_PROTEINA, self._seleccion, -1)
            self._emitir(f"Bomba apagada. Avanzando de 5 -> Estacion {self._seleccion}")
        elif self._estado is EstadoProceso.PAUSA_PROTEINA and tiempo_estado >= PAUSA_ESTACION_MS:
            self._mover(EstadoProceso.HACIA_ENTREGA, 1, -1)
            self._emitir("Continuando hacia Estacion 1 (Fin)...")
        elif self._estado is EstadoProceso.PAUSA_ENTREGA and tiempo_estado >= PAUSA_ESTACION_MS:
            if self._retorno:
                self._mover(EstadoProceso.RETORNO, 5, 1)
                self._emitir("Regresando a Estacion 5...")
            else:
                self._seleccion = None
                self._cambiar_estado(EstadoProceso.IDLE)
                self._emitir("PROCESO FINALIZADO EN ESTACION 1")
        if self._bomba_manual is not None and self._ahora >= self._bomba_manual:
            self._bomba_manual = None
            self._emitir("Bomba apagada (prueba manual finalizada).")

    # Avanza la simulación hasta el instante actual antes de atender una lectura o escritura.
    def _actualizar(self) -> None:
        limite = round(monotonic() * 1000)
        while self._ahora < limite:
            if self._estado is EstadoProceso.IDLE and self._bomba_manual is None:
                self._ahora = limite
                break
            self._ahora += 1
            self._paso()
            if self._ahora - self._ultimo_telemetria >= TELEMETRIA_MS:
                self._telemetria()
        if self._ahora - self._ultimo_telemetria >= TELEMETRIA_MS:
            self._telemetria()
        self.dosificacion.avanzar(limite)

    @property
    def in_waiting(self) -> int:
        self._actualizar()
        return len(self._entrada)

    def read(self, cantidad: int) -> bytes:
        datos = bytes(self._entrada[:cantidad])
        del self._entrada[:cantidad]
        return datos

    # Interpreta comandos de transporte y delega DOSIF a la planta de dosificación simulada.
    def _procesar(self, comando: str) -> None:
        ocupado = self._estado is not EstadoProceso.IDLE or self._bomba_manual is not None
        if comando.startswith("DOSIF "):
            self.dosificacion.comando(comando.removeprefix("DOSIF "), self._ahora, ocupado)
            return
        if comando == "STOP":
            self._detener()
            self.dosificacion.detener()
        elif self.dosificacion.ocupado and (comando in ("HOME", "FORWARD", "REVERSE", "PUMP") or comando.startswith("RUN ")):
            self._emitir("OCUPADO: Dosificacion activa.")
        elif comando in ("RETURN_ON", "RETURN_OFF"):
            self._retorno = comando == "RETURN_ON"
            valor = "ACTIVADO" if self._retorno else "DESACTIVADO"
            self._emitir(f"Retorno automatico a Estacion 5: {valor}")
        elif comando.startswith("SPEED "):
            try:
                pwm = int(comando[6:])
            except ValueError:
                pwm = 0
            self._pwm_objetivo = min(255, max(0, pwm))
            self._emitir(f"PWM objetivo: {self._pwm_objetivo}")
        elif comando == "INVERT":
            self._invertido = not self._invertido
            self._emitir(f"Sentido de motor invertido: {'SI' if self._invertido else 'NO'}")
        elif comando == "HOME":
            self._inicio()
        elif comando in ("FORWARD", "REVERSE"):
            self._manual(1 if comando == "FORWARD" else 5)
        elif comando == "PUMP" or comando.startswith("RUN "):
            if ocupado:
                self._emitir("OCUPADO: Espera a que termine la operacion.")
            elif comando == "PUMP":
                self._bomba_manual = self._ahora + SistemaAgua.DURACION_MS
                self._emitir("Prueba manual: Bomba encendida por 6.4s...")
            elif comando in ("RUN 4", "RUN 3", "RUN 2"):
                estacion = int(comando[-1])
                if self._sensor(estacion):
                    self._emitir(f"ERROR: El Sensor {estacion} ya detecta presencia antes de iniciar.")
                else:
                    self._inicio(estacion)
            else:
                self._emitir("ERROR: Selecciona Estacion 4, 3 o 2")
        else:
            self._emitir("ERROR: Comando desconocido")

    def write(self, datos: bytes) -> int:
        self._actualizar()
        self._comando.extend(datos)
        lineas = self._comando.split(b"\n")
        self._comando = lineas.pop()
        for linea in lineas:
            comando = linea.decode("utf-8", errors="ignore").strip()
            if comando:
                self._procesar(comando)
        return len(datos)

    def close(self) -> None:
        self.dosificacion.detener()
        self._detener()
        self._entrada.clear()
        self._comando.clear()


# Adaptador de ConexionSerial que entrega un puerto virtual en lugar de un dispositivo USB.
class ConexionArduinoVirtual(ConexionSerial):
    @staticmethod
    def listar_puertos() -> list[str]:
        return [PUERTO_VIRTUAL]

    @staticmethod
    def _abrir(puerto: str) -> PuertoArduinoVirtual:
        if puerto != PUERTO_VIRTUAL:
            raise OSError("Puerto virtual desconocido.")
        return PuertoArduinoVirtual()
