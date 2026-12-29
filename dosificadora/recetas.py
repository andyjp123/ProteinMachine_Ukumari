from dataclasses import dataclass
from enum import Enum


# Identificadores lógicos de los puntos de suministro y entrega.
class Estacion(str, Enum):
    AGUA = "agua"
    VAINILLA = "polvo_vainilla"
    CHOCOLATE = "polvo_chocolate"
    FRESA = "polvo_fresa"
    ENTREGA = "entrega"


# Receta nominal: sabor, estación de polvo y masas objetivo en gramos.
@dataclass(frozen=True)
class Receta:
    sabor: str
    estacion_polvo: Estacion
    agua_g: float
    polvo_g: float


RECETAS = {
    "vainilla": Receta("Vainilla", Estacion.VAINILLA, 250.0, 25.0),
    "chocolate": Receta("Chocolate", Estacion.CHOCOLATE, 250.0, 25.0),
    "fresa": Receta("Fresa", Estacion.FRESA, 250.0, 25.0),
}
