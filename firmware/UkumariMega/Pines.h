#pragma once
#include <Arduino.h>

// Arduino Mega 2560 + CNC Shield: comprobar continuidad y asignación del shield real.
// Shield Mega personalizado: D44 PWM comun de los tres agitadores, D45 carro.
// CONFIG_VERIFICADA debe activarse únicamente después de verificar cableado y polaridades
// sin potencia en actuadores. Incluso entonces es necesario ARM y PING por serie.
#ifndef UKUMARI_PINOUT_VERIFICADO
#define UKUMARI_PINOUT_VERIFICADO 0
#endif

namespace Pines {
constexpr byte STEP[3] = {2,3,4}; // X chocolate, Y vainilla, Z leche
constexpr byte DIR[3] = {5,6,7};
constexpr byte ENABLE = 8;         // compartido, activo LOW
constexpr byte BOMBA = 33;          // confirmado: activo HIGH
constexpr byte CARRO_PWM = 45;
constexpr byte CARRO_IN1 = 53;
constexpr byte CARRO_IN2 = 51;
constexpr byte IR[5] = {23,25,27,29,31}; // estación 1 a 5, activos LOW
constexpr byte AG_PWM = 44;      // PWM unico compartido, no tres salidas independientes
constexpr byte AG_IN1[3] = {49,43,39};
constexpr byte AG_IN2[3] = {47,41,37};
constexpr byte HX_DT = 36, HX_SCK = 38; // un solo HX711 en el carro
constexpr byte PUERTA_CARGA = 42, PUERTA_ENTREGA = 48; // LOW=cerrada; previstos, protección activa aun sin cableado
constexpr byte ACTIVE_IR = LOW;
constexpr byte CLOSED_DOOR = LOW;
constexpr bool VERIFICADO = UKUMARI_PINOUT_VERIFICADO != 0;
}
