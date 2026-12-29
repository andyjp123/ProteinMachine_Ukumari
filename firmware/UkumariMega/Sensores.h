#pragma once
#include "Pines.h"

// Centraliza los cinco sensores IR y filtra los cambios breves de lectura.
class Sensores {
  bool muestra[5] = {}, estable[5] = {};
  uint32_t cambia[5] = {};
  public:

  // Configura pull-up y toma el estado inicial de cada entrada activa LOW.
  void begin() {
    for (byte i = 0; i < 5; i++) {
      pinMode(Pines::IR[i], INPUT_PULLUP);
      muestra[i] = estable[i] = digitalRead(Pines::IR[i]) == Pines::ACTIVE_IR;
      cambia[i] = millis();
    }
  }

  // Acepta un cambio únicamente después de 15 ms sin variación.
  void tick() {
    uint32_t now = millis();
    for (byte i = 0; i < 5; i++) {
      bool val = digitalRead(Pines::IR[i]) == Pines::ACTIVE_IR;
      if (val != muestra[i]) {
        muestra[i] = val;
        cambia[i] = now;
      }
      if ((uint32_t)(now - cambia[i]) >= 15) estable[i] = val;
    }
  }

  // Consulta una estación numerada entre 1 y 5 (índice interno de 0 a 4).
  bool en(byte est) const {
    return est >= 1 && est <= 5 && estable[est - 1];
  }

  // Cuenta detecciones simultáneas para identificar posiciones contradictorias.
  byte cantidad() const {
    byte n = 0;
    for (byte i = 0; i < 5; i++) n += estable[i];
    return n;
  }
};
