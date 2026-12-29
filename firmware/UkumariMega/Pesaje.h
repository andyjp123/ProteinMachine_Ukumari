#pragma once
#include <HX711.h>
#include <math.h>
#include "Pines.h"

// Adquisición HX711: conversión ADC a gramos, tara, ventana móvil y vigencia de lecturas.
class Pesaje {
  HX711 hx;
  float factor = 0; // calibración física explícita; el 224 del banco no se presupone
  long offset = 0;
  double sumaTara = 0;
  byte nTara = 0, n = 0, indice = 0;
  float muestras[10] = {};
  uint32_t ultima = 0, inicioTara = 0, ultimaLectura = 0;
  long rawUltima = 0;
  bool rawOk = false;
  bool taraOk = false, taring = false, hayLectura = false;
  public:
  float instant = 0, promedio = 0;
  void begin() {
    hx.begin(Pines::HX_DT, Pines::HX_SCK);
  }

  // Aceptar un factor físico válido; invalida la tara y las lecturas anteriores.
  bool calibrar(float f) {
    if (!isfinite(f) || fabs(f) < 0.01f || fabs(f) > 1000000.0f) return false;
    factor = f;
    taraOk = false;
    taring = false;
    hayLectura = false;
    invalidar();
    return true;
  }
  bool calibrado() const {
    return factor != 0;
  }
  bool tarado() const {
    return taraOk;
  }
  bool tarando() const {
    return taring;
  }
  float escala() const {
    return factor;
  }
  bool rawValida() const {
    return rawOk && (uint32_t)(millis() - ultimaLectura) <= 300;
  }
  long rawActual() const {
    return rawUltima;
  }
  void invalidar() {
    n = indice = 0;
  }

  // Inicia una tara no bloqueante que promedia diez conversiones del HX711.
  bool tare() {
    if (!calibrado() || taring) return false;
    taraOk = false;
    taring = true;
    hayLectura = false;
    nTara = 0;
    sumaTara = 0;
    inicioTara = millis();
    invalidar();
    return true;
  }

  // La masa solo es vigente con tara realizada y una lectura de menos de 300 ms.
  bool fresh() const {
    return taraOk && hayLectura && (uint32_t)(millis() - ultima) <= 300;
  }
  bool completa() const {
    return fresh() && n == 10;
  }

  // Promedia hasta tres muestras para estimar la ganancia durante la alimentación.
  float mediaReciente() const {
    byte k = n < 3 ? n : 3;
    if (!k) return instant;
    float suma = 0;
    for (byte i = 0; i < k; i++) suma += muestras[(indice + 9 - i) % 10];
    return suma / k;
  }

  // Comprueba el rango máximo de una ventana completa de diez muestras.
  bool estable(float maxRango = 1.0f) const {
    if (!completa()) return false;
    float lo = muestras[0], hi = lo;
    for (byte i = 1; i < 10; i++) {
      if (muestras[i] < lo) lo = muestras[i];
      if (muestras[i] > hi) hi = muestras[i];
    }
    return hi - lo <= maxRango;
  }
  // Umbral configurable para recipiente; no representa sensor de seguridad certificado.
  bool vaso(float umbral) const {
    return fresh() && instant > umbral;
  }
  bool vacio(float umbral) const {
    return estable(2.0f) && fabs(promedio) < umbral;
  }

  // Lee a intervalos de al menos 100 ms, si el HX711 está listo; controla tara y saturación.
  void tick() {
    uint32_t now = millis();
    if (taring && (uint32_t)(now - inicioTara) > 5000) {
      taring = false;
      taraOk = false;
      invalidar();
      Serial.println(F("DOSIF TARE FAILED"));
    }
    if ((uint32_t)(now - ultimaLectura) < 100 || !hx.is_ready()) return;
    ultimaLectura = now;
    long raw = hx.read(); // una lectura solo cuando DOUT indica disponible
    if (raw <= -8388608L || raw >= 8388607L) {
      rawOk = false;
      bool alerta = taraOk || taring;
      taraOk = taring = false;
      invalidar();
      if (alerta) Serial.println(F("DOSIF HX SATURATED"));
      return;
    }
    rawUltima = raw;
    rawOk = true;
    if (taring) {
      sumaTara += raw;
      if (++nTara == 10) {
        offset = (long)(sumaTara / 10.0);
        taraOk = true;
        taring = false;
        invalidar();
        Serial.println(F("DOSIF TARE DONE"));
      }
      return;
    }
    if (!taraOk) return;
    instant = (raw - offset) / factor;
    ultima = now;
    hayLectura = true;
    if (n < 10) n++;
    muestras[indice] = instant;
    indice = (indice + 1) % 10;
    float s = 0;
    for (byte i = 0; i < n; i++) s += muestras[i];
    promedio = s / n;
  }
};
