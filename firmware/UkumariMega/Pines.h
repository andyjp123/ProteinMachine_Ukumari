#pragma once
#include <Arduino.h>

// Arduino Mega 2560 + CNC Shield: comprobar continuidad y asignación del shield real.
// Shield Mega personalizado: D44 PWM comun de los tres agitadores, D45 carro.
// Validaciones independientes: pinout sin potencia y protecciones fijas instaladas,
// comprobadas contra acceso a zonas de movimiento, con paro físico comprobado.
// No son sensores ni certificación; los valores 1 actuales son declaraciones de verificación, no una comprobación automática.
#ifndef UKUMARI_PINOUT_VERIFICADO
#define UKUMARI_PINOUT_VERIFICADO 1
#endif
#ifndef UKUMARI_PROTECCION_FIJA_VERIFICADA
#define UKUMARI_PROTECCION_FIJA_VERIFICADA 1
#endif

// Mapa único de pines del shield Mega; las tablas se indexan X, Y, Z o estación 1 a 5.
namespace Pines {

  // Pulsos y dirección de los tres tornillos; ENABLE D8 compartido.
  constexpr byte STEP[3] = {2, 3, 4}; // X chocolate, Y vainilla, Z fresa
  constexpr byte DIR[3] = {5, 6, 7};
  constexpr byte ENABLE = 8; // compartido, activo LOW

  // Relé de agua activo HIGH y motor de transporte con PWM propio.
  constexpr byte BOMBA = 33; // confirmado: activo HIGH
  constexpr byte CARRO_PWM = 45;
  constexpr byte CARRO_IN1 = 53;
  constexpr byte CARRO_IN2 = 51;

  // Entradas IR con pull-up y detección activa LOW, una por estación.
  constexpr byte IR[5] = {23, 25, 27, 29, 31}; // estación 1 a 5, activos LOW

  // PWM común de agitación y direcciones independientes por canal.
  constexpr byte AG_PWM = 44; // PWM unico compartido, no tres salidas independientes
  constexpr byte AG_IN1[3] = {49, 43, 39};
  constexpr byte AG_IN2[3] = {47, 41, 37};

  // Único ADC HX711 situado en el carro para pesar vaso y contenido.
  constexpr byte HX_DT = 38, HX_SCK = 40; // un solo HX711 en el carro
  constexpr byte ACTIVE_IR = LOW;

  // Declaraciones de puesta en marcha: evaluar ambos indicadores antes de permitir operaciones.
  constexpr bool PINOUT_VERIFICADO = UKUMARI_PINOUT_VERIFICADO != 0;
  constexpr bool PROTECCION_VERIFICADA = UKUMARI_PROTECCION_FIJA_VERIFICADA != 0;
  constexpr bool VERIFICADO = PINOUT_VERIFICADO && PROTECCION_VERIFICADA;
}
