"""Validación de ajustes del banco y persistencia separada del Arduino virtual."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .ciclo import AccionInvalida


# Orden idéntico al comando CFG MOTOR / DOSIF TESTPAT / DOSIF TESTPAIR.
CAMPOS = (
    "dir_tornillo", "dir_agitador", "pwm", "modo", "on_ms", "intervalo_ms",
    "pausa_ms", "ciclos", "retardo_ms", "pasos", "spr", "pps",
)
CAMPOS_AGITADOR = ("dir_agitador", "pwm", "modo", "on_ms", "intervalo_ms", "pausa_ms", "ciclos")
TIEMPO_TRAMO_DEFAULT = 15
TIEMPO_TRAMO_MIN = 1
TIEMPO_TRAMO_MAX = 60
LIMITES = (
    (-1, 1), (-1, 1), (1, 255), (0, 2), (100, 60000), (100, 60000),
    (200, 30000), (1, 20), (0, 30000), (1, 100000), (1, 10000), (1, 1000),
)


def entero(datos, clave, minimo, maximo):
    valor = datos.get(clave)
    if type(valor) is not int or not minimo <= valor <= maximo:
        raise AccionInvalida(f"{clave}: valor entero entre {minimo} y {maximo}.")
    return valor


def validar_motor(datos):
    """Valida el patrón completo y los límites temporales del banco."""
    motor = {k: entero(datos, k, *lim) for k, lim in zip(CAMPOS, LIMITES)}
    if not motor["dir_tornillo"] or not motor["dir_agitador"]:
        raise AccionInvalida("Selecciona un sentido inicial distinto de cero.")
    on, intervalo, pausa = (motor[k] for k in ("on_ms", "intervalo_ms", "pausa_ms"))
    minimo = (on if motor["modo"] == 0 else on + pausa
              if motor["modo"] == 1 else 2 * (on + pausa))
    if intervalo < minimo:
        raise AccionInvalida(f"El intervalo debe ser al menos {minimo / 1000:g} s para este patrón.")
    if intervalo * motor["ciclos"] > 60000:
        raise AccionInvalida("La agitación sola está limitada a 60 s en total.")
    if motor["pasos"] > 30 * motor["pps"]:
        raise AccionInvalida("Limita cada prueba de tornillo a 30 segundos.")
    return motor


def motor_default():
    return dict(zip(CAMPOS, (1, 1, 100, 0, 3000, 3500, 500, 1, 0, 400, 200, 200)))


def validar_patron(datos):
    """Un ensayo de agitación solo no depende de los parámetros del tornillo.

    TESTPAT V2 conserva su formato integral por compatibilidad. Los campos que
    no ejecuta el firmware se completan con valores válidos, no con el borrador
    del tornillo. No se cambia ni se guarda el perfil del conjunto.
    """
    motor = motor_default()
    motor.update({k: datos.get(k) for k in CAMPOS_AGITADOR})
    return validar_motor(motor)


def sentido_agitador(motor, tiempo_ms):
    """Mismo cálculo temporal que PatronAgitacion en el firmware."""
    fase = tiempo_ms % motor["intervalo_ms"]
    on, pausa, direccion = motor["on_ms"], motor["pausa_ms"], motor["dir_agitador"]
    modo = motor["modo"]
    if modo == 1 and fase < on:
        return -direccion if (tiempo_ms // motor["intervalo_ms"]) % 2 else direccion
    if modo == 2:
        if fase < on:
            return direccion
        if on + pausa <= fase < 2 * on + pausa:
            return -direccion
    if modo == 0 and fase < on:
        return direccion
    return 0


def ruta_virtual():
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "ukumari" / "admin_virtual.json"


def cargar_virtual(ruta):
    """Los parámetros de ensayo virtual nunca se transfieren al equipo físico."""
    datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
    if datos["version"] != 1:
        raise ValueError("Versión de configuración virtual no soportada.")
    factor = datos["factor"]
    if type(factor) not in (int, float) or not .01 <= abs(factor) <= 1000000:
        raise ValueError("Factor virtual inválido.")
    pwm = entero(datos, "pwm", 1, 255)
    invertir = entero(datos, "invertir", 0, 1)
    if not isinstance(datos["motores"], list) or len(datos["motores"]) != 3:
        raise ValueError("Se necesitan tres configuraciones de motor.")
    # Los JSON anteriores no contienen el ajuste; conservar sus otros valores.
    tiempo = entero(dict(tiempo_tramo_s=datos.get("tiempo_tramo_s", TIEMPO_TRAMO_DEFAULT)),
                    "tiempo_tramo_s", TIEMPO_TRAMO_MIN, TIEMPO_TRAMO_MAX)
    return dict(factor=factor, pwm=pwm, invertir=invertir, tiempo_tramo_s=tiempo,
                motores=[validar_motor(m) for m in datos["motores"]])


def guardar_virtual(ruta, datos):
    """Reemplazo atómico: no dejar un JSON incompleto si se corta el proceso."""
    ruta = Path(ruta)
    temporal = None
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=ruta.parent,
                                delete=False) as f:
            temporal = Path(f.name)
            json.dump(dict(version=1, **datos), f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        temporal.replace(ruta)
    except OSError as error:
        raise AccionInvalida(f"No se pudo guardar la configuración virtual: {error}") from error
    finally:
        if temporal:
            try:
                temporal.unlink(missing_ok=True)
            except OSError:
                pass
