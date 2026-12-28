#include "HX711.h"

#define DT 38
#define SCK 40

HX711 celda;

//Factor de carga: 220

void setup() {
  Serial.begin(9600);
  celda.begin(DT, SCK);
  Serial.println("Iniciando Balanza.....");

  celda.set_scale(224);
  celda.tare();
  Serial.println("Balanza Lista....");
}

void loop() {
  Serial.print("Valor (gramos): ");
  Serial.println(celda.get_units(10), 1);

  celda.power_down();
  delay(3000);
  celda.power_up();

}
