#pragma once
#include <Arduino.h>

// Patrón de movimiento: 0 fijo, 1 alterna por activación, 2 ambos sentidos por ciclo.
// Todos los tiempos se expresan en ms. La inversión exige al menos 200 ms sin PWM.
struct PatronAgitacion {
  byte modo = 2;
  int direccion = 1;
  uint32_t on = 5000, intervalo = 11000, pausa = 500;

  bool valida() const {
    if (modo > 2 || (direccion != 1 && direccion != -1) ||
        on < 100 || on > 60000 || pausa < 200 || pausa > 30000 ||
        intervalo < on || intervalo > 120000) return false;
    if (modo == 1 && intervalo < on + pausa) return false;
    if (modo == 2 && intervalo < 2UL * (on + pausa)) return false;
    return true;
  }

  int sentido(uint32_t tiempo) const {
    const uint32_t fase = tiempo % intervalo;
    if (modo == 1 && fase < on)
      return (tiempo / intervalo) % 2 ? -direccion : direccion;
    if (modo == 2) {
      if (fase < on) return direccion;
      if (fase >= on + pausa && fase < 2UL * on + pausa) return -direccion;
    }
    if (modo == 0 && fase < on) return direccion;
    return 0;
  }
};

// Preferencias de ensayo por sabor. No equivalen a un perfil de masa calibrado.
struct AjusteMotor {
  PatronAgitacion patron;
  int dirTornillo = 1;
  byte pwm = 100, ciclos = 1;
  uint32_t retardo = 0, pasos = 400;
  uint16_t spr = 200, pps = 200;

  AjusteMotor() {
    patron.modo = 0;
    patron.on = 3000;
    patron.intervalo = 3500;
  }

  bool valida() const {
    return patron.valida() && pwm > 0 && ciclos >= 1 && ciclos <= 20 &&
      patron.intervalo <= 60000UL / ciclos && retardo <= 30000 &&
      (dirTornillo == 1 || dirTornillo == -1) && pasos >= 1 &&
      pasos <= 100000 && spr >= 1 && spr <= 10000 &&
      pps >= 1 && pps <= 1000 && pasos <= 30UL * pps;
  }
};
