from collections.abc import Callable


# Adaptador del comando de bomba y sus mensajes del firmware original.
class SistemaAgua:
    DURACION_MS = 6400
    DURACION_S = DURACION_MS / 1000

    def __init__(self, enviar: Callable[[str], bool]):
        self._enviar = enviar

    def probar(self) -> None:
        """Solicita la prueba de bomba cuyo tiempo gestiona Arduino."""
        self._enviar("PUMP")

    # Convierte eventos reconocidos de bomba en un estado booleano.
    @staticmethod
    def estado_bomba(linea: str) -> bool | None:
        if "Bomba de agua encendida" in linea or "Bomba encendida" in linea:
            return True
        if "Bomba apagada" in linea:
            return False
        return None
