#pragma once
#include <Arduino.h>

// Arduino Mega 2560 + CNC Shield: comprobar continuidad y asignación del shield real.
// D10 se usa SOLO como PWM de banda: no conectar un final Y al mismo pin.
// CONFIG_VERIFICADA debe activarse únicamente después de verificar cableado y polaridades
// sin potencia en actuadores. Incluso entonces es necesario ARM y PING por serie.
#ifndef UKUMARI_PINOUT_VERIFICADO
#define UKUMARI_PINOUT_VERIFICADO 0
#endif

namespace Pines {
constexpr byte STEP[3] = {2,3,4}; // X chocolate, Y vainilla, Z leche
constexpr byte DIR[3] = {5,6,7};
constexpr byte ENABLE = 8;         // compartido, activo LOW
constexpr byte BOMBA = 9;          // confirmado: activo HIGH
constexpr byte CARRO_PWM = 10;    // PWM Mega; reservar D10 en el shield
constexpr byte CARRO_IN1 = 27;
constexpr byte CARRO_IN2 = 28;
constexpr byte IR[5] = {22,23,24,25,26}; // estación 1 a 5, activos LOW
constexpr byte AG_PWM[3] = {44,45,46};
constexpr byte AG_IN1[3] = {39,38,41};
constexpr byte AG_IN2[3] = {37,40,43};
constexpr byte HX_DT = 30, HX_SCK = 31; // un solo HX711 en el carro
constexpr byte PUERTA_CARGA = 42, PUERTA_ENTREGA = 48; // LOW=cerrada
constexpr byte RESERVA_VASO = 36; // no utilizado: presencia via HX711
constexpr byte ACTIVE_IR = LOW;
constexpr byte CLOSED_DOOR = LOW;
constexpr bool VERIFICADO = UKUMARI_PINOUT_VERIFICADO != 0;
}
