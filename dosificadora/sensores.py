from typing import Protocol

from .recetas import Estacion


# Contrato para detectar el recipiente con un límite de tiempo.
class SensorRecipiente(Protocol):
    def detectar(self, tiempo_max_s: float) -> bool:
        """Espera una detección válida del sensor infrarrojo dentro del plazo."""


# Contrato para consultar la posición del carro sin acoplarse a un IR concreto.
class SensoresEstacion(Protocol):
    def posicion(self, tiempo_max_s: float) -> Estacion | None:
        """Lee la estación detectada o devuelve None entre estaciones."""
