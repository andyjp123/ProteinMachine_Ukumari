#pragma once
#include "Pines.h"

// Fija el nivel antes de habilitar una salida digital del Mega.
inline void salida(byte pin, byte inicial) {
  digitalWrite(pin, inicial);
  pinMode(pin, OUTPUT);
}

// Accionamiento del transporte mediante una señal PWM y dos señales de dirección.
class MotorDC {
  byte en, in1, in2;
  int ultimoSentido = 0;
  uint32_t apagadoDesde = 0;
  public:
  int pwmActual = 0, sentido = 0;
  MotorDC(byte e, byte a, byte b): en(e), in1(a), in2(b) {}

  // Inicializa las salidas sin ordenar movimiento.
  void begin() {
    salida(en, LOW);
    salida(in1, LOW);
    salida(in2, LOW);
    stop();
  }

  // Retira PWM y neutraliza las dos direcciones; registra el instante de apagado.
  void stop() {
    if (sentido != 0) {
      ultimoSentido = sentido;
      apagadoDesde = millis();
    }
    analogWrite(en, 0);
    digitalWrite(in1, LOW);
    digitalWrite(in2, LOW);
    pwmActual = sentido = 0;
  }

  // Aplica el sentido y PWM solicitados, respetando la pausa de inversión.
  void set(int dir, int pwm) {
    if (dir == 0 || pwm <= 0) {
      stop();
      return;
    }
    if (dir != sentido) {
      if (sentido != 0) stop();
      // Asegura un intervalo sin energía en inversión aunque se haya omitido
      // una fase de pausa por demora del loop.
      if (ultimoSentido != 0 && dir != ultimoSentido && (uint32_t)(millis() - apagadoDesde) < 200) return;
      analogWrite(en, 0);
      digitalWrite(in1, LOW);
      digitalWrite(in2, LOW);
      digitalWrite(in1, dir > 0 ? HIGH : LOW);
      digitalWrite(in2, dir > 0 ? LOW : HIGH);
      sentido = dir;
    }
    pwmActual = constrain(pwm, 0, 255);
    analogWrite(en, pwmActual);
  }
};

// Tres puentes H comparten EN/PWM D44. Unicamente se selecciona un
// agitador mediante su par IN1/IN2; los restantes tienen ambas entradas LOW.
// Validar esta condición de parada en los puentes físicos antes de ARM.
class AgitadoresCompartidos {
  int8_t ultimoCanal = -1;
  int ultimoSentido = 0;
  uint32_t apagadoDesde = 0;

  // Deja en LOW los seis pines de dirección antes de seleccionar otro agitador.
  void neutral() {
    for (byte i = 0; i < 3; i++) {
      digitalWrite(Pines::AG_IN1[i], LOW);
      digitalWrite(Pines::AG_IN2[i], LOW);
    }
  }
  public:
  int8_t canal = -1;
  int pwmActual = 0, sentido = 0;

  // Inicializa las salidas sin ordenar movimiento.
  void begin() {
    // Desactivar el EN común antes de configurar cualquier dirección.
    salida(Pines::AG_PWM, LOW);
    analogWrite(Pines::AG_PWM, 0);
    for (byte i = 0; i < 3; i++) {
      salida(Pines::AG_IN1[i], LOW);
      salida(Pines::AG_IN2[i], LOW);
    }
    stop();
  }

  // Desactiva el PWM común y registra el canal y sentido anteriores.
  void stop() {
    // Primero se apaga EN para todos, luego se neutralizan las direcciones.
    analogWrite(Pines::AG_PWM, 0);
    if (canal >= 0) {
      ultimoCanal = canal;
      ultimoSentido = sentido;
      apagadoDesde = millis();
    }
    neutral();
    canal = -1;
    sentido = 0;
    pwmActual = 0;
  }

  // Selecciona exactamente un canal de agitación y aplica el PWM común.
  void set(byte c, int dir, int pwm) {
    if (c > 2 || (dir != 1 && dir != -1) || pwm <= 0) {
      stop();
      return;
    }
    if (canal != c || sentido != dir) {
      // Desenergizar el PWM antes de cambiar de canal o de sentido, incluso
      // si se omitió la pausa del perfil por una demora del loop.
      if (canal >= 0) stop();
      if (ultimoCanal >= 0 && (ultimoCanal != c || ultimoSentido != dir) &&
        (uint32_t)(millis() - apagadoDesde) < 200) return;
      analogWrite(Pines::AG_PWM, 0);
      neutral();
      digitalWrite(Pines::AG_IN1[c], dir > 0 ? HIGH : LOW);
      digitalWrite(Pines::AG_IN2[c], dir > 0 ? LOW : HIGH);
      canal = c;
      sentido = dir;
    }
    pwmActual = constrain(pwm, 0, 255);
    analogWrite(Pines::AG_PWM, pwmActual);
  }
};

// Solo un eje puede emitir STEP a la vez. ENABLE del shield es común.
class Tornillos {
  public:
  int8_t canal = -1;
  bool activo = false;
  int sentido = 0;
  uint32_t emitidos = 0, objetivo = 0, periodo = 0, ultimo = 0;

  // Inicializa las salidas sin ordenar movimiento.
  void begin() {
    salida(Pines::ENABLE, HIGH);
    for (byte i = 0; i < 3; i++) {
      salida(Pines::STEP[i], LOW);
      salida(Pines::DIR[i], LOW);
    }
  }

  // Prepara el eje seleccionado y su periodo de pulsos en microsegundos.
  bool start(byte c, int dir, uint32_t pasos, uint16_t velocidad) {
    if (activo || c > 2 || !pasos || !velocidad || velocidad > 1000 || (dir != 1 && dir != -1)) return false;
    canal = c;
    sentido = dir;
    emitidos = 0;
    objetivo = pasos;
    periodo = 1000000UL / velocidad;
    digitalWrite(Pines::DIR[c], dir > 0 ? HIGH : LOW);
    digitalWrite(Pines::STEP[c], LOW);
    digitalWrite(Pines::ENABLE, LOW);
    ultimo = micros();
    activo = true;
    return true;
  }

  // Baja STEP de todos los ejes y deshabilita el ENABLE compartido.
  void stop() {
    for (byte i = 0; i < 3; i++) digitalWrite(Pines::STEP[i], LOW);
    digitalWrite(Pines::ENABLE, HIGH);
    activo = false;
  }

  // Acorta la cantidad objetivo de pulsos durante la descarga residual.
  void limitar(uint32_t hasta) {
    if (activo && hasta < objetivo) {
      objetivo = hasta;
      if (emitidos >= objetivo) stop();
    }
  }

  // Emite un pulso STEP cuando corresponde y se detiene al alcanzar el objetivo.
  void tick() {
    if (!activo) return;
    uint32_t now = micros();
    if ((uint32_t)(now - ultimo) < periodo) return;
    // No acumular ráfagas de pasos después de una demora.
    ultimo = now;
    digitalWrite(Pines::STEP[canal], HIGH);
    delayMicroseconds(3);
    digitalWrite(Pines::STEP[canal], LOW);
    if (++emitidos >= objetivo) stop();
  }
};
