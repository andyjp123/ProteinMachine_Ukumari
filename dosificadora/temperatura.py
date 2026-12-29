"""Dos DS18B20 en buses 1-Wire independientes de la Raspberry Pi.

El kernel realiza las conversiones. Cada canal tiene su propio hilo y el
servidor HTTP solo consulta una copia de la última lectura.
"""
import argparse
import json
import os
import re
from pathlib import Path
from threading import Event, Lock, Thread
from time import monotonic, sleep


DIRECTORIO_W1 = Path("/sys/bus/w1/devices")
GPIO_CANALES = (4, 17)
PATRON_ID = re.compile(r"28-[0-9a-f]{12}")
PATRON_BUS = re.compile(r"w1_bus_master\d+")
PATRON_TEMPERATURA = re.compile(r"(?:^|\s)t=(-?\d+)(?:\s|$)")


def archivo_configuracion():
    """La asignación es local a la Raspberry y no se guarda en Git."""
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "ukumari" / "temperatura.json"


# Normalizar ROM y rechazar duplicados antes de usar los canales.
def validar_ids(ids):
    ids = tuple(str(i).strip().lower() if i else None for i in ids)
    if (len(ids) != 2 or any(i and not PATRON_ID.fullmatch(i) for i in ids)
            or (ids[0] is not None and ids[0] == ids[1])):
        raise ValueError("Se necesitan dos ROM DS18B20 distintas (28-...).")
    return ids


def cargar_ids():
    """Los ajustes de entorno prevalecen sobre la asignación local."""
    try:
        datos = json.loads(archivo_configuracion().read_text(encoding="utf-8"))
        ids = validar_ids((datos["sensor_1"], datos["sensor_2"]))
    except FileNotFoundError:
        ids = (None, None)
    return validar_ids(tuple(
        os.getenv(f"UKUMARI_TEMP_SENSOR_{n}", "").strip() or ids[n - 1]
        for n in (1, 2)))


def bus_de_sensor(directorio, sensor_id):
    """Identifica el master del enlace sysfs, sin asumir su número ni GPIO."""
    ruta = (Path(directorio) / sensor_id).resolve(strict=True)
    master = ruta.parent.name
    if not PATRON_BUS.fullmatch(master):
        raise ValueError("bus_no_identificado")
    return master


def guardar_asignacion(sensor1, sensor2, directorio=DIRECTORIO_W1):
    """Valida dos buses distintos y persiste sus ROM por identidad física."""
    ids = validar_ids((sensor1, sensor2))
    if any(i is None for i in ids):
        raise ValueError("Se requieren ambos identificadores.")
    buses = [bus_de_sensor(directorio, i) for i in ids]
    if buses[0] == buses[1]:
        raise ValueError("Los sensores están en el mismo bus. Revisa IO4 e IO17.")
    destino = archivo_configuracion()
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_suffix(".tmp")
    temporal.write_text(json.dumps({"sensor_1": ids[0], "sensor_2": ids[1]},
                                   indent=2) + "\n", encoding="utf-8")
    temporal.replace(destino)
    return destino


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
    """Dos canales por ROM fija, con un lector independiente por canal."""

    def __init__(self, habilitado=True, directorio=DIRECTORIO_W1, ids=None,
                 intervalo=0.5, caducidad=6.0, reloj=monotonic):
        self.habilitado = habilitado
        self.directorio = Path(directorio)
        self.intervalo = intervalo
        self.caducidad = caducidad
        self.reloj = reloj
        self._lock = Lock()
        self._detener = Event()
        self._hilos = []
        self._error_config = False
        try:
            self._ids = validar_ids(ids) if ids is not None else (
                cargar_ids() if habilitado else (None, None))
        except (OSError, ValueError, TypeError, KeyError):
            # Una configuración inválida no debe interrumpir el administrador.
            self._error_config = True
            self._ids = (None, None)
        estado = "deshabilitado" if not habilitado else (
            "error_configuracion" if self._error_config else "esperando")
        self._datos = [self._registro(i, estado, instante=self.reloj()) for i in range(2)]

    def _registro(self, indice, estado, temperatura=None, instante=None, bus=None):
        return {
            "nombre": f"Sensor {indice + 1}",
            "gpio": GPIO_CANALES[indice],
            "id": self._ids[indice],
            "bus": bus,
            "estado": estado,
            "temperatura_c": temperatura,
            "_instante": instante,
        }

    # Iniciar un lector por canal para que un bus lento no bloquee al otro.
    def iniciar(self):
        if not self.habilitado or self._error_config or self._hilos:
            return
        for i in range(2):
            hilo = Thread(target=self._ciclo, args=(i,),
                          name=f"ukumari-1wire-{GPIO_CANALES[i]}", daemon=True)
            self._hilos.append(hilo)
            hilo.start()

    # Señalizar el cierre y esperar a los hilos del monitor.
    def cerrar(self):
        self._detener.set()
        for hilo in self._hilos:
            # Una conversión bloqueada no debe detener el cierre del servidor.
            hilo.join(timeout=0.2)

    # Mantener el sondeo fuera del hilo de peticiones HTTP.
    def _ciclo(self, indice):
        while not self._detener.is_set():
            self.actualizar_canal(indice)
            self._detener.wait(self.intervalo)

    # Actualizar el registro compartido bajo el candado.
    def _publicar(self, indice, estado, temperatura=None, bus=None):
        with self._lock:
            self._datos[indice] = self._registro(
                indice, estado, temperatura, self.reloj(), bus)

    def actualizar(self):
        """Adquiere ambos canales en modo síncrono (solo para pruebas)."""
        for i in range(2):
            self.actualizar_canal(i)

    def actualizar_canal(self, indice):
        """Lee un sensor sin esperar la conversión del otro bus."""
        if not self.habilitado or self._error_config or self._detener.is_set():
            return
        sensor_id = self._ids[indice]
        if sensor_id is None:
            # No se adivina la ubicación por orden de ROM ni de master.
            self._publicar(indice, "sin_asignar")
            return
        if not self.directorio.is_dir():
            self._publicar(indice, "sin_bus")
            return
        bus = None
        try:
            bus = bus_de_sensor(self.directorio, sensor_id)
            otro = self._ids[1 - indice]
            if otro:
                try:
                    bus_otro = bus_de_sensor(self.directorio, otro)
                except (OSError, ValueError):
                    bus_otro = None
                if bus == bus_otro:
                    self._publicar(indice, "bus_compartido", bus=bus)
                    return
            texto = (self.directorio / sensor_id / "w1_slave").read_text(
                encoding="ascii")
            temperatura = convertir_w1_slave(texto)
        except FileNotFoundError:
            self._publicar(indice, "desconectado", bus=bus)
        except (OSError, UnicodeError):
            self._publicar(indice, "error_lectura", bus=bus)
        except ValueError as error:
            self._publicar(indice, "error_" + str(error), bus=bus)
        else:
            self._publicar(indice, "ok", temperatura, bus=bus)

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


def listar_sensores(directorio=DIRECTORIO_W1):
    """Muestra ROM, bus y temperatura para identificar cada sonda físicamente."""
    directorio = Path(directorio)
    maestros = sorted(p.name for p in directorio.iterdir()
                      if PATRON_BUS.fullmatch(p.name))
    print("Buses detectados:", ", ".join(maestros) or "ninguno")
    sensores = sorted(p for p in directorio.iterdir() if PATRON_ID.fullmatch(p.name))
    for ruta in sensores:
        try:
            bus = bus_de_sensor(directorio, ruta.name)
            temp = convertir_w1_slave((ruta / "w1_slave").read_text(encoding="ascii"))
            print(f"{ruta.name} | {bus} | {temp:.2f} °C")
        except (OSError, ValueError) as error:
            print(f"{ruta.name} | sin lectura ({error})")
    if not sensores:
        print("No se detectaron DS18B20.")


def main():
    """Diagnóstico y asignación local sin abrir el puerto serial del Arduino."""
    parser = argparse.ArgumentParser(description=__doc__)
    acciones = parser.add_mutually_exclusive_group()
    acciones.add_argument("--listar", action="store_true",
                          help="listar ROM, bus y temperatura detectados")
    acciones.add_argument("--asignar", nargs=2, metavar=("ROM_IO4", "ROM_IO17"),
                          help="guardar la identidad de las dos sondas")
    args = parser.parse_args()
    try:
        if args.listar:
            listar_sensores()
            return
        if args.asignar:
            destino = guardar_asignacion(*args.asignar)
            print(f"Asignación guardada en {destino}. Reinicia el administrador.")
            return
    except (OSError, ValueError) as error:
        parser.error(str(error))
    monitor = MonitorTemperatura()
    monitor.iniciar()
    print("UKUMARI · temperatura IO4 / IO17 (Ctrl+C para salir)")
    try:
        while True:
            for sensor in monitor.estado()["sensores"]:
                valor = sensor["temperatura_c"]
                medida = f"{valor:.1f} °C" if sensor["estado"] == "ok" else sensor["estado"]
                print(f'{sensor["nombre"]} (IO{sensor["gpio"]}) '
                      f'[{sensor["id"] or "sin asignar"}]: {medida}')
            print("-" * 36)
            sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        monitor.cerrar()


if __name__ == "__main__":
    main()
