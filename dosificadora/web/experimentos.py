"""Registro acotado del banco de dosificación, independiente de las recetas."""
from collections import deque
from copy import deepcopy
from math import isfinite

from .ciclo import AccionInvalida
from .configuracion import entero, validar_perfil


def validar_experimento(datos):
    """El perfil de trabajo es completo y nunca se guarda como receta."""
    entero(datos, "modo_dosis", 1, 2)
    p = validar_perfil(datos)
    p["spr"] = entero(datos, "spr", 1, 10000)
    if datos.get("confirmar") is not True:
        raise AccionInvalida("Confirma la prueba con vaso y zona protegida.")
    return p


class Experimentos:
    """Conservar la última serie de muestras y 20 resultados durante el servidor.

    El origen de cada dato es el dispositivo. Las muestras sin referencia
    válida y las pruebas interrumpidas no producen una masa final ficticia.
    """
    def __init__(self, reloj, origen):
        self.reloj = reloj
        self.origen = origen
        self.actual = None
        self.historial = deque(maxlen=20)
        self.desde = 0

    @property
    def activo(self):
        return self.actual is not None and self.actual["estado"] in ("enviada", "en_curso")

    def iniciar(self, id_exp, canal, perfil):
        self.desde = self.reloj()
        self.actual = dict(id=id_exp, canal=canal, origen=self.origen,
                           parametros=deepcopy(perfil), estado="enviada",
                           mensaje="Esperando confirmación del dispositivo.",
                           muestras=[], corte=None, masa_final=None, pasos=None,
                           duracion_ms=None, error_g=None, residual_g=None)

    def aceptar(self):
        if self.activo and self.actual["estado"] == "enviada":
            self.actual.update(estado="en_curso", mensaje="Ensayo aceptado. Adquiriendo referencia y muestras.")

    def muestra(self, ms, fase, valida, instantanea, filtrada, pasos, pwm, sentido, eje):
        if not self.activo or self.actual["estado"] != "en_curso":
            return
        muestras = self.actual["muestras"]
        if muestras and ms - muestras[-1]["ms"] < 240:
            return
        if len(muestras) >= 1250:
            return
        muestras.append(dict(ms=ms, fase=fase, instantanea=instantanea if valida else None,
                             ganancia=filtrada if valida else None, pasos=pasos,
                             pwm=pwm, sentido=sentido, tornillo=eje))

    def corte(self, ganancia, pasos, ms):
        if self.activo and self.actual["estado"] == "en_curso" and self.actual["corte"] is None:
            self.actual["corte"] = dict(ganancia=ganancia, pasos=pasos, ms=ms)

    def terminar(self, estado, mensaje, masa=None, pasos=None, ms=None):
        if not self.activo:
            return
        a = self.actual
        if pasos is None and a["muestras"]:
            pasos = a["muestras"][-1]["pasos"]
        if ms is None and a["muestras"]:
            ms = a["muestras"][-1]["ms"]
        a.update(estado=estado, mensaje=mensaje, masa_final=masa, pasos=pasos, duracion_ms=ms)
        if masa is not None:
            a["error_g"] = masa - a["parametros"]["objetivo_g"]
            if a["corte"] is not None:
                a["residual_g"] = masa - a["corte"]["ganancia"]
        self.historial.appendleft(deepcopy({k: v for k, v in a.items() if k != "muestras"}))

    def recibir(self, linea):
        """Solo aceptar ID y registros completos del ensayo actual."""
        if not self.activo:
            return
        if linea.startswith("ERROR:"):
            # Si la prueba ya está en curso, EXP END transporta el resultado
            # definitivo (incluso una masa estable fuera de tolerancia).
            if self.actual["estado"] == "enviada":
                self.terminar("error", linea)
            else:
                self.actual["mensaje"] = linea
            return
        campos = linea.split()
        if len(campos) < 3 or campos[0] != "EXP":
            return
        try:
            if int(campos[2]) != self.actual["id"]:
                return
            tipo = campos[1]
            if tipo == "START" and len(campos) == 3:
                self.aceptar()
            elif self.actual["estado"] == "en_curso":
                if tipo == "DATA" and len(campos) == 12:
                    ms, fase, valida = map(int, campos[3:6])
                    instantanea, ganancia = map(float, campos[6:8])
                    pasos, pwm, sentido, eje = map(int, campos[8:12])
                    if (0 <= ms <= 310000 and fase in range(1, 6) and valida in (0, 1)
                            and isfinite(instantanea) and isfinite(ganancia)
                            and 0 <= pasos <= 1000000 and 0 <= pwm <= 255
                            and sentido in (-1, 0, 1) and eje in (0, 1)):
                        self.muestra(ms, fase, valida, instantanea, ganancia, pasos, pwm, sentido, eje)
                elif tipo == "CUT" and len(campos) == 6:
                    g, pasos, ms = float(campos[3]), int(campos[4]), int(campos[5])
                    if isfinite(g) and 0 <= pasos <= 1000000 and 0 <= ms <= 310000:
                        self.corte(g, pasos, ms)
                elif tipo == "END" and len(campos) == 8:
                    resultado, estable = map(int, campos[3:5])
                    masa, pasos, ms = float(campos[5]), int(campos[6]), int(campos[7])
                    if (resultado not in (1, 2, 3, 4) or estable != int(resultado in (1, 2))
                            or not isfinite(masa) or not 0 <= pasos <= 1000000 or not 0 <= ms <= 310000):
                        return
                    estado, mensaje = {
                        1: ("ok", "Masa estable dentro de tolerancia."),
                        2: ("fuera_tolerancia", "Masa estable fuera de tolerancia."),
                        3: ("error", "Ensayo abortado; no hay masa final estable."),
                        4: ("cancelado", "Mega confirmó la cancelación."),
                    }[resultado]
                    if resultado == 3 and self.actual["mensaje"].startswith("ERROR:"):
                        mensaje = self.actual["mensaje"]
                    self.terminar(estado, mensaje, masa if estable else None, pasos, ms)
        except (ValueError, OverflowError):
            pass

    def estado(self):
        return dict(experimento=deepcopy(self.actual), historial_experimentos=list(self.historial))
