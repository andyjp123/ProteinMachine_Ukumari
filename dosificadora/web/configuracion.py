"""Validación de ajustes del banco y persistencia separada del Arduino virtual."""
import json
import os
from math import isfinite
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


# Campos del perfil automático, en el orden de DOSECFG.
PERFIL_CAMPOS = ("modo_dosis", "objetivo_g", "corte_g", "tolerancia_g", "limite_pasos",
                 "cola_pasos", "velocidad_pps", "previos", "dir_tornillo", "pwm",
                 "modo", "dir_agitador", "on_ms", "pausa_ms", "intervalo_ms")
DOSIS_CAMPOS = PERFIL_CAMPOS[:8]


def perfil_default():
    # SIN_CALIBRAR: el límite cero impide que una receta se active por defecto.
    return dict(zip(PERFIL_CAMPOS, (0, 25.0, 25.0, 1.0, 0, 0, 200, 1,
                                   1, 150, 2, 1, 5000, 500, 11000)))


def real(datos, clave, minimo, maximo):
    v = datos.get(clave)
    if type(v) not in (int, float) or not minimo <= v <= maximo or not isfinite(v):
        raise AccionInvalida(f"{clave}: valor entre {minimo} y {maximo}.")
    return float(v)


def validar_dosis(datos, sin_calibrar=False):
    d = dict(modo_dosis=entero(datos, "modo_dosis", 0 if sin_calibrar else 1, 2),
             objetivo_g=real(datos, "objetivo_g", .1, 500),
             corte_g=real(datos, "corte_g", .01, 500),
             tolerancia_g=real(datos, "tolerancia_g", .01, 500),
             limite_pasos=entero(datos, "limite_pasos", 0 if sin_calibrar else 1, 1000000),
             cola_pasos=entero(datos, "cola_pasos", 0, 1000000),
             velocidad_pps=entero(datos, "velocidad_pps", 1, 1000),
             previos=entero(datos, "previos", 0, 10))
    if d["tolerancia_g"] > d["objetivo_g"]:
        raise AccionInvalida("La tolerancia no puede superar la masa objetivo.")
    if d["modo_dosis"] and d["limite_pasos"] == 0:
        raise AccionInvalida("Define un límite de pulsos calibrado, mayor que cero.")
    if d["modo_dosis"] == 1 and (d["corte_g"] > d["objetivo_g"] or
                               d["limite_pasos"] + d["cola_pasos"] > 1000000):
        raise AccionInvalida("El corte no puede superar el objetivo ni el límite total de pulsos.")
    if d["modo_dosis"] == 2 and d["cola_pasos"]:
        raise AccionInvalida("La dosificación por vueltas no utiliza descarga residual.")
    return d


def validar_perfil(datos):
    p = validar_dosis(datos, sin_calibrar=True)
    for k, lo, hi in (("dir_tornillo", -1, 1), ("pwm", 1, 255), ("modo", 0, 2),
                      ("dir_agitador", -1, 1), ("on_ms", 100, 60000),
                      ("pausa_ms", 200, 30000), ("intervalo_ms", 100, 120000)):
        p[k] = entero(datos, k, lo, hi)
    on, pausa, intervalo = p["on_ms"], p["pausa_ms"], p["intervalo_ms"]
    minimo = (on, on + pausa, 2 * (on + pausa))[p["modo"]]
    if not p["dir_tornillo"] or not p["dir_agitador"] or intervalo < minimo:
        raise AccionInvalida("Patrón automático inválido.")
    previo = intervalo * p["previos"]
    pasos = p["limite_pasos"] + (p["cola_pasos"] if p["modo_dosis"] == 1 else 0)
    if p["modo_dosis"] and (previo > 280000 or
            pasos > ((300000 - previo - 10000) // 1000) * p["velocidad_pps"]):
        raise AccionInvalida("La dosis supera el límite físico de 5 minutos.")
    return p


def copiar_motor_perfil(perfil, motor):
    return dict(perfil, **{k: motor[k] for k in PERFIL_CAMPOS[8:]})


def editar_perfil(perfil, datos, motor):
    nuevo = dict(perfil, **validar_dosis(datos))
    if not perfil["modo_dosis"]:
        nuevo = copiar_motor_perfil(nuevo, motor)
    return validar_perfil(nuevo)


def ruta_mega():
    return ruta_virtual().with_name("admin_mega.json")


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
    perfiles = datos.get("perfiles_dosis", [perfil_default() for _ in range(3)])
    if not isinstance(perfiles, list) or len(perfiles) != 3:
        raise ValueError("Se necesitan tres perfiles de dosificación.")
    return dict(factor=factor, pwm=pwm, invertir=invertir, tiempo_tramo_s=tiempo,
                motores=[validar_motor(m) for m in datos["motores"]],
                perfiles_dosis=[validar_perfil(p) for p in perfiles])


def guardar_json(ruta, datos):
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
        raise AccionInvalida(f"No se pudo guardar el archivo de configuración: {error}") from error
    finally:
        if temporal:
            try:
                temporal.unlink(missing_ok=True)
            except OSError:
                pass


def guardar_virtual(ruta, datos):
    guardar_json(ruta, datos)
