#pragma once
#include "Dosificacion.h"

// Tipos de prueba manual, independientes del ciclo de preparación de pedidos.
enum ModoBanco : byte {
  B_IDLE, B_DC, B_DC_CICLO, B_PASOS, B_PATRON, B_AG_PATRON, B_CONJUNTO
};

// Coordina pruebas temporizadas de agitador, tornillo y patrones experimentales.
class Banco {
  ModoBanco modo = B_IDLE;
  uint32_t inicio = 0, duracion = 0, pausa = 0, intervalo = 0, on = 0, retardo = 0;
  byte canal = 0, pwm = 0, modoPatron = 0;
  int dirAg = 1;
  AjusteMotor ajuste;
  public:
  bool ocupado() const {
    return modo != B_IDLE;
  }
  void stop(Dosificacion & d) {
    d.outputsOff();
    modo = B_IDLE;
  }

  // Valida y arranca una prueba de agitador de uno o dos sentidos.
  bool dc(Dosificacion & d, byte c, int dir, byte p, uint32_t t, uint32_t pMs, bool ciclo) {
    if (ocupado() || c > 2 || d.ocupada() || !p || !t || t > 60000UL || (dir != 1 && dir != -1) ||
        pMs < 200 || pMs > 30000) return false;
    canal = c;
    dirAg = dir;
    pwm = p;
    duracion = t;
    pausa = pMs;
    inicio = millis();
    modo = ciclo ? B_DC_CICLO : B_DC;
    d.agitadores.set(c, dir, p);
    return true;
  }

  // Valida la prueba del tornillo y limita su duración máxima.
  bool pasos(Dosificacion & d, byte c, int dir, uint32_t n, uint16_t velocidad) {
    if (ocupado() || d.ocupada() || !n || n > 1000000UL || !velocidad || velocidad > 1000 ||
        n > 120UL * velocidad) return false;
    if (!d.eje.start(c, dir, n, velocidad)) return false;
    canal = c;
    inicio = millis();
    modo = B_PASOS;
    return true;
  }

  // Combina pulsos del tornillo con una secuencia configurable de agitación.
  bool patron(Dosificacion & d, byte c, uint32_t n, uint16_t velocidad, int dir, byte p, int agDir, uint32_t activo, uint32_t ciclo,
    uint32_t comienzo, byte tipo, uint32_t pausaMs) {
    if (ocupado() || d.ocupada() || c > 2 || !n || !velocidad || n > 120UL * velocidad ||
        velocidad > 1000 || !p || tipo > 2 ||
      (agDir != 1 && agDir != -1) || activo < 100 || activo > 60000 || ciclo < activo ||
          ciclo > 120000 || comienzo > 120000 || pausaMs < 200 || pausaMs > 30000) return false;
    if ((tipo == 1 && ciclo < activo + pausaMs) || (tipo == 2 && ciclo < 2UL * (activo + pausaMs))) return false;
    if (!d.eje.start(c, dir, n, velocidad)) return false;
    canal = c;
    pwm = p;
    dirAg = agDir;
    on = activo;
    intervalo = ciclo;
    retardo = comienzo;
    modoPatron = tipo;
    pausa = pausaMs;
    inicio = millis();
    modo = B_PATRON;
    return true;
  }

  // Prueba finita: agitación sola o combinada con el tornillo.
  // Los parámetros se validan juntos antes de energizar una salida.
  bool ensayo(Dosificacion & d, byte c, const AjusteMotor & a, bool conjunto) {
    if (ocupado() || d.ocupada() || c > 2 || !a.valida()) return false;
    if (conjunto && (a.retardo * a.pps >= a.pasos * 1000UL ||
        !d.eje.start(c, a.dirTornillo, a.pasos, a.pps))) return false;
    canal = c;
    ajuste = a;
    inicio = millis();
    modo = conjunto ? B_CONJUNTO : B_AG_PATRON;
    return true;
  }

  // Avanza la prueba activa sin bloquear el loop principal del Arduino.
  void tick(Dosificacion & d) {
    if (!ocupado()) return;
    uint32_t t = millis() - inicio;
    if (modo == B_AG_PATRON || modo == B_CONJUNTO) {
      const bool conjunto = modo == B_CONJUNTO;
      const uint32_t espera = conjunto ? ajuste.retardo : 0;
      const uint32_t total = ajuste.patron.intervalo * ajuste.ciclos;
      if ((conjunto && (!d.eje.activo || t > 31000UL)) ||
          (!conjunto && t >= total)) {
        stop(d);
        Serial.println(F("DOSIF DONE"));
        return;
      }
      int dir = 0;
      if (t >= espera && t - espera < total)
        dir = ajuste.patron.sentido(t - espera);
      if (dir) d.agitadores.set(canal, dir, ajuste.pwm);
      else d.agitadores.stop();
      if (conjunto) {
        d.eje.tick();
        if (!d.eje.activo) {
          stop(d);
          Serial.println(F("DOSIF DONE"));
        }
      }
      return;
    }
    if (modo == B_DC || modo == B_DC_CICLO) {
      if (t < duracion) d.agitadores.set(canal, dirAg, pwm);
      else if (modo == B_DC_CICLO && t < duracion + pausa) d.agitadores.stop();
      else if (modo == B_DC_CICLO && t < 2UL * duracion + pausa) d.agitadores.set(canal, -dirAg, pwm);
      else {
        stop(d);
        Serial.println(F("DOSIF DONE"));
      }
      return;
    }
    if (t > 125000UL) {
      stop(d);
      Serial.println(F("ERROR: BANCO_TIMEOUT"));
      return;
    }
    if (modo == B_PATRON) {
      int dir = 0;
      if (t >= retardo) {
        uint32_t local = t - retardo, f = local % intervalo;
        if (modoPatron == 1 && f < on) dir = (local / intervalo) % 2 ? -dirAg: dirAg;
        else if (modoPatron == 2) {
          if (f < on) dir = dirAg;
          else if (f >= on + pausa && f < 2UL * on + pausa) dir = -dirAg;
        }
        else if (modoPatron == 0 && f < on) dir = dirAg;
      }
      if (dir) d.agitadores.set(canal, dir, pwm);
      else d.agitadores.stop();
    }
    d.eje.tick();
    if (!d.eje.activo) {
      stop(d);
      Serial.print(F("DOSIF X_DONE "));
      Serial.println(d.eje.emitidos);
    }
  }
};
