#pragma once
#include "Actuadores.h"
#include "Sensores.h"

enum EstadoCarro : byte {
  C_IDLE, C_MOVIENDO, C_LLEGADO, C_ERROR
};

// Control del carro: destino por IR, polaridad lógica, rampa PWM y tiempo máximo entre detecciones válidas.
class Transporte {
  MotorDC motor {
    Pines::CARRO_PWM, Pines::CARRO_IN1, Pines::CARRO_IN2
  };
  uint32_t inicioTramo = 0, ultimaRampa = 0;
  byte destino = 0, ultimaEstacion = 0;
  int dir = 0;
  public:
  EstadoCarro estado = C_IDLE;
  bool invertir = true; // mismo valor inicial del firmware anterior, verificar físicamente
  int pwmObjetivo = 135, pwmActual = 0;
  // Segundos enteros, configurables solo con el equipo detenido y desarmado.
  uint16_t limiteTramoS = 15;
  bool tiempoAgotado = false;
  int pwmSalida() const {
    return motor.pwmActual;
  }
  int sentidoSalida() const {
    return motor.sentido;
  }
  void begin() {
    motor.begin();
  }

  // Reserva destino y sentido; si ya está en el destino, no inicia el motor.
  bool mover(byte d, int direccion, const Sensores & s) {
    if (estado == C_MOVIENDO || d < 1 || d > 5 || (direccion != 1 && direccion != -1) ||
        !Pines::VERIFICADO || s.cantidad() > 1) return false;
    destino = d;
    dir = direccion;
    inicioTramo = ultimaRampa = millis();
    ultimaEstacion = 0;
    tiempoAgotado = false;
    // La estación de partida no puede renovar el plazo por permanecer activa
    // o por volver a detectarse al salir de ella.
    for (byte i = 1; i <= 5; ++i) if (s.en(i)) ultimaEstacion = i;
    pwmActual = 0;
    motor.stop();
    if (s.en(d)) {
      estado = C_LLEGADO;
      return true;
    }
    estado = C_MOVIENDO;
    return true;
  }

  // Cancela el movimiento y limpia la rampa; no queda un viaje pendiente de reanudación.
  void stop() {
    motor.stop();
    pwmActual = 0;
    tiempoAgotado = false;
    estado = C_IDLE;
  }

  // Retira la salida y deja una indicación de error para el ciclo principal.
  void error(bool porTiempo = false) {
    stop();
    tiempoAgotado = porTiempo;
    estado = C_ERROR;
  }

  // Controla llegada, conflicto de sensores, plazo por tramo y rampa PWM cada 12 ms.
  void tick(const Sensores & s) {
    if (estado != C_MOVIENDO) return;
    uint32_t now = millis();
    if (!Pines::VERIFICADO || s.cantidad() > 1) {
      error();
      return;
    }
    // Comprobar el plazo ANTES de aceptar una detección tardía.
    if ((uint32_t)(now - inicioTramo) >= (uint32_t)limiteTramoS * 1000UL) {
      error(true);
      return;
    }
    if (s.en(destino)) {
      stop();
      estado = C_LLEGADO;
      return;
    }
    // No seguir contra un extremo si se alcanzó un extremo diferente al esperado.
    if ((dir < 0 && s.en(1)) || (dir > 0 && s.en(5))) {
      error();
      return;
    }
    // Solo una estación nueva, en el sentido de avance y antes del destino,
    // renueva el plazo. Un IR fijo, repetido o detrás del carro no lo prolonga.
    // La numeración monótona limita el número de renovaciones por viaje.
    for (byte i = 1; i <= 5; ++i) {
      if (!s.en(i) || i == ultimaEstacion) continue;
      bool avance = !ultimaEstacion || (dir < 0 ? i < ultimaEstacion : i > ultimaEstacion);
      bool antesDestino = dir < 0 ? i > destino : i < destino;
      if (!antesDestino) {
        error(); // el carro pasó el destino sin detectarlo
        return;
      }
      if (avance) {
        ultimaEstacion = i;
        inicioTramo = now;
      }
    }
    if ((uint32_t)(now - ultimaRampa) >= 12) {
      ultimaRampa = now;
      if (pwmActual < pwmObjetivo) pwmActual++;
      else if (pwmActual > pwmObjetivo) pwmActual--;
      // El firmware anterior usaba IN1 HIGH para avance antes de invertir.
      int salidaDir = (dir < 0 ? 1 : -1) * (invertir ? -1: 1);
      motor.set(salidaDir, pwmActual);
    }
  }
};
