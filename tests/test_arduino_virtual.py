import unittest
from unittest.mock import patch

from dosificadora.arduino_virtual import PuertoArduinoVirtual
from dosificadora.sistema_agua import SistemaAgua


class ArduinoVirtualTest(unittest.TestCase):
    def setUp(self):
        # El panel calibra el giro al conectar y utiliza este mismo puerto serie.
        reloj = patch("dosificadora.arduino_virtual.monotonic", return_value=0)
        self.reloj = reloj.start()
        self.addCleanup(reloj.stop)
        self.puerto = PuertoArduinoVirtual()
        self.enviar("INVERT")
        self.leer()

    def enviar(self, comando):
        self.puerto.write((comando + "\n").encode())

    def leer(self):
        return self.puerto.read(self.puerto.in_waiting).decode()

    def avanzar(self, segundos):
        self.reloj.return_value = segundos
        return self.leer()

    def test_ciclo_con_retorno_y_pausas_del_firmware(self):
        self.enviar("RUN 4")
        self.assertIn("Bomba de agua encendida", self.leer())
        self.assertNotIn("Bomba apagada", self.avanzar(6.399))
        self.assertIn("Bomba apagada. Avanzando de 5 -> Estacion 4", self.avanzar(6.4))
        self.assertIn("LLEGADO A ESTACION 4 (Pausa 3s)", self.avanzar(8))
        self.assertNotIn("Continuando hacia Estacion 1", self.avanzar(10))
        self.assertIn("Continuando hacia Estacion 1", self.avanzar(11))
        self.assertIn("LLEGADO A ESTACION 1", self.avanzar(14))
        self.assertIn("Regresando a Estacion 5", self.avanzar(17))
        fin = self.avanzar(21)
        self.assertIn("CICLO COMPLETADO - DE REGRESO EN ESTACION 5", fin)
        self.assertIn("SENS:0,0,0,0,1", fin)

    def test_retorno_desactivado_y_nuevo_pedido_desde_entrega(self):
        self.enviar("RUN 2")
        self.avanzar(8)
        # La decisión de retornar se comprueba al finalizar la pausa en estación 1.
        self.enviar("RETURN_OFF")
        fin = self.avanzar(21)
        self.assertIn("PROCESO FINALIZADO EN ESTACION 1", fin)
        self.assertNotIn("Regresando a Estacion 5", fin)
        self.assertIn("SENS:1,0,0,0,0", fin)
        self.enviar("RUN 3")
        self.assertIn("Moviendo primero al inicio", self.leer())
        self.assertIn("En Estacion 5: Bomba de agua encendida", self.avanzar(25))

    def test_stop_cancela_bomba_y_ciclo(self):
        self.enviar("RUN 4")
        self.avanzar(1)
        self.enviar("STOP")
        self.assertIn("Sistema detenido", self.leer())
        self.assertNotIn("Avanzando de 5", self.avanzar(30))
        self.enviar("PUMP")
        self.assertIn("Prueba manual: Bomba encendida", self.leer())
        self.avanzar(31)
        self.enviar("STOP")
        self.assertNotIn("prueba manual finalizada", self.avanzar(40))

    def test_bomba_manual_se_apaga_en_6400_ms(self):
        self.enviar("PUMP")
        self.leer()
        self.assertNotIn("Bomba apagada", self.avanzar(6.399))
        self.assertIn("Bomba apagada (prueba manual finalizada)", self.avanzar(6.4))
        self.assertEqual(SistemaAgua.DURACION_MS, 6400)

    def test_maniobras_manuales_e_inversion(self):
        self.enviar("PUMP")
        self.enviar("FORWARD")
        mensajes = self.leer()
        self.assertIn("Bomba apagada", mensajes)
        self.assertIn("Manual: Avanzando hacia 1", mensajes)
        self.assertIn("LISTO: Objeto en Estacion 1", self.avanzar(4))
        self.enviar("REVERSE")
        self.assertIn("LISTO: Objeto en Estacion 5", self.avanzar(8))
        self.enviar("INVERT")
        self.enviar("FORWARD")
        self.assertIn("Sentido de motor invertido: SI", self.leer())
        self.assertIn("ERROR: Tiempo agotado durante el movimiento", self.avanzar(23))

    def test_velocidad_cero_y_limite_de_movimiento(self):
        self.enviar("SPEED 0")
        self.enviar("FORWARD")
        self.assertIn("PWM objetivo: 0", self.leer())
        self.assertNotIn("Tiempo agotado", self.avanzar(14.999))
        self.assertIn("ERROR: Tiempo agotado durante el movimiento", self.avanzar(15))
        self.enviar("SPEED 255")
        self.enviar("FORWARD")
        self.assertIn("LISTO: Objeto en Estacion 1", self.avanzar(19))

    def test_telemetria_periodica_y_rechazo_de_pedidos_duplicados(self):
        self.assertEqual(self.avanzar(0.249), "")
        self.assertIn("SENS:0,0,0,0,1", self.avanzar(0.25))
        self.enviar("RUN 4")
        self.enviar("RUN 3")
        self.enviar("PUMP")
        datos = self.leer()
        self.assertEqual(datos.count("OCUPADO:"), 2)
        self.assertIn("LLEGADO A ESTACION 4", self.avanzar(9))

    def test_comandos_fragmentados_y_multiples(self):
        self.puerto.write(b"SPE")
        self.assertEqual(self.leer(), "")
        self.puerto.write(b"ED 100\r\nRETURN_OFF\n")
        datos = self.leer()
        self.assertIn("PWM objetivo: 100", datos)
        self.assertIn("DESACTIVADO", datos)
