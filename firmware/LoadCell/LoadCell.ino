#include "HX711.h"

// Conexiones del HX711 para el ensayo independiente de pesaje.
#define DT 38
#define SCK 40

HX711 celda;

// El ensayo usa 224 cuentas/g como factor inicial de calibración.

void setup() {
  Serial.begin(9600);
  celda.begin(DT, SCK);
  Serial.println("Iniciando Balanza.....");

  celda.set_scale(224);
  // Establecer el cero antes de las lecturas.
  celda.tare();
  Serial.println("Balanza Lista....");
}

void loop() {
  // Promediar diez muestras; suspender el ADC entre lecturas.
  Serial.print("Valor (gramos): ");
  Serial.println(celda.get_units(10), 1);

  celda.power_down();
  delay(3000);
  celda.power_up();
}
