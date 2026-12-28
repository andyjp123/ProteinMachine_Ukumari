"""Lectura de dos DS18B20 por el bus 1-Wire de Linux (Raspberry Pi).

El controlador w1_therm se ocupa del protocolo y de la conversión. No se
manipulan los GPIO desde Python ni se envían órdenes al Arduino. El hilo de
lectura nunca debe ejecutar código del servidor, actuadores o watchdog.
"""
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, sleep
import os
import re


DIRECTORIO_W1 = Path("/sys/bus/w1/devices")
PATRON_ID = re.compile(r"28-[0-9a-f]{12}")
PATRON_TEMPERATURA = re.compile(r"(?:^|\s)t=(-?\d+)(?:\s|$)")


def convertir_w1_slave(texto: str) -> float:
    """Devuelve grados Celsius solo si la respuesta del kernel es válida."""
    lineas = texto.splitlines()
    if len(lineas) < 2 or not lineas[0].split() or lineas[0].split()[-1] != "YES":
        raise ValueError("CRC")
    medida = PATRON_TEMPERATURA.search(lineas[1])
    if not medida:
        raise ValueError("formato")
    miligrados = int(medida.group(1))
    if not -55000 <= miligrados <= 125000:
        raise ValueError("rango")
    return miligrados / 1000


class MonitorTemperatura:
    """Dos canales por ROM única, con adquisición y publicación separadas."""

    def __init__(self, habilitado=True, directorio=DIRECTORIO_W1, ids=None,
                 intervalo=0.5, caducidad=6.0, reloj=monotonic):
        self.habilitado = habilitado
        self.directorio = Path(directorio)
        self.intervalo = intervalo
        self.caducidad = caducidad
        self.reloj = reloj
        self._lock = Lock()
        self._detener = Event()
        self._hilo = None
        self._error_config = False
        if ids is None:
            ids = tuple(os.getenv(f"UKUMARI_TEMP_SENSOR_{n}", "").strip()
                        for n in (1, 2)) if habilitado else ("", "")
        ids = tuple(str(i).strip().lower() if i else None for i in ids)
        if len(ids) != 2 or any(i and not PATRON_ID.fullmatch(i) for i in ids) or (
                ids[0] is not None and ids[0] == ids[1]):
            # Una configuración inválida no debe interrumpir el administrador.
            self._error_config = True
            ids = (None, None)
        self._ids = list(ids)
        estado = "deshabilitado" if not habilitado else (
            "error_configuracion" if self._error_config else "esperando")
        self._datos = [self._registro(i, estado, instante=self.reloj()) for i in range(2)]

    def _registro(self, indice, estado, temperatura=None, instante=None):
        return {
            "nombre": f"Sensor {indice + 1}",
            "id": self._ids[indice],
            "estado": estado,
            "temperatura_c": temperatura,
            "_instante": instante,
        }

    def iniciar(self):
        if self.habilitado and not self._error_config and self._hilo is None:
            self._hilo = Thread(target=self._ciclo, name="ukumari-1wire", daemon=True)
            self._hilo.start()

    def cerrar(self):
        self._detener.set()
        if self._hilo is not None:
            # Si el kernel estuviese bloqueado, no detener el cierre del servidor.
            self._hilo.join(timeout=0.2)

    def _ciclo(self):
        while not self._detener.is_set():
            self.actualizar()
            self._detener.wait(self.intervalo)

    def _publicar(self, indice, estado, temperatura=None):
        # La conversión y el acceso al disco ocurren antes de tomar el lock.
        with self._lock:
            self._datos[indice] = self._registro(
                indice, estado, temperatura, self.reloj())

    def actualizar(self):
        """Adquiere cada sensor de forma independiente; solo para hilo/pruebas."""
        if not self.habilitado or self._error_config:
            return

        try:
            encontrados = sorted(p.name for p in self.directorio.iterdir()
                                 if PATRON_ID.fullmatch(p.name))
        except OSError:
            for i in range(2):
                self._publicar(i, "sin_bus")
            return

        # Los huecos se llenan una única vez por sesión, sin cambiar el número
        # de un sensor cuando otro se desconecta. IDs explícitos tienen prioridad.
        libres = [i for i in encontrados if i not in self._ids]
        for i in range(2):
            if self._ids[i] is None and libres:
                self._ids[i] = libres.pop(0)

        for i, sensor_id in enumerate(self._ids):
            if self._detener.is_set():
                return
            if sensor_id is None:
                self._publicar(i, "sin_sensor")
                continue
            if sensor_id not in encontrados:
                self._publicar(i, "desconectado")
                continue
            try:
                texto = (self.directorio / sensor_id / "w1_slave").read_text(
                    encoding="ascii")
                temperatura = convertir_w1_slave(texto)
            except FileNotFoundError:
                self._publicar(i, "desconectado")
            except (OSError, UnicodeError):
                self._publicar(i, "error_lectura")
            except ValueError as error:
                self._publicar(i, "error_" + str(error))
            else:
                self._publicar(i, "ok", temperatura)

    def estado(self):
        """Snapshot inmediato (sin I/O), apto para la telemetría de 400 ms."""
        ahora = self.reloj()
        sensores = []
        with self._lock:
            datos = [dict(d) for d in self._datos]
        for d in datos:
            instante = d.pop("_instante")
            if instante is not None:
                edad = max(0.0, ahora - instante)
                if d["estado"] in ("ok", "esperando") and edad >= self.caducidad:
                    d.update(estado="sin_actualizar", temperatura_c=None)
            sensores.append(d)
        return {"origen": "raspberry" if self.habilitado else "deshabilitado",
                "sensores": sensores}


def main():
    """Diagnóstico en terminal sin abrir el puerto serial del Arduino."""
    monitor = MonitorTemperatura()
    monitor.iniciar()
    print("UKUMARI · temperatura 1-Wire (Ctrl+C para salir)")
    try:
        while True:
            for sensor in monitor.estado()["sensores"]:
                valor = sensor["temperatura_c"]
                medida = f"{valor:.1f} °C" if sensor["estado"] == "ok" else sensor["estado"]
                print(f'{sensor["nombre"]} [{sensor["id"] or "sin asignar"}]: {medida}')
            print("-" * 36)
            sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.cerrar()


if __name__ == "__main__":
    main()
