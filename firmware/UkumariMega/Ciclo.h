#pragma once
#include "Banco.h"
#include "Transporte.h"

// Estados del ciclo principal. No cambiar su orden: coincide con la telemetría de Python.
enum Etapa : byte {
  IDLE, AGUA, MOV_POLVO, DOSIS, MOV_ENTREGA, RECOGER, RETORNO, MANUAL_CARRO, MANUAL_AGUA, MANUAL_DOSIS, FALLO
};

// Orquestador del equipo: coordina transporte, agua, pesaje y dosificación.
class Maquina {
  public:
  Pesaje peso;
  Dosificacion dosis;
  Transporte carro;
  Sensores sensores;
  Banco banco;
  Etapa etapa = IDLE;
  bool armado = false, retAuto = false;
  bool configCarroValida = true; // se bloquea ARM si ambas copias EEPROM del carro fallan
    bool configTramoValida = true; // registro independiente para conservar ajustes previos
  byte actual = 0;
  uint32_t desde = 0, ping = 0, ultimaTelem = 0;
  float umbralVaso = 100.0f, umbralVacio = 20.0f;
  const uint32_t DURACION_AGUA = 6400;

  // Inicializa todos los subsistemas apagados y anuncia la versión del protocolo.
  void begin() {
    salida(Pines::BOMBA, LOW);
    carro.begin();
    dosis.begin();
    sensores.begin();
    peso.begin();
    Serial.println(F("READY UKUMARI_MEGA_V2_AGUA"));
    if (!Pines::VERIFICADO) Serial.println(F("INFO VERIFICACIONES_PENDIENTES: solo diagnostico"));
  }
  bool ocupada() const {
    return (etapa != IDLE && etapa != FALLO) || banco.ocupado();
  }
  bool enMovimiento() const {
    return etapa != IDLE && etapa != RECOGER && etapa != FALLO;
  }
  bool autoActivo() const {
    return etapa == AGUA || etapa == MOV_POLVO || etapa == DOSIS || etapa == MOV_ENTREGA;
  }
  bool esperaOperador() const {
    return etapa == RECOGER;
  }

  // El banco está disponible solo si no hay ciclo, tara ni otra prueba en curso.
  bool libre() const {
    return etapa == IDLE && !peso.tarando() && !banco.ocupado() && !dosis.ocupada();
  }

  // Condiciones conjuntas de habilitación: verificaciones, ARM, reposo, IR y heartbeat.
  bool listo() const {
    return Pines::VERIFICADO && configCarroValida && configTramoValida && armado && libre() && sensores.cantidad() <= 1 && (uint32_t)(millis() - ping) <= 3000;
  }
  void heartbeat() {
    ping = millis();
  }
  void bombaOff() {
    digitalWrite(Pines::BOMBA, LOW);
  }

  // Desactiva las salidas de todos los subsistemas, incluidas pruebas del banco.
  void apagarTodo() {
    bombaOff();
    carro.stop();
    banco.stop(dosis);
    dosis.stop();
  }

  // STOP cancela la operación y desarma; no se reanuda automáticamente.
  void stop() {
    apagarTodo();
    armado = false;
    etapa = IDLE;
    Serial.println(F("Sistema detenido manualmente (Motor y Bomba OFF)"));
  }

  // Registra el fallo, apaga las salidas y exige una nueva autorización.
  void fallo(const __FlashStringHelper * razon) {
    // Ante fallo de seguridad no se presenta una lectura parcial como masa final.
    dosis.outputsOff();
    dosis.finExperimento(3);
    apagarTodo();
    armado = false;
    etapa = FALLO;
    Serial.print(F("ERROR: "));
    Serial.println(razon);
  }

  // Autoriza pruebas sin iniciar un movimiento; rechaza condiciones incoherentes.
  bool arm() {
    if (!Pines::VERIFICADO || !configCarroValida || !configTramoValida || ocupada() || peso.tarando() || sensores.cantidad() > 1) return false;
    apagarTodo();
    armado = true;
    etapa = IDLE;
    heartbeat();
    return true;
  }
  void cambiar(Etapa e) {
    etapa = e;
    desde = millis();
  }
  bool presente() const {
    return peso.vaso(umbralVaso);
  }

  // Reserva la receta seleccionada y comienza el agua en la estación 5.
  bool iniciarPedido(byte estacion) {
    if (!listo() || !sensores.en(5) || !peso.estable() || !presente() || (estacion < 2 ||
        estacion > 4)) return false;
    byte c = 4 - estacion;
    if (!dosis.calibrada(c)) return false;
    actual = c;
    cambiar(AGUA);
    digitalWrite(Pines::BOMBA, HIGH);
    Serial.println(F("Iniciando en Estacion 5: Bomba de agua encendida (6.4s)..."));
    return true;
  }

  // Busca la estación de inicio del transporte.
  bool home() {
    if (!listo()) return false;
    if (!carro.mover(5, 1, sensores)) return false;
    cambiar(MANUAL_CARRO);
    Serial.println(F("Buscando inicio en Estacion 5..."));
    return true;
  }

  // Reserva un viaje manual al extremo indicado.
  bool manualCarro(byte destino, int dir) {
    if (!listo() || !carro.mover(destino, dir, sensores)) return false;
    cambiar(MANUAL_CARRO);
    return true;
  }
  // Acciona la bomba en la estación de agua con vaso presente.
  bool manualAgua() {
    if (!listo() || !sensores.en(5) || !peso.estable() || !presente()) return false;
    digitalWrite(Pines::BOMBA, HIGH);
    cambiar(MANUAL_AGUA);
    Serial.println(F("Prueba manual: Bomba encendida por 6.4s..."));
    return true;
  }

  // Ejecuta un perfil calibrado en la estación del ingrediente correspondiente.
  bool manualDosis(byte c) {
    if (!listo() || !sensores.en(4 - c) || !peso.estable() || !presente() || !dosis.iniciar(c, peso)) return false;
    cambiar(MANUAL_DOSIS);
    return true;
  }
  bool manualExperimento(byte c, const Perfil & p, uint32_t id) {
    if (c >= 3 || !id || !listo() || !sensores.en(4 - c) ||
        !peso.estable() || !presente() || !dosis.iniciarConPerfil(c, peso, p, id)) return false;
    cambiar(MANUAL_DOSIS);
    return true;
  }
  void iniciarViaje(byte est, Etapa e) {
    if (!carro.mover(est, -1, sensores)) {
      fallo(F("CARRO_NO_DISPONIBLE"));
      return;
    }
    cambiar(e);
  }

  // Ejecuta las comprobaciones y una transición del ciclo por iteración del loop.
  void tick() {
    sensores.tick();
    peso.tick();
    // Un conflicto IR detiene cualquier movimiento o dosificación.
    if ((enMovimiento() || banco.ocupado()) && (!Pines::VERIFICADO || sensores.cantidad() > 1)) {
      fallo(F("PROTECCION_NO_VALIDADA_O_IR_CONFLICTO"));
      return;
    }
    if ((enMovimiento() || banco.ocupado()) && (uint32_t)(millis() - ping) > 3000) {
      fallo(F("WATCHDOG_SERIAL"));
      return;
    }
    if ((autoActivo() || etapa == MANUAL_AGUA || etapa == MANUAL_DOSIS) && !presente()) {
      fallo(F("VASO_AUSENTE_O_HX_SIN_LECTURA"));
      return;
    }
    carro.tick(sensores);
    if (carro.estado == C_ERROR) {
      fallo(carro.tiempoAgotado ? F("CARRO_TIEMPO_TRAMO") : F("CARRO_TIEMPO_O_SENSOR"));
      return;
    }
    banco.tick(dosis);
    if (etapa == MANUAL_DOSIS && !sensores.en(4 - dosis.canal)) {
      fallo(F("ESTACION_PERDIDA"));
      return;
    }
    if (etapa == DOSIS || etapa == MANUAL_DOSIS) {
      dosis.tick(peso);
      if (dosis.fase == D_FAIL) {
        fallo(F("DOSIFICACION_ABORTADA"));
        return;
      }
    }
    uint32_t now = millis();
    switch (etapa) {

      // Mantener la bomba solo en estación 5 durante el tiempo configurado.
      case AGUA:
        if (!sensores.en(5)) {
          fallo(F("ESTACION_AGUA_PERDIDA"));
          break;
        }
        if ((uint32_t)(now - desde) >= DURACION_AGUA) {
          bombaOff();
          Serial.print(F("Bomba apagada. Avanzando de 5 -> Estacion "));
          Serial.println(4 - actual);
          iniciarViaje(4 - actual, MOV_POLVO);
        }
        break;

      // Al llegar al sabor, iniciar la dosificación con una nueva referencia de masa.
      case MOV_POLVO:
        if (carro.estado == C_LLEGADO) {
          if (!sensores.en(4 - actual) || !dosis.iniciar(actual, peso)) {
            fallo(F("ESTACION_O_DOSIS_INVALIDA"));
            break;
          }
          Serial.print(F("LLEGADO A ESTACION "));
          Serial.print(4 - actual);
          Serial.println(F(" (Dosificacion)..."));
          cambiar(DOSIS);
        }
        break;

      // Esperar la validación de masa final antes de autorizar el viaje de entrega.
      case DOSIS:
        if (!sensores.en(4 - actual)) {
          fallo(F("ESTACION_PERDIDA"));
          break;
        }
        if (dosis.fase == D_OK) {
          dosis.stop();
          Serial.println(F("Continuando hacia Estacion 1 (Fin)..."));
          iniciarViaje(1, MOV_ENTREGA);
        }
        break;

      // El ciclo queda a la espera de la retirada del vaso al llegar a estación 1.
      case MOV_ENTREGA:
        if (carro.estado == C_LLEGADO) {
          cambiar(RECOGER);
          Serial.println(F("LLEGADO A ESTACION 1 (Fin)"));
          Serial.println(F("PROCESO FINALIZADO EN ESTACION 1"));
        }
        break;

      // La retirada se confirma mediante el peso estable, no con un temporizador.
      case RECOGER:
        if (!sensores.en(1)) {
          fallo(F("ESTACION_ENTREGA_PERDIDA"));
          break;
        }
        // Solo retornar por masa baja estable; nunca por tiempo. Las guardas fijas
        // deben impedir el acceso a los mecanismos aun en la zona de entrega.
        if (Pines::VERIFICADO && peso.vacio(umbralVacio)) {
          if (retAuto) {
            if (!armado || (uint32_t)(now - ping) > 3000 || !carro.mover(5, 1, sensores)) {
              fallo(F("RETORNO_NO_AUTORIZADO"));
              break;
            }
            cambiar(RETORNO);
            Serial.println(F("Regresando a Estacion 5..."));
          } else {
            cambiar(IDLE);
            Serial.println(F("LISTO: Vaso retirado, retorno desactivado"));
          }
        }
        break;

      // Regresar vacío a la estación 5; supervisar la lectura del HX711.
      case RETORNO:
        if (!peso.fresh() || peso.instant > umbralVaso) {
          fallo(F("RETORNO_CON_VASO_O_HX_FALLO"));
          break;
        }
        if (carro.estado == C_LLEGADO) {
          cambiar(IDLE);
          Serial.println(F("CICLO COMPLETADO - DE REGRESO EN ESTACION 5"));
        }
        break;

      // Finalizar el viaje manual al alcanzar su destino sin desarmar el sistema.
      case MANUAL_CARRO:
        if (carro.estado == C_LLEGADO) {
          cambiar(IDLE);
          Serial.print(F("LISTO: Objeto en Estacion "));
          for (byte i = 1; i <= 5; i++) if (sensores.en(i)) Serial.println(i);
        }
        break;

      // Finalizar la prueba de bomba por tiempo o ante pérdida de estación.
      case MANUAL_AGUA:
        if (!sensores.en(5)) {
          fallo(F("ESTACION_AGUA_PERDIDA"));
          break;
        }
        if ((uint32_t)(now - desde) >= DURACION_AGUA) {
          bombaOff();
          cambiar(IDLE);
          Serial.println(F("Bomba apagada (prueba manual finalizada)."));
        }
        break;

      // Supervisar la prueba del perfil sin lanzar un pedido completo.
      case MANUAL_DOSIS:
        if (!sensores.en(4 - dosis.canal)) {
          fallo(F("ESTACION_PERDIDA"));
          break;
        }
        if (dosis.fase == D_OK) {
          dosis.stop();
          cambiar(IDLE);
        }
        break;
      default:
        break;
    }
    if ((uint32_t)(now - ultimaTelem) >= 250) {
      ultimaTelem = now;
      Serial.print(F("SENS:"));
      for (byte i = 1; i <= 5; i++) {
        if (i > 1) Serial.print(',');
        Serial.print(sensores.en(i) ? 1 : 0);
      }
      Serial.println();
      Serial.print(F("SAFE:"));
      Serial.print(presente() ? 1 : 0);
      Serial.print(',');
      Serial.println(peso.fresh() ? 1 : 0);
      if (peso.fresh()) {
        Serial.print(F("DOSIF MASS "));
        Serial.print(now);
        Serial.print(' ');
        Serial.print(peso.instant, 4);
        Serial.print(' ');
        Serial.print(peso.promedio, 4);
        Serial.print(' ');
        Serial.print(dosis.agitadores.pwmActual);
        Serial.print(' ');
        Serial.println(dosis.eje.activo ? 1 : 0);
      }
    }
  }
};
