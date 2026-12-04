import unittest
from unittest.mock import patch

from dosificadora.arduino_virtual import PuertoArduinoVirtual


class ArduinoVirtualTest(unittest.TestCase):
    def test_ciclo_con_retorno_y_agua_de_seis_segundos(self):
        reloj = iter((0, 0, 5.99, 6, 8.5))
        with patch("dosificadora.arduino_virtual.monotonic", side_effect=lambda: next(reloj)):
            puerto = PuertoArduinoVirtual()
            puerto.write(b"RUN 4\n")
            inicio = puerto.read(puerto.in_waiting).decode()
            self.assertIn("Bomba de agua encendida", inicio)
            self.assertEqual(puerto.in_waiting, 0)
            avances = puerto.read(puerto.in_waiting).decode()
            self.assertIn("Bomba apagada\nAvanzando de 5", avances)
            fin = puerto.read(puerto.in_waiting).decode()
            self.assertIn("LLEGADO A ESTACION 4", fin)
            self.assertIn("SENS:1,0,0,0,0\nLLEGADO A ESTACION 1", fin)
            self.assertTrue(fin.endswith("SENS:0,0,0,0,1\nCICLO COMPLETADO\n"))

    def test_stop_cancela_eventos_pendientes(self):
        with patch("dosificadora.arduino_virtual.monotonic", side_effect=[0, 1, 10]):
            puerto = PuertoArduinoVirtual()
            puerto.write(b"PUMP\n")
            puerto.write(b"STOP\n")
            datos = puerto.read(puerto.in_waiting).decode()
            self.assertIn("Sistema detenido", datos)
            self.assertNotIn("Bomba apagada", datos)
