"""Orquestación de cliente exclusivamente virtual, sin pagos ni hardware reales."""
from threading import RLock
from time import monotonic
from uuid import uuid4

from ..arduino_virtual import PuertoArduinoVirtual
from ..pagos import PRODUCTOS

SABORES = {
    "chocolate": {"nombre": "Chocolate", "estacion": 4, "centavos": PRODUCTOS[4].centavos},
    "vainilla": {"nombre": "Vainilla", "estacion": 3, "centavos": PRODUCTOS[3].centavos},
}
ETAPAS = ("liquido", "hacia_polvo", "polvo", "hacia_entrega", "entrega")
# Duraciones orientativas, no mediciones de masa ni estimación de tiempo real.
DURACIONES = (6.4, 2.0, 3.0, 3.0, 3.0)


class AccionInvalida(ValueError):
    pass


class CicloWeb:
    def __init__(self, puerto_factory=PuertoArduinoVirtual, reloj=monotonic):
        self._lock = RLock()
        self._factory = puerto_factory
        self._reloj = reloj
        self._puerto = puerto_factory()
        self._enviar("INVERT")
        self._enviar("RETURN_OFF")
        self.paso = "inicio"
        self.pedido = None
        self.vaso = False
        self.puerta_cerrada = True
        self.estacion = 5
        self.etapa = None
        self.inicio_etapa = reloj()
        self.error = ""
        self._leer()

    def _enviar(self, comando):
        self._puerto.write((comando + "\n").encode("utf-8"))

    def _leer(self):
        return self._puerto.read(self._puerto.in_waiting).decode("utf-8", errors="replace").splitlines()

    def _etapa(self, nombre):
        self.etapa = nombre
        self.inicio_etapa = self._reloj()

    def _detener(self, mensaje):
        self._enviar("STOP")
        self.paso = "error"
        self.error = mensaje

    def _limpiar(self):
        self.paso = "inicio"
        self.pedido = None
        self.vaso = False
        self.puerta_cerrada = True
        self.etapa = None
        self.error = ""

    def _actualizar(self):
        for linea in self._leer():
            if linea.startswith("SENS:"):
                sensores = linea[5:].split(",")
                self.estacion = next((i + 1 for i, valor in enumerate(sensores) if valor == "1"), None)
            elif self.paso == "preparando":
                if linea.startswith("ERROR:") or linea.startswith("OCUPADO:"):
                    self._detener("La máquina virtual no pudo completar la preparación.")
                elif "Bomba apagada. Avanzando" in linea:
                    self._etapa("hacia_polvo")
                elif "LLEGADO A ESTACION" in linea and "Pausa 3s" in linea and "ESTACION 1 " not in linea:
                    self._etapa("polvo")
                elif "Continuando hacia Estacion 1" in linea:
                    self._etapa("hacia_entrega")
                elif "LLEGADO A ESTACION 1" in linea:
                    self._etapa("entrega")
                elif "PROCESO FINALIZADO EN ESTACION 1" in linea:
                    self.paso = "recoger"
                    self._etapa("entrega")
            elif self.paso == "retorno":
                if linea.startswith("ERROR:"):
                    self._detener("No se pudo devolver el carro virtual al inicio.")
                elif "LISTO: Objeto en Estacion 5" in linea or "LISTO: Objeto ya esta en Estacion 5" in linea:
                    self._limpiar()

    def tick(self):
        with self._lock:
            self._actualizar()

    def _comenzar(self):
        if self.paso != "vaso" or not self.pedido or not self.pedido["pagado"] or not self.vaso or not self.puerta_cerrada:
            return
        self.paso = "preparando"
        self._etapa("liquido")
        self._enviar("RUN " + str(self.pedido["estacion"]))

    def ejecutar(self, accion, datos):
        with self._lock:
            self._actualizar()
            if accion == "pedido":
                if self.paso != "inicio":
                    raise AccionInvalida("Ya existe un pedido en curso.")
                sabor, leche = datos.get("sabor"), datos.get("leche")
                if not isinstance(sabor, str) or sabor not in SABORES or type(leche) is not bool:
                    raise AccionInvalida("Selecciona un sabor y una opción de leche.")
                self.pedido = dict(SABORES[sabor], sabor=sabor, leche=leche, token=uuid4().hex, pagado=False)
                self.paso = "pago"
            elif accion == "pagar":
                if not self.pedido or self.pedido["token"] != datos.get("token"):
                    raise AccionInvalida("Este código de pago de prueba ya no es válido.")
                if self.paso == "pago":
                    self.pedido["pagado"] = True
                    self.paso = "vaso"
                elif not self.pedido["pagado"]:
                    raise AccionInvalida("El pedido no está pendiente de pago.")
            elif accion == "cancelar":
                if self.paso != "pago":
                    raise AccionInvalida("Solo se puede cancelar antes de confirmar el pago de prueba.")
                self._limpiar()
            elif accion == "puerta":
                cerrada = datos.get("cerrada")
                if type(cerrada) is not bool or self.paso not in ("vaso", "preparando", "recoger"):
                    raise AccionInvalida("La puerta no está disponible en esta etapa.")
                self.puerta_cerrada = cerrada
                if self.paso == "preparando" and not cerrada:
                    self._detener("Se abrió la puerta durante la preparación. Ciclo virtual detenido.")
                else:
                    self._comenzar()
                    if self.paso == "recoger" and not self.vaso and cerrada:
                        self.paso = "retorno"
                        self._enviar("HOME")
            elif accion == "vaso":
                presente = datos.get("presente")
                if type(presente) is not bool:
                    raise AccionInvalida("Estado de vaso inválido.")
                if self.paso == "vaso" and not self.puerta_cerrada:
                    self.vaso = presente
                elif self.paso == "recoger" and not self.puerta_cerrada and presente is False:
                    self.vaso = False
                elif self.paso == "preparando" and presente is False:
                    self.vaso = False
                    self._detener("No se detecta el vaso. Ciclo virtual detenido.")
                else:
                    raise AccionInvalida("Abre la puerta en la etapa indicada antes de colocar o retirar el vaso.")
            elif accion == "reiniciar":
                if self.paso != "error":
                    raise AccionInvalida("Solo está disponible tras una interrupción del ciclo virtual.")
                self._puerto.close()
                self._puerto = self._factory()
                self._enviar("INVERT")
                self._enviar("RETURN_OFF")
                self.estacion = 5
                self._limpiar()
            else:
                raise AccionInvalida("Acción desconocida.")
            return self.estado()

    def estado(self):
        with self._lock:
            self._actualizar()
            avance = 0
            if self.paso == "preparando" and self.etapa in ETAPAS:
                i = ETAPAS.index(self.etapa)
                transcurrido = max(0, self._reloj() - self.inicio_etapa)
                avance = round(100 * (sum(DURACIONES[:i]) + min(transcurrido, DURACIONES[i] * .95)) / sum(DURACIONES))
                avance = min(99, avance)
            elif self.paso in ("recoger", "retorno"):
                avance = 100
            return {
                "paso": self.paso, "pedido": dict(self.pedido) if self.pedido else None,
                "vaso": self.vaso, "puerta_cerrada": self.puerta_cerrada,
                "estacion": self.estacion, "etapa": self.etapa, "avance": avance,
                "error": self.error, "demo": True, "sabores": SABORES,
            }

    def cerrar(self):
        with self._lock:
            self._puerto.close()
