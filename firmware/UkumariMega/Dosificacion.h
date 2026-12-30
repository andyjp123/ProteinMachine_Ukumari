#pragma once
#include "Actuadores.h"
#include "Pesaje.h"
#include "Patron.h"

enum ModoDosis : byte {
  SIN_CALIBRAR, GIW, VUELTAS
};

// Parámetros independientes por ingrediente: gramos, pulsos, sentido, PWM y tiempos en ms.
struct Perfil {
  ModoDosis modo = SIN_CALIBRAR;
  float objetivo = 25, corte = 25, tolerancia = 1;
  uint32_t limite = 0, cola = 0;
  uint16_t velocidad = 200;
  int direccion = 1;
  byte pwm = 150, previos = 1;
  uint32_t on = 5000, pausa = 500;
  // intervaloAg = 0 conserva el ciclo histórico de ambos sentidos.
  byte modoAg = 2;
  int dirAg = 1;
  uint32_t intervaloAg = 0;

  PatronAgitacion patron() const {
    PatronAgitacion p;
    p.modo = modoAg;
    p.direccion = dirAg;
    p.on = on;
    p.pausa = pausa;
    p.intervalo = intervaloAg ? intervaloAg : 2UL * (on + pausa);
    return p;
  }
};

// Etapas del control gravimétrico: referencia, agitación previa, suministro, cola y asentamiento.
enum FaseDosis : byte {
  D_IDLE, D_BASE, D_PRIME, D_FEED, D_TAIL, D_SETTLE, D_OK, D_FAIL
};

// El perfil se configura por canal. No se extrapolan las calibraciones de un tornillo a otro.
class Dosificacion {
  public:
  Perfil perfiles[3];
  Perfil enCurso; // copia de trabajo: los ensayos nunca modifican perfiles[]
  uint32_t idExperimento = 0;
  bool referenciaLista = false;
  Tornillos eje;
  AgitadoresCompartidos agitadores;
  FaseDosis fase = D_IDLE;
  byte canal = 0;
  float base = 0, ganancia = 0;
  uint32_t desde = 0, agDesde = 0, inicio = 0;
  bool porMasa = false;
  void begin() {
    eje.begin();
    agitadores.begin();
  }
  bool calibrada(byte c) const {
    return c < 3 && perfiles[c].modo != SIN_CALIBRAR;
  }
  bool ocupada() const {
    return fase >= D_BASE && fase <= D_SETTLE;
  }

  // Rechaza configuraciones fuera de rango, incluidas las que excedan el tiempo máximo.
  bool valida(const Perfil & p) const {
    if (p.modo != GIW && p.modo != VUELTAS) return false;
    if (!isfinite(p.objetivo) || p.objetivo <= 0 || p.objetivo > 500 || p.limite < 1 ||
        p.limite > 1000000UL ||
      p.velocidad < 1 || p.velocidad > 1000 || (p.direccion != 1 && p.direccion != -1) || p.pwm < 1 ||
      p.previos > 10 || p.on < 100 || p.on > 60000 || p.pausa < 200 || p.pausa > 30000) return false;
    if (!isfinite(p.tolerancia) || p.tolerancia <= 0 || p.tolerancia > p.objetivo) return false;
    if (p.modo == GIW && (!isfinite(p.corte) || p.corte <= 0 || p.corte > p.objetivo ||
        p.cola > 1000000UL - p.limite)) return false;
    if (!p.patron().valida()) return false;
    // Tiempo máximo físico independiente del host (5 minutos por ingrediente).
    uint32_t msPrev = p.patron().intervalo * p.previos;
    uint32_t steps = p.limite + (p.modo == GIW ? p.cola: 0);
    return msPrev <= 280000UL && steps <= ((300000UL - msPrev - 10000UL) / 1000UL) * p.velocidad;
  }

  // Guarda el perfil en RAM cuando la dosificación está desocupada.
  bool configurar(byte c, const Perfil & p) {
    if (c > 2 || ocupada() || !valida(p)) return false;
    perfiles[c] = p;
    return true;
  }
  void outputsOff() {
    eje.stop();
    agitadores.stop();
  }
  // Resultado explícito del banco. Solo una masa final estable es un resultado
  // válido para comparar experimentalmente; la última lectura no lo sustituye.
  void finExperimento(byte resultado, bool estable = false) {
    if (!idExperimento) return;
    Serial.print(F("EXP END ")); Serial.print(idExperimento);
    Serial.print(' '); Serial.print(resultado);
    Serial.print(' '); Serial.print(estable ? 1 : 0);
    Serial.print(' '); Serial.print(ganancia, 4);
    Serial.print(' '); Serial.print(eje.emitidos);
    Serial.print(' '); Serial.println((uint32_t)(millis() - inicio));
    idExperimento = 0;
  }
  void registrarCorte() {
    if (!idExperimento) return;
    Serial.print(F("EXP CUT ")); Serial.print(idExperimento);
    Serial.print(' '); Serial.print(ganancia, 4);
    Serial.print(' '); Serial.print(eje.emitidos);
    Serial.print(' '); Serial.println((uint32_t)(millis() - inicio));
  }
  // Muestra sincronizada del control, no una reconstrucción del navegador.
  void muestraExperimento(Pesaje & peso) {
    if (!idExperimento) return;
    bool valida = referenciaLista && peso.fresh();
    Serial.print(F("EXP DATA ")); Serial.print(idExperimento);
    Serial.print(' '); Serial.print((uint32_t)(millis() - inicio));
    Serial.print(' '); Serial.print((byte)fase);
    Serial.print(' '); Serial.print(valida ? 1 : 0);
    Serial.print(' '); Serial.print(valida ? peso.instant - base : 0.0f, 4);
    Serial.print(' '); Serial.print(valida ? peso.mediaReciente() - base : 0.0f, 4);
    Serial.print(' '); Serial.print(eje.emitidos);
    Serial.print(' '); Serial.print(agitadores.pwmActual);
    Serial.print(' '); Serial.print(agitadores.sentido);
    Serial.print(' '); Serial.println(eje.activo ? 1 : 0);
  }
  void stop() {
    outputsOff();
    finExperimento(4);
    fase = D_IDLE;
  }
  void fail(const __FlashStringHelper * motivo, bool masaEstable = false) {
    outputsOff();
    fase = D_FAIL;
    Serial.print(F("ERROR: DOSIFICACION "));
    Serial.println(motivo);
    finExperimento(masaEstable ? 2 : 3, masaEstable);
  }

  // Reserva un canal con perfil calibrado y reinicia la ventana de referencia.
  bool iniciar(byte c, Pesaje & peso) {
    if (!calibrada(c)) return false;
    return iniciarConPerfil(c, peso, perfiles[c]);
  }
  bool iniciarConPerfil(byte c, Pesaje & peso, const Perfil & perfil, uint32_t experimento = 0) {
    if (c >= 3 || ocupada() || eje.activo || !valida(perfil) || !peso.tarado()) return false;
    outputsOff();
    canal = c;
    enCurso = perfil;
    idExperimento = experimento;
    referenciaLista = false;
    porMasa = enCurso.modo == GIW;
    desde = inicio = millis();
    ganancia = 0;
    eje.emitidos = eje.objetivo = 0;
    // Referencia nueva tras agua/transporte y antes de este ingrediente.
    peso.invalidar();
    fase = D_BASE;
    return true;
  }

  // Calcula la fase de agitación alternada: horario, pausa, antihorario, pausa.
  void agitar(uint32_t now) {
    const Perfil & p = enCurso;
    int dir = p.patron().sentido(now - agDesde);
    if (dir == 0) agitadores.stop();
    else agitadores.set(canal, dir, p.pwm);
  }

  // Arranca el tornillo en el sentido fijo configurado y establece el límite de pulsos.
  void comenzarTornillo() {
    const Perfil & p = enCurso;
    uint32_t pasos = p.limite + (porMasa ? p.cola: 0);
    if (!eje.start(canal, p.direccion, pasos, p.velocidad)) {
      fail(F("TORNILLO_BUSY"));
      return;
    }
    fase = D_FEED;
    desde = millis();
    Serial.print(F("DOSIF D_SCREW_START "));
    Serial.println(desde);
  }

  // Apaga salidas y reinicia la ventana para comprobar la masa final estable.
  void asentar(Pesaje & peso) {
    outputsOff();
    fase = D_SETTLE;
    desde = millis();
    peso.invalidar();
  }

  // Actualiza la dosificación y aborta ante tiempo agotado o lectura inválida.
  void tick(Pesaje & peso) {
    if (!ocupada()) return;
    uint32_t now = millis();
    const Perfil & p = enCurso;
    if ((uint32_t)(now - inicio) > 300000UL) {
      fail(F("TIMEOUT"));
      return;
    }
    if (fase != D_BASE && !peso.fresh()) {
      fail(F("HX_SIN_LECTURA"));
      return;
    }
    switch (fase) {

      // Adquirir la masa estable del vaso y del contenido antes de este ingrediente.
      case D_BASE:
        if (peso.estable()) {
          base = peso.promedio;
          referenciaLista = true;
          agDesde = now;
          fase = D_PRIME;
          desde = now;
          Serial.print(F("DOSIF D_START "));
          Serial.println(now);
          if (!p.previos) comenzarTornillo();
        } else if ((uint32_t)(now - desde) > 10000UL) fail(F("BASE_INESTABLE"));
        break;

      // Completar los ciclos de agitación previa antes de iniciar el tornillo.
      case D_PRIME:
        agitar(now);
        if ((uint32_t)(now - desde) >= p.patron().intervalo * p.previos) comenzarTornillo();
        break;

      // Alimentación activa: vigilar ganancia, corte, sobredosis y pulsos máximos.
      case D_FEED:
        agitar(now);
        if (peso.fresh()) ganancia = peso.mediaReciente() - base;
        if (peso.instant - base > p.objetivo + p.tolerancia) {
          fail(F("SOBREDOSIS"));
          break;
        }
        // Corte por masa objetivo incluso durante descarga residual.
        if (porMasa && ganancia >= p.objetivo) {
          outputsOff();
          registrarCorte();
          asentar(peso);
          break;
        }
        if (porMasa && ganancia >= p.corte) {
          agitadores.stop();
          eje.limitar(eje.emitidos + p.cola);
          fase = D_TAIL;
          registrarCorte();
          Serial.print(F("DOSIF D_FEED_OFF "));
          Serial.println(eje.emitidos);
          if (!eje.activo) asentar(peso);
          break;
        }
        if (porMasa && eje.emitidos >= p.limite) {
          fail(F("LIMITE_ALIMENTACION"));
          break;
        }
        eje.tick();
        if (!eje.activo) {
          if (porMasa) fail(F("LIMITE_ALIMENTACION"));
          else asentar(peso);
        }
        break;

      // Descarga residual: mantener solo el tornillo durante los pulsos restantes permitidos.
      case D_TAIL:
        ganancia = peso.mediaReciente() - base;
        if (peso.instant - base > p.objetivo + p.tolerancia) {
          fail(F("SOBREDOSIS"));
          break;
        }
        if (ganancia >= p.objetivo) {
          asentar(peso);
          break;
        }
        eje.tick();
        if (!eje.activo) asentar(peso);
        break;

      // Comprobar la ganancia estable final frente al objetivo y su tolerancia.
      case D_SETTLE:
        if ((uint32_t)(now - desde) >= 2500 && peso.estable()) {
          ganancia = peso.promedio - base;
          // Se comprueba masa incluso en modo por vueltas; si no cumple, no entregar.
          if (fabs(ganancia - p.objetivo) > p.tolerancia) {
            fail(F("MASA_FUERA_TOLERANCIA"), true);
            break;
          }
          fase = D_OK;
          finExperimento(1, true);
          Serial.print(F("DOSIF D_DONE "));
          Serial.print(ganancia, 3);
          Serial.print(' ');
          Serial.println(eje.emitidos);
        } else if ((uint32_t)(now - desde) > 12000UL) fail(F("MASA_FINAL_INESTABLE"));
        break;
      default:
        break;
    }
  }
};
