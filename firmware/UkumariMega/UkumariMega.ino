/*
  UKUMARI_MEGA_V2_AGUA - Firmware conjunto de banco para Mega 2560.
  Las dos aplicaciones Python originales y los dos sketches originales se conservan.
  115200 baudios, comandos delimitados por LF. Ver PROTOCOLO.md.
  IMPORTANTE: CONFIGURACION INICIAL BLOQUEADA. Verificar pinout real (shield
  personalizado), PWM comun D44, polaridades y salidas sin potencia, y después habilitar Pines.h.
  Ningún perfil de dosis se activa por defecto: calibrar cada ingrediente.
*/
#include "Ciclo.h"
#include "Memoria.h"
#include <stdlib.h>
#include <string.h>
#include <errno.h>

// Estado único del equipo y búfer de recepción serie (una línea ASCII por comando).
Maquina m;
char buffer[192];
byte usado = 0;
bool desborde = false;
byte canalAdmin = 0;
uint16_t pasosVuelta[3] = {200, 200, 200}; // solo para traducir comandos/telemetría
uint32_t ultimoContador = 0, ultAct = 0;
AjusteMotor ajustesMotor[3];
struct AjusteCarro {
  int pwm = 135;
  byte invertir = 1;
};

// El estado ARM y la tara nunca se restauran desde memoria.
void cargarAjustes() {
  float factor = 0;
  if (Memoria::cargar(Memoria::FACTOR, factor)) m.peso.calibrar(factor);
  AjusteCarro carro;
  if (Memoria::cargar(Memoria::CARRO, carro) &&
      carro.pwm >= 1 && carro.pwm <= 255 && carro.invertir <= 1) {
    m.carro.pwmObjetivo = carro.pwm;
    m.carro.invertir = carro.invertir;
  } else if (Memoria::tieneDatos(Memoria::CARRO)) {
    m.configCarroValida = false;
    Serial.println(F("ERROR: CFG_CARRO_DANADA; revisar y guardar transporte antes de ARM"));
  }
  // Registro nuevo: actualizar el firmware no invalida la polaridad ni el PWM guardados.
  uint16_t segundos = 0;
  if (Memoria::cargar(Memoria::TRAMO, segundos) && segundos >= 1 && segundos <= 60) {
    m.carro.limiteTramoS = segundos;
  } else if (Memoria::tieneDatos(Memoria::TRAMO)) {
    m.configTramoValida = false;
    Serial.println(F("ERROR: CFG_TRAMO_DANADA; guardar tiempo entre sensores antes de ARM"));
  }
  for (byte c = 0; c < 3; ++c) {
    AjusteMotor motor;
    if (Memoria::cargar(Memoria::MOTOR_X + c, motor) && motor.valida()) {
      ajustesMotor[c] = motor;
      pasosVuelta[c] = motor.spr;
    }
    Perfil p;
    if (Memoria::cargar(Memoria::PERFIL_X + c, p)) m.dosis.configurar(c, p);
  }
}

bool guardarCarro(int pwm, bool invertir) {
  AjusteCarro nuevo;
  nuevo.pwm = pwm;
  nuevo.invertir = invertir;
  if (!Memoria::guardar(Memoria::CARRO, nuevo)) return false;
  m.carro.pwmObjetivo = pwm;
  m.carro.invertir = invertir;
  m.configCarroValida = true;
  return true;
}

void err(const __FlashStringHelper * s) {
  Serial.print(F("ERROR: "));
  Serial.println(s);
}
bool iguales(const char * a, const char * b) {
  return a && b && !strcmp(a, b);
}

// Validación estricta de números enteros antes de ejecutar una orden serie.
bool entero(const char * s, long & v, long lo, long hi) {
  if (!s || !* s) return false;
  char * end;
  errno = 0;
  v = strtol(s, & end, 10);
  return !errno && !* end && v >= lo && v <= hi;
}

// Validación de números reales finitos y dentro de sus límites.
bool decimal(const char * s, float & v, float lo, float hi) {
  if (!s || !* s) return false;
  char * end;
  errno = 0;
  v = (float) strtod(s, & end);
  return !errno && !* end && isfinite(v) && v >= lo && v <= hi;
}
bool direccion(const char * s, long & v) {
  return entero(s, v, -1, 1) && v != 0;
}

// Traduce las estaciones 4, 3 y 2 a los canales X, Y y Z (índices 0, 1 y 2).
bool canal(const char * s, byte & c) {
  long est;
  if (!entero(s, est, 2, 4)) return false;
  c = 4 - est;
  return true;
}

// Decodifica una configuración integral por canal sin aceptar órdenes arbitrarias.
bool leerAjuste(char ** a, byte n, byte & c, AjusteMotor & ajuste) {
  // estación dirT dirAg pwm modo on intervalo pausa ciclos retardo pasos spr pps
  if (n != 13 || !canal(a[0], c)) return false;
  long dt, da, pwm, modo, on, intervalo, pausa, ciclos, retardo, pasos, spr, pps;
  if (!direccion(a[1], dt) || !direccion(a[2], da) ||
      !entero(a[3], pwm, 1, 255) || !entero(a[4], modo, 0, 2) ||
      !entero(a[5], on, 100, 60000) || !entero(a[6], intervalo, 100, 60000) ||
      !entero(a[7], pausa, 200, 30000) || !entero(a[8], ciclos, 1, 20) ||
      !entero(a[9], retardo, 0, 30000) || !entero(a[10], pasos, 1, 100000) ||
      !entero(a[11], spr, 1, 10000) || !entero(a[12], pps, 1, 1000)) return false;
  ajuste.dirTornillo = dt;
  ajuste.patron.direccion = da;
  ajuste.pwm = pwm;
  ajuste.patron.modo = modo;
  ajuste.patron.on = on;
  ajuste.patron.intervalo = intervalo;
  ajuste.patron.pausa = pausa;
  ajuste.ciclos = ciclos;
  ajuste.retardo = retardo;
  ajuste.pasos = pasos;
  ajuste.spr = spr;
  ajuste.pps = pps;
  return ajuste.valida();
}

// Registro independiente: conserva compatibilidad con CONFIG y MOTORCFG anteriores.
void estadoTramo() {
  Serial.print(F("TRAVELCFG:"));
  Serial.print(m.carro.limiteTramoS);
  Serial.print(',');
  Serial.println(m.configTramoValida ? 1 : 0);
}

// La configuración confirmada se reporta junto al estado; no se inventa desde la web.
void ajustesEstado() {
  Serial.print(F("CONFIG:"));
  Serial.print(m.peso.escala(), 6);
  Serial.print(',');
  Serial.print(m.carro.pwmObjetivo);
  Serial.print(',');
  Serial.println(m.carro.invertir ? 1 : 0);
  for (byte c = 0; c < 3; ++c) {
    const AjusteMotor & a = ajustesMotor[c];
    Serial.print(F("MOTORCFG:"));
    Serial.print(c);
    Serial.print(',');
    Serial.print(a.dirTornillo);
    Serial.print(',');
    Serial.print(a.patron.direccion);
    Serial.print(',');
    Serial.print(a.pwm);
    Serial.print(',');
    Serial.print(a.patron.modo);
    Serial.print(',');
    Serial.print(a.patron.on);
    Serial.print(',');
    Serial.print(a.patron.intervalo);
    Serial.print(',');
    Serial.print(a.patron.pausa);
    Serial.print(',');
    Serial.print(a.ciclos);
    Serial.print(',');
    Serial.print(a.retardo);
    Serial.print(',');
    Serial.print(a.pasos);
    Serial.print(',');
    Serial.print(a.spr);
    Serial.print(',');
    Serial.println(a.pps);
  }
}

// Perfil automático completo, separado del ajuste de ensayos manuales.
void estadoPerfil(byte c) {
  const Perfil & p = m.dosis.perfiles[c];
  const PatronAgitacion ag = p.patron();
  Serial.print(F("DOSECFG:"));
  Serial.print(c); Serial.print(',');
  Serial.print((byte)p.modo); Serial.print(',');
  Serial.print(p.objetivo, 6); Serial.print(',');
  Serial.print(p.corte, 6); Serial.print(',');
  Serial.print(p.tolerancia, 6); Serial.print(',');
  Serial.print(p.limite); Serial.print(',');
  Serial.print(p.cola); Serial.print(',');
  Serial.print(p.velocidad); Serial.print(',');
  Serial.print(p.previos); Serial.print(',');
  Serial.print(p.direccion); Serial.print(',');
  Serial.print(p.pwm); Serial.print(',');
  Serial.print(ag.modo); Serial.print(',');
  Serial.print(ag.direccion); Serial.print(',');
  Serial.print(ag.on); Serial.print(',');
  Serial.print(ag.pausa); Serial.print(',');
  Serial.println(ag.intervalo);
}

// Copiar solamente orientación y patrón; no modificar la masa ni los límites.
void copiarMotorPerfil(Perfil & p, const AjusteMotor & a) {
  p.direccion = a.dirTornillo;
  p.pwm = a.pwm;
  p.on = a.patron.on;
  p.pausa = a.patron.pausa;
  p.modoAg = a.patron.modo;
  p.dirAg = a.patron.direccion;
  p.intervaloAg = a.patron.intervalo;
}

// Guardar solo en reposo y desarmado. No se ordena ningún movimiento.
void configurarMotor(char ** a, byte n) {
  if (!m.libre() || m.armado || n < 1) {
    err(F("CFG_REQUIERE_STOP"));
    return;
  }
  if (iguales(a[0], "CAR") && n == 3) {
    long pwm, invertir;
    if (entero(a[1], pwm, 1, 255) && entero(a[2], invertir, 0, 1) &&
        guardarCarro(pwm, invertir)) {
      Serial.println(F("CFG CAR OK"));
      ajustesEstado();
      return;
    }
  } else if (iguales(a[0], "TRAVEL") && n == 2) {
    long segundos;
    if (entero(a[1], segundos, 1, 60) &&
        Memoria::guardar(Memoria::TRAMO, (uint16_t) segundos)) {
      m.carro.limiteTramoS = segundos;
      m.configTramoValida = true;
      Serial.println(F("CFG TRAVEL OK"));
      estadoTramo();
      return;
    }
  } else if (iguales(a[0], "MOTOR")) {
    byte c;
    AjusteMotor nuevo;
    if (leerAjuste(a + 1, n - 1, c, nuevo) &&
        Memoria::guardar(Memoria::MOTOR_X + c, nuevo)) {
      ajustesMotor[c] = nuevo;
      Serial.print(F("CFG MOTOR OK "));
      Serial.println(4 - c);
      ajustesEstado();
      return;
    }
  } else if (iguales(a[0], "DOSE") && n == 10) {
    // CFG DOSE estación modo objetivo corte tolerancia límite cola pps previos
    byte c;
    long modo, limite, cola, pps, previos;
    float objetivo, corte, tolerancia;
    if (canal(a[1], c) && entero(a[2], modo, 1, 2) &&
        decimal(a[3], objetivo, 0.1f, 500) && decimal(a[4], corte, 0.01f, 500) &&
        decimal(a[5], tolerancia, 0.01f, 500) &&
        entero(a[6], limite, 1, 1000000) && entero(a[7], cola, 0, 1000000) &&
        entero(a[8], pps, 1, 1000) && entero(a[9], previos, 0, 10) &&
        (modo == GIW || cola == 0)) {
      Perfil p = m.dosis.perfiles[c];
      // Perfil nuevo: partir del patrón/giros de ensayo ya guardados.
      // Perfil existente: conservar su orientación/PWM/patrón calibrados.
      if (!m.dosis.calibrada(c)) copiarMotorPerfil(p, ajustesMotor[c]);
      p.modo = (ModoDosis) modo;
      p.objetivo = objetivo;
      p.corte = corte;
      p.tolerancia = tolerancia;
      p.limite = limite;
      p.cola = cola;
      p.velocidad = pps;
      p.previos = previos;
      if (m.dosis.valida(p) && Memoria::guardar(Memoria::PERFIL_X + c, p)) {
        m.dosis.configurar(c, p);
        Serial.print(F("CFG DOSE OK "));
        Serial.println(4 - c);
        estadoPerfil(c);
        return;
      }
    }
  } else if (iguales(a[0], "APPLY") && n == 2) {
    byte c;
    if (canal(a[1], c) && m.dosis.calibrada(c)) {
      Perfil p = m.dosis.perfiles[c];
      copiarMotorPerfil(p, ajustesMotor[c]);
      if (m.dosis.valida(p) && Memoria::guardar(Memoria::PERFIL_X + c, p)) {
        m.dosis.configurar(c, p);
        Serial.print(F("CFG APPLY OK "));
        Serial.println(4 - c);
        estadoPerfil(c);
        return;
      }
    }
  }
  err(F("CFG_RANGO_PERFIL_O_MEMORIA"));
}

// Telemetría DOSIF XCOUNT: pulsos emitidos, pasos/vuelta y objetivo.
void contador() {
  Serial.print(F("DOSIF XCOUNT "));
  Serial.print(millis());
  Serial.print(' ');
  Serial.print(m.dosis.eje.emitidos);
  Serial.print(' ');
  Serial.print(pasosVuelta[m.dosis.eje.canal >= 0 ? m.dosis.eje.canal: canalAdmin]);
  Serial.print(' ');
  Serial.println(m.dosis.eje.objetivo);
}
// Salidas comandadas, no realimentación de giro/caudal.
void actuadores() {
  Serial.print(F("ACT:"));
  Serial.print(Pines::VERIFICADO && m.configCarroValida && m.configTramoValida ? 1 : 0);
  Serial.print(',');
  Serial.print(digitalRead(Pines::BOMBA) == HIGH ? 1 : 0);
  Serial.print(',');
  Serial.print(m.carro.pwmSalida());
  Serial.print(',');
  Serial.print(m.carro.sentidoSalida());
  Serial.print(',');
  Serial.print((int) m.dosis.agitadores.canal);
  Serial.print(',');
  Serial.print(m.dosis.agitadores.pwmActual);
  Serial.print(',');
  Serial.print(m.dosis.agitadores.sentido);
  Serial.print(',');
  Serial.print((int) m.dosis.eje.canal);
  Serial.print(',');
  Serial.print(m.dosis.eje.activo ? 1 : 0);
  Serial.print(',');
  Serial.print(m.dosis.eje.sentido);
  Serial.print(',');
  Serial.print(m.dosis.eje.emitidos);
  Serial.print(',');
  Serial.print(m.dosis.eje.objetivo);
  Serial.print(',');
  Serial.print(pasosVuelta[m.dosis.eje.canal >= 0 ? m.dosis.eje.canal: canalAdmin]);
  Serial.print(',');
  Serial.println(m.dosis.eje.activo && m.dosis.eje.periodo ? 1000000UL / m.dosis.eje.periodo: 0);
  Serial.print(F("WEIGHT:"));
  Serial.print(m.peso.rawValida() ? 1 : 0);
  Serial.print(',');
  Serial.print(m.peso.rawActual());
  Serial.print(',');
  Serial.print(m.peso.calibrado() ? 1 : 0);
  Serial.print(',');
  Serial.println(m.peso.tarando() ? 1 : 0);
}

// Reporta el estado de la máquina, ARM, banco, tara y perfiles de los tres sabores.
void estado() {
  Serial.print(F("STATE UKUMARI_MEGA_V2_AGUA "));
  Serial.print((int) m.etapa);
  Serial.print(' ');
  Serial.print(m.armado ? 1 : 0);
  Serial.print(' ');
  Serial.print(m.banco.ocupado() ? 1 : 0);
  Serial.print(' ');
  Serial.print(m.dosis.ocupada() ? 1 : 0);
  Serial.print(' ');
  Serial.println(m.peso.tarado() ? 1 : 0);
  for (byte c = 0; c < 3; c++) {
    Serial.print(F("PROFILE "));
    Serial.print(4 - c);
    Serial.print(' ');
    Serial.print((int) m.dosis.perfiles[c].modo);
    Serial.print(' ');
    Serial.println(m.dosis.perfiles[c].objetivo, 2);
  }
  estadoTramo();
  Serial.println(F("EXP CAP 1"));
  if (m.libre()) {
    ajustesEstado();
    for (byte c = 0; c < 3; ++c) estadoPerfil(c);
  }
}

// Decodifica y valida los campos de perfil GIW o TURNS antes de guardarlos.
void configurar(char **a, byte n) {
  // DOSIF CONF estacion GIW target cutoff max_feed tail speed dir pwm previos on pausa tolerancia
  // DOSIF CONF estacion TURNS target pasos speed dir pwm previos on pausa tolerancia
  if (!m.libre() || n < 3) {
    err(F("CONF_OCUPADO_O_FORMATO"));
    return;
  }
  byte c;
  Perfil p;
  long limit, tail = 0, speed, dir, pwm, pre, on, pause;
  if (!canal(a[1], c)) {
    err(F("ESTACION_INVALIDA"));
    return;
  }
  bool giw = iguales(a[2], "GIW"), turns = iguales(a[2], "TURNS");
  if (giw && n == 14) {
    if (!decimal(a[3], p.objetivo, 0.1f, 500) || !decimal(a[4], p.corte, 0.01f, 500) ||
      !entero(a[5], limit, 1, 1000000) || !entero(a[6], tail, 0, 1000000) || !entero(a[7], speed, 1, 1000) ||
      !direccion(a[8], dir) || !entero(a[9], pwm, 1, 255) || !entero(a[10], pre, 0, 10) ||
      !entero(a[11], on, 100, 60000) || !entero(a[12], pause, 200, 30000) || !decimal(a[13], p.tolerancia, 0.01f, 500)) {
      err(F("CONF_RANGO"));
      return;
    }
  } else if (turns && n == 12) {
    if (!decimal(a[3], p.objetivo, 0.1f, 500) || !entero(a[4], limit, 1, 1000000) ||
      !entero(a[5], speed, 1, 1000) || !direccion(a[6], dir) || !entero(a[7], pwm, 1, 255) ||
      !entero(a[8], pre, 0, 10) || !entero(a[9], on, 100, 60000) || !entero(a[10], pause, 200, 30000) ||
      !decimal(a[11], p.tolerancia, 0.01f, 500)) {
      err(F("CONF_RANGO"));
      return;
    }
  } else {
    err(F("CONF_FORMATO"));
    return;
  }
  p.modo = giw ? GIW : VUELTAS;
  p.limite = limit;
  p.cola = tail;
  p.velocidad = speed;
  p.direccion = dir;
  p.pwm = pwm;
  p.previos = pre;
  p.on = on;
  p.pausa = pause;
  if (!m.dosis.valida(p) || !Memoria::guardar(Memoria::PERFIL_X + c, p) ||
      !m.dosis.configurar(c, p)) {
    err(F("CONF_INVALIDA"));
    return;
  }
  Serial.print(F("DOSIF PROFILE OK "));
  Serial.println(4 - c);
}

// Despacha el protocolo DOSIF de diagnóstico, configuración y ensayos acotados.
void dosif(char **a, byte n) {
  if (n < 1) {
    err(F("DOSIF_FORMATO"));
    return;
  }
  if (iguales(a[0], "HELLO") && n == 1) {
    Serial.println(F("DOSIF READY UKUMARI_MEGA_V2_AGUA"));
    Serial.println(F("DOSIF CAP MULTI GIW TURNS"));
    estado();
    return;
  }
  if (iguales(a[0], "STATUS") && n == 1) {
    estado();
    contador();
    return;
  }
  if (iguales(a[0], "PING") && n == 1) {
    m.heartbeat();
    Serial.println(F("DOSIF PONG"));
    return;
  }
  if (iguales(a[0], "STOP") && n == 1) {
    m.stop();
    return;
  } // paro global deliberadamente
  if (iguales(a[0], "SELECT") && n == 2 && m.libre() && canal(a[1], canalAdmin)) {
    Serial.print(F("DOSIF CHANNEL "));
    Serial.println(4 - canalAdmin);
    return;
  }
  if (iguales(a[0], "CONF")) {
    configurar(a, n);
    return;
  }
  if (iguales(a[0], "RAW") && n == 1) {
    if (!m.peso.rawValida()) {
      err(F("HX_RAW_NO_DISPONIBLE"));
      return;
    }
    Serial.print(F("DOSIF RAW "));
    Serial.println(m.peso.rawActual());
    return;
  }
  if (iguales(a[0], "CAL") && n == 2 && m.libre() && !m.armado) {
    float f;
    if (!decimal(a[1], f, -1000000, 1000000) || fabs(f) < 0.01f ||
        !Memoria::guardar(Memoria::FACTOR, f) || !m.peso.calibrar(f)) {
      err(F("CAL_RANGO"));
      return;
    }
    Serial.print(F("DOSIF CAL "));
    Serial.println(f, 6);
    ajustesEstado();
    return;
  }
  if (iguales(a[0], "TARE") && n == 2 && iguales(a[1], "EMPTY") && m.libre()) {
    // Operador confirma plataforma vacía; bloquear si una tara anterior detecta vaso.
    if (m.presente() || !m.peso.tare()) {
      err(F("TARE_RECHAZADA"));
      return;
    }
    Serial.println(F("DOSIF TARE START"));
    return;
  }
  // Banco experimental: todos los parámetros viajan en una única orden.
  // No cambia la EEPROM, el perfil de receta ni los ajustes del motor.
  if (iguales(a[0], "EXP") && n == 19) {
    long id, modo, limite, cola, pps, previos, dt, pwm, ma, da, on, pausa, intervalo, spr;
    byte c;
    Perfil p;
    if (entero(a[1], id, 1, 2147483647L) && canal(a[2], c) &&
        entero(a[3], modo, 1, 2) && decimal(a[4], p.objetivo, 0.1f, 500) &&
        decimal(a[5], p.corte, 0.01f, 500) && decimal(a[6], p.tolerancia, 0.01f, 500) &&
        entero(a[7], limite, 1, 1000000) && entero(a[8], cola, 0, 1000000) &&
        entero(a[9], pps, 1, 1000) && entero(a[10], previos, 0, 10) &&
        direccion(a[11], dt) && entero(a[12], pwm, 1, 255) &&
        entero(a[13], ma, 0, 2) && direccion(a[14], da) &&
        entero(a[15], on, 100, 60000) && entero(a[16], pausa, 200, 30000) &&
        entero(a[17], intervalo, 100, 120000) && entero(a[18], spr, 1, 10000) &&
        (modo == GIW || cola == 0)) {
      p.modo = (ModoDosis)modo; p.limite = limite; p.cola = cola;
      p.velocidad = pps; p.previos = previos; p.direccion = dt;
      p.pwm = pwm; p.modoAg = ma; p.dirAg = da; p.on = on;
      p.pausa = pausa; p.intervaloAg = intervalo;
      if (m.manualExperimento(c, p, (uint32_t)id)) {
        pasosVuelta[c] = spr; // conversión de telemetría, no ajuste persistente
        Serial.print(F("EXP START ")); Serial.println(id);
        return;
      }
    }
    err(F("EXP_NO_LISTO_O_RANGO"));
    return;
  }
  if (iguales(a[0], "DOSE") && n == 2) {
    byte c;
    if (!canal(a[1], c) || !m.manualDosis(c)) {
      err(F("DOSE_NO_LISTO"));
      return;
    }
    return;
  }
  if (iguales(a[0], "XZERO") && n == 1 && m.libre()) {
    m.dosis.eje.emitidos = m.dosis.eje.objetivo = 0;
    contador();
    return;
  }
  if (iguales(a[0], "DCSTOP") || iguales(a[0], "XSTOP")) {
    if (n == 1) {
      m.stop();
      return;
    }
  }
  if (!m.listo()) {
    err(F("DOSIF_NO_LISTO"));
    return;
  }
  // Pruebas atómicas: patrón solo o en paralelo con el tornillo.
  if (iguales(a[0], "TESTPAT") || iguales(a[0], "TESTPAIR")) {
    byte c;
    AjusteMotor ajuste;
    bool conjunto = iguales(a[0], "TESTPAIR");
    if (leerAjuste(a + 1, n - 1, c, ajuste) &&
        m.banco.ensayo(m.dosis, c, ajuste, conjunto)) {
      if (conjunto) pasosVuelta[c] = ajuste.spr;
      Serial.println(F("DOSIF BUSY"));
      return;
    }
    err(F("TEST_PATRON_RECHAZADO"));
    return;
  }
  // Comandos atómicos de banco web: canal y prueba se validan juntos.
  if (iguales(a[0], "TESTDC") && n == 6) {
    byte c;
    long pwm, dir, dur, pause;
    if (canal(a[1], c) && entero(a[2], pwm, 1, 255) && direccion(a[3], dir) && entero(a[4], dur, 100, 10000) &&
        entero(a[5], pause, 200, 30000) &&
      m.banco.dc(m.dosis, c, dir, pwm, dur, pause, false)) {
      Serial.println(F("DOSIF BUSY"));
      return;
    }
    err(F("TESTDC_RECHAZADO"));
    return;
  }
  if (iguales(a[0], "TESTSTEP") && n == 6) {
    byte c;
    long dir, np, speed, spr;
    if (canal(a[1], c) && direccion(a[2], dir) && entero(a[3], np, 1, 100000) && entero(a[4], speed, 1, 1000) &&
        entero(a[5], spr, 1, 10000) &&
      np <= 30L * speed && m.banco.pasos(m.dosis, c, dir, np, speed)) {
      pasosVuelta[c] = spr;
      Serial.println(F("DOSIF X_BUSY"));
      return;
    }
    err(F("TESTSTEP_RECHAZADO"));
    return;
  }
  // Pruebas manuales acotadas. Requieren protecciones fijas verificadas y PING.
  if ((iguales(a[0], "RUN") || iguales(a[0], "CYCLE")) && n == 5) {
    long pwm, dir, dur, pause;
    if (entero(a[1], pwm, 1, 255) && direccion(a[2], dir) && entero(a[3], dur, 100, 60000) &&
        entero(a[4], pause, 200, 30000) &&
      m.banco.dc(m.dosis, canalAdmin, dir, pwm, dur, pause, iguales(a[0], "CYCLE"))) {
      Serial.println(F("DOSIF BUSY"));
      return;
    }
  } else if (iguales(a[0], "XRUN") && n == 6) {
    long modo, dir, nPasos, speed, spr;
    // modo 1 limitado a 120 s; no movimiento indefinido.
    if (entero(a[1], modo, 0, 1) && direccion(a[2], dir) && entero(a[3], nPasos, 1, 1000000) &&
      entero(a[4], speed, 1, 1000) && entero(a[5], spr, 1, 10000)) {
      if (modo == 1) nPasos = 120L * speed;
      if (m.banco.pasos(m.dosis, canalAdmin, dir, nPasos, speed)) {
        pasosVuelta[canalAdmin] = spr;
        Serial.println(F("DOSIF X_BUSY"));
        return;
      }
    }
  } else if (iguales(a[0], "PAT") && n == 13) {
    long v[12];
    for (byte i = 0; i < 12; i++) if (!entero(a[i + 1], v[i], -1, 1000000)) {
      err(F("PAT_RANGO"));
      return;
    }
    // Conserva los 12 argumentos del patrón anterior; si agitador deshabilitado, solo tornillo.
    if (v[0] > 0 && v[1] >= 1 && v[1] <= 1000 && (v[2] == 1 || v[2] == -1) && v[3] >= 0 && v[3] <= 255 &&
      (v[4] == 1 || v[4] == -1) && v[5] >= 100 && v[6] >= v[5] && v[7] >= 0 && (v[8] == 0 ||
          v[8] == 1) && v[9] >= 0 && v[9] <= 2 && v[10] >= 200 && v[10] <= 30000 && v[11] >= 1 &&
          v[11] <= 10000) {
      bool ok = v[8] ? m.banco.patron(m.dosis, canalAdmin, v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], v[9], v[10]):
      m.banco.pasos(m.dosis, canalAdmin, v[2], v[0], v[1]);
      if (ok) {
        pasosVuelta[canalAdmin] = v[11];
        Serial.print(F("DOSIF P_START "));
        Serial.println(millis());
        return;
      }
    }
  }
  // No se acepta GDOSE/FEEDOFF del controlador anterior: el corte se ejecuta aquí.
  err(F("DOSIF_CMD_O_RANGO"));
}

// Separa los argumentos de cada línea y despacha las órdenes de nivel máquina.
void comando(char * line) {
  char * a[20];
  byte n = 0;
  char * t = strtok(line, " ");
  while (t && n < 20) {
    a[n++] = t;
    t = strtok(NULL, " ");
  }
  if (t || !n) {
    err(F("FORMATO"));
    return;
  }
  if (iguales(a[0], "STOP") && n == 1) {
    m.stop();
    return;
  }
  if (iguales(a[0], "PING") && n == 1) {
    m.heartbeat();
    Serial.println(F("PONG"));
    return;
  }
  if (iguales(a[0], "HELLO") && n == 1) {
    Serial.println(F("READY UKUMARI_MEGA_V2_AGUA"));
    estado();
    return;
  }
  if (iguales(a[0], "STATUS") && n == 1) {
    estado();
    return;
  }
  if (iguales(a[0], "ARM") && n == 1) {
    if (m.arm()) Serial.println(F("ARM OK"));
    else err(F("ARM BLOQUEADO: comprobar pinout, protecciones fijas y estado"));
    return;
  }
  if (iguales(a[0], "CFG")) {
    configurarMotor(a + 1, n - 1);
    return;
  }
  if (iguales(a[0], "DOSIF")) {
    dosif(a + 1, n - 1);
    return;
  }
  if (iguales(a[0], "RETURN_ON") && n == 1 && m.libre()) {
    m.retAuto = true;
    Serial.println(F("Retorno automatico a Estacion 5: ACTIVADO"));
    return;
  }
  if (iguales(a[0], "RETURN_OFF") && n == 1 && m.libre()) {
    m.retAuto = false;
    Serial.println(F("Retorno automatico a Estacion 5: DESACTIVADO"));
    return;
  }
  if (iguales(a[0], "INVERT") && n == 1 && m.libre()) {
    if (!guardarCarro(m.carro.pwmObjetivo, !m.carro.invertir)) {
      err(F("CFG_MEMORIA"));
      return;
    }
    Serial.println(F("Sentido de motor invertido"));
    ajustesEstado();
    return;
  }
  if (iguales(a[0], "SPEED") && n == 2 && m.libre()) {
    long p;
    if (entero(a[1], p, 1, 255)) {
      if (!guardarCarro(p, m.carro.invertir)) {
        err(F("CFG_MEMORIA"));
        return;
      }
      Serial.print(F("PWM objetivo: "));
      Serial.println(p);
      ajustesEstado();
      return;
    }
  }
  if (iguales(a[0], "CUP") && n == 3 && m.libre()) {
    float lleno, vacio;
    if (decimal(a[1], lleno, 1, 2000) && decimal(a[2], vacio, 0.1f, 500) && vacio < lleno) {
      m.umbralVaso = lleno;
      m.umbralVacio = vacio;
      Serial.println(F("CUP OK"));
      return;
    }
  }
  bool ok = false;
  if (iguales(a[0], "RUN") && n == 2) {
    long est;
    if (entero(a[1], est, 2, 4)) ok = m.iniciarPedido(est);
  } else if (iguales(a[0], "HOME") && n == 1) ok = m.home();
  else if (iguales(a[0], "FORWARD") && n == 1) ok = m.manualCarro(1, -1);
  else if (iguales(a[0], "REVERSE") && n == 1) ok = m.manualCarro(5, 1);
  else if (iguales(a[0], "PUMP") && n == 1) ok = m.manualAgua();
  if (!ok) err(F("COMANDO_O_SISTEMA_NO_LISTO"));
}

// Punto de arranque: abre la comunicación a 115200 baudios e inicializa salidas.
void setup() {
  Serial.begin(115200);
  m.begin();
  cargarAjustes();
}

// Ciclo no bloqueante: recepción serie limitada, máquina de estados y telemetría periódica.
void loop() {
  // Límite por iteración para evitar que la recepción serial monopolice el control.
  for (byte i = 0; i < 32 && Serial.available(); i++) {
    char ch = Serial.read();
    if (ch == '\r') continue;
    if (ch == '\n') {
      buffer[usado] = '\0';
      if (!desborde) comando(buffer);
      else err(F("LINE_TOO_LONG"));
      usado = 0;
      desborde = false;
    }
    else if (usado < sizeof (buffer) - 1) buffer[usado++] = ch;
    else desborde = true;
  }
  m.tick();
  if ((uint32_t)(millis() - ultAct) >= 250) {
    ultAct = millis();
    actuadores();
    m.dosis.muestraExperimento(m.peso);
  }
  if (m.dosis.eje.activo && (uint32_t)(millis() - ultimoContador) >= 200) {
    ultimoContador = millis();
    contador();
  }
}
