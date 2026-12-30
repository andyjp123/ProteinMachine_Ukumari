#include <cassert>
#include <iostream>
#include <cstring>
#include <set>
#include <new>
#include "Arduino.h"
uint32_t msNow = 0, usNow = 0, pulseCounts[70] = {};
int pins[70] = {}, pwmPins[70] = {}, pinModeValues[70] = {};
long hxRaw = 0;
bool hxReady = true;
SerialMock Serial;
void(* pinWatcher)() = nullptr;
#include "../../firmware/UkumariMega/UkumariMega.ino"

void tick(unsigned ms = 1) {
  msNow += ms;
  usNow += ms * 1000;
  loop();
}
void cmd(const char * s) {
  Serial.send(s);
  while (Serial.available()) tick();
}
void advance(uint32_t ms, bool ping = true) {
  uint32_t end = msNow + ms;
  while (msNow < end) {
    if (ping && msNow % 500 == 0) m.heartbeat();
    tick();
  }
}
void station(byte est) {
  for (byte i = 0; i < 5; i++) pins[Pines::IR[i]] = HIGH;
  if (est) pins[Pines::IR[est - 1]] = LOW;
  advance(20);
}
void expectOff() {
  assert(pins[Pines::BOMBA] == LOW);
  assert(pwmPins[Pines::CARRO_PWM] == 0);
  assert(pins[Pines::ENABLE] == HIGH);
  assert(pwmPins[Pines::AG_PWM] == 0);
  for (byte i = 0; i < 3; i++) {
    assert(pins[Pines::AG_IN1[i]] == LOW);
    assert(pins[Pines::AG_IN2[i]] == LOW);
    assert(pins[Pines::STEP[i]] == LOW);
  }
}
void prep() {
  m.stop();
  hxReady = true;
  hxRaw = 0;
  station(5);
  cmd("DOSIF CAL 100");
  cmd("DOSIF TARE EMPTY");
  advance(2300);
  assert(m.peso.tarado());
  assert(m.peso.estable());
  hxRaw = 11000;
  advance(1200);
  assert(m.presente());
  assert(m.peso.estable());
  cmd("ARM");
  assert(m.armado);
  cmd("PING");
}
void config() {
  cmd("DOSIF CONF 4 GIW 25 20 100 15 10 1 100 0 500 500 1");
  cmd("DOSIF CONF 3 TURNS 25 25 10 1 100 0 500 500 1");
  cmd("DOSIF CONF 2 TURNS 25 25 10 1 100 0 500 500 1");
  assert(m.dosis.calibrada(0) && m.dosis.calibrada(1) && m.dosis.calibrada(2));
}
void travel(byte target) {
  assert(m.carro.estado == C_MOVIENDO);
  station(0);
  advance(200);
  station(target);
}
void finishDosis(byte c, long baseline) {
  advance(1200);
  assert(m.dosis.fase == D_FEED || m.dosis.fase == D_TAIL);
  uint32_t end = msNow + 20000;
  uint32_t prev = m.dosis.eje.emitidos;
  while (m.etapa == DOSIS && msNow < end) {
    if (msNow % 500 == 0) m.heartbeat();
    if (m.dosis.eje.canal == c && m.dosis.eje.emitidos >= prev)
    hxRaw = baseline + 100L * m.dosis.eje.emitidos; // 1g por paso (solo planta de test)
    tick();
  }
  if (m.etapa == FALLO) std::cerr << Serial.log << "\n";
  assert(m.etapa != FALLO);
  assert(m.etapa == MOV_POLVO || m.etapa == MOV_ENTREGA);
  assert(hxRaw >= baseline + 2400 && hxRaw <= baseline + 2600);
}
int main() {
  std::set < int > pinset;
  auto add = [&](byte pin) {
    assert(pinset.insert(pin).second);
  };
  auto pwmPin = [](byte pin) {
    return (pin >= 2 && pin <= 13) || (pin >= 44 && pin <= 46);
  };
  for (byte i = 0; i < 3; i++) {
    add(Pines::STEP[i]);
    add(Pines::DIR[i]);
    add(Pines::AG_IN1[i]);
    add(Pines::AG_IN2[i]);
  }
  for (byte i = 0; i < 5; i++) add(Pines::IR[i]);
  add(Pines::ENABLE);
  add(Pines::BOMBA);
  assert(Pines::BOMBA == 33);
  add(Pines::AG_PWM);
  assert(Pines::AG_PWM == 44 && pwmPin(Pines::AG_PWM));
  add(Pines::CARRO_PWM);
  assert(pwmPin(Pines::CARRO_PWM));
  add(Pines::CARRO_IN1);
  add(Pines::CARRO_IN2);
  add(Pines::HX_DT);
  add(Pines::HX_SCK);
  assert(Pines::CARRO_PWM == 45 && Pines::CARRO_IN1 == 53 && Pines::CARRO_IN2 == 51);
  const byte expected1[] = {49, 43, 39}, expected2[] = {47, 41, 37}, expectedIR[] = {23, 25, 27, 29, 31};
  for (byte i = 0; i < 3; i++) {
    assert(Pines::AG_IN1[i] == expected1[i]);
    assert(Pines::AG_IN2[i] == expected2[i]);
  }
  for (byte i = 0; i < 5; i++) assert(Pines::IR[i] == expectedIR[i]);
  assert(Pines::HX_DT == 38 && Pines::HX_SCK == 40);
  assert(pinset.count(42) == 0 && pinset.count(48) == 0);
  std::cout << "OK tabla shield; D8 y D44 compartidos intencionalmente\n";
  for (int & p: pins) p = HIGH;
  pins[Pines::IR[4]] = LOW;
  setup();
  expectOff();
  assert(!m.armado);
  if (!Pines::VERIFICADO) {
    cmd("ARM");
    cmd("FORWARD");
    cmd("DOSIF SELECT 4");
    cmd("DOSIF XRUN 0 1 5 10 200");
    cmd("DOSIF TESTDC 2 100 1 500 200");
    cmd("DOSIF TESTSTEP 3 1 100 50 200");
    advance(300);
    assert(Serial.log.find("ACT:0,0,0,0") != std::string::npos);
    expectOff();
    assert(!m.armado);
    std::cout << "OK movimiento bloqueado si falta pinout o proteccion fija\n";
    return 0;
  }
  // Vigilar cada escritura: nunca PWM común activo con dos direcciones
  // seleccionadas ni con un par de direcciones distinto de los esperados.
  pinWatcher = []() {
    if (pwmPins[Pines::AG_PWM] > 0) {
      int activos = 0;
      for (byte i = 0; i < 3; i++) {
        int a = pins[Pines::AG_IN1[i]], b = pins[Pines::AG_IN2[i]];
        if (a != b) activos++;
        else assert(a == LOW && b == LOW);
      }
      assert(activos == 1);
    }
  };
  // Test directo de conmutación del controlador compartido (solo mock).
  auto & ag = m.dosis.agitadores;
  ag.set(0, 1, 120);
  assert(ag.canal == 0 && pwmPins[44] == 120 && pins[49] == HIGH && pins[47] == LOW);
  ag.set(1, 1, 150);
  assert(ag.canal == -1 && pwmPins[44] == 0);
  msNow += 199;
  usNow += 199000;
  ag.set(1, 1, 150);
  assert(ag.canal == -1);
  msNow++;
  usNow += 1000;
  ag.set(1, 1, 150);
  assert(ag.canal == 1 && pwmPins[44] == 150 && pins[43] == HIGH && pins[41] == LOW);
  ag.set(1, -1, 90);
  assert(ag.canal == -1 && pwmPins[44] == 0);
  msNow += 200;
  usNow += 200000;
  ag.set(1, -1, 90);
  assert(ag.canal == 1 && pins[43] == LOW && pins[41] == HIGH && pwmPins[44] == 90);
  ag.stop();
  expectOff();
  msNow += 200;
  usNow += 200000;
  ag.set(2, 1, 175);
  assert(ag.canal == 2 && pins[39] == HIGH && pins[37] == LOW && pwmPins[44] == 175);
  ag.stop();
  expectOff();
  std::cout << "OK D44 comun: seleccion X/Y/Z, inhibicion cruzada, pausa inversion, STOP\n";
  // Los antiguos pines de puertas no se consultan ni se configuran.
  assert(pinModeValues[42] == 0 && pinModeValues[48] == 0);
  std::cout << "OK sin entradas de puerta; doble validacion de configuracion\n";
  prep();
  // No hay perfil, no puede bombear ni iniciar pedido.
  cmd("RUN 4");
  assert(m.etapa == IDLE);
  expectOff();
  // Banco web: selección atómica, telemetría de salida y contador.
  cmd("DOSIF TESTDC 2 100 -1 5000 200");
  advance(300);
  assert(m.dosis.agitadores.canal == 2 && m.dosis.agitadores.sentido == -1);
  assert(Serial.log.find("ACT:1,0,0,0,2,100,-1,") != std::string::npos);
  cmd("DOSIF TESTSTEP 3 1 400 200 200");
  assert(!m.dosis.eje.activo); // ocupado
  cmd("STOP");
  expectOff();
  prep();
  cmd("DOSIF TESTSTEP 3 -1 400 200 200");
  advance(300);
  assert(m.dosis.eje.activo && m.dosis.eje.canal == 1 && m.dosis.eje.sentido == -1);
  assert(m.dosis.eje.emitidos > 0 && pasosVuelta[1] == 200);
  assert(Serial.log.find(",1,1,-1,") != std::string::npos);
  assert(Serial.log.find("WEIGHT:1,") != std::string::npos);
  cmd("STOP");
  expectOff();
  prep();
  std::cout << "OK banco web: TESTDC/TESTSTEP atomicos, ACT/WEIGHT, STOP\n";
  for (byte i = 0; i < 3; i++) pulseCounts[Pines::STEP[i]] = 0;
  config();
  cmd("RETURN_ON");
  cmd("RUN 4 MILK");
  assert(m.etapa == IDLE);
  expectOff(); // combinación retirada
  cmd("RUN 4");
  assert(m.etapa == AGUA);
  assert(pins[Pines::BOMBA] == HIGH);
  hxRaw = 36000;
  advance(6400);
  assert(m.etapa == MOV_POLVO);
  assert(pins[Pines::BOMBA] == LOW);
  travel(4);
  assert(m.etapa == DOSIS);
  finishDosis(0, 36000);
  assert(m.etapa == MOV_ENTREGA);
  travel(1);
  assert(m.etapa == RECOGER);
  expectOff();
  // Sin retorno por tiempo: requiere retirar el vaso y masa baja estable.
  advance(500);
  assert(m.etapa == RECOGER);
  hxRaw = 0;
  advance(1300);
  assert(m.etapa == RETORNO);
  travel(5);
  assert(m.etapa == IDLE);
  expectOff();
  assert(pulseCounts[Pines::STEP[0]] > 0);
  assert(pulseCounts[Pines::STEP[1]] == 0 && pulseCounts[Pines::STEP[2]] == 0);
  std::cout << "OK chocolate, solo agua, recoleccion y retorno\n";

  // Vainilla y fresa como pedidos independientes por vueltas.
  prep();
  cmd("RETURN_OFF");
  cmd("RUN 3");
  assert(m.etapa == AGUA);
  hxRaw = 36000;
  advance(6400);
  travel(3);
  finishDosis(1, 36000);
  assert(m.etapa == MOV_ENTREGA);
  travel(1);
  assert(m.etapa == RECOGER);
  expectOff();
  assert(pulseCounts[Pines::STEP[1]] > 0);
  assert(pulseCounts[Pines::STEP[2]] == 0);
  prep();
  cmd("RUN 2");
  assert(m.etapa == AGUA);
  hxRaw = 36000;
  advance(6400);
  travel(2);
  finishDosis(2, 36000);
  assert(m.etapa == MOV_ENTREGA);
  travel(1);
  assert(m.etapa == RECOGER);
  expectOff();
  assert(pulseCounts[Pines::STEP[2]] > 0);
  std::cout << "OK vainilla y fresa independientes, solo agua\n";

  // Conflicto de sensores IR durante bombeo.
  prep();
  cmd("RUN 4");
  assert(m.etapa == AGUA);
  pins[Pines::IR[0]] = LOW;
  advance(20);
  assert(m.etapa == FALLO);
  expectOff();
  cmd("RUN 4");
  assert(m.etapa == FALLO);
  expectOff();
  std::cout << "OK conflicto IR y no rearme automatico\n";

  // Watchdog y paro global en banco.
  prep();
  cmd("DOSIF SELECT 3");
  cmd("DOSIF XRUN 0 1 100 10 200");
  assert(m.banco.ocupado());
  advance(3100, false);
  assert(m.etapa == FALLO);
  expectOff();
  prep();
  cmd("DOSIF SELECT 2");
  cmd("DOSIF RUN 150 1 5000 500");
  assert(m.banco.ocupado());
  cmd("RUN 4");
  assert(m.etapa == IDLE);
  assert(pins[Pines::BOMBA] == LOW);
  cmd("STOP");
  expectOff();
  assert(!m.armado);
  std::cout << "OK watchdog, exclusividad y STOP global\n";

  // HX711 desconectado y vaso retirado durante pedido.
  prep();
  cmd("RUN 4");
  hxReady = false;
  advance(450);
  assert(m.etapa == FALLO);
  expectOff();
  prep();
  cmd("RUN 4");
  hxRaw = 0;
  advance(200);
  assert(m.etapa == FALLO);
  expectOff();
  std::cout << "OK perdida de HX711 y vaso\n";

  // Perfil inválido no sobrescribe el perfil bueno; alimentación sin flujo no entrega.
  prep();
  cmd("DOSIF CONF 4 GIW 25 30 10 0 10 1 100 0 500 500 1");
  assert(m.dosis.perfiles[0].corte == 20);
  cmd("DOSIF CONF 4 GIW 25 20 10 0 10 1 100 0 500 500 1");
  cmd("RUN 4");
  hxRaw = 36000;
  advance(6400);
  travel(4);
  advance(4000);
  assert(m.etapa == FALLO);
  expectOff();
  std::cout << "OK limite de alimentacion sin flujo y perfil invalido\n";

  // Modo vueltas valida masa final y detiene si el resultado es insuficiente.
  prep();
  cmd("RUN 3");
  hxRaw = 36000;
  advance(6400);
  travel(3);
  advance(9000);
  assert(m.etapa == FALLO);
  expectOff();
  std::cout << "OK vueltas sin masa objetivo no entregan\n";

  // Sensor IR no alcanzado: límite 15 s de movimiento.
  prep();
  cmd("FORWARD");
  station(0);
  advance(15500);
  assert(m.etapa == FALLO);
  expectOff();
  assert(Serial.log.find("ERROR: CARRO_TIEMPO_TRAMO") != std::string::npos);
  std::cout << "OK timeout de movimiento sin IR\n";

  // El registro nuevo no afecta al PWM, a la polaridad ni a los perfiles.
  cmd("STOP");
  cmd("CFG TRAVEL 2");
  assert(m.carro.limiteTramoS == 2);
  cmd("CFG TRAVEL 0");
  cmd("CFG TRAVEL 61");
  assert(m.carro.limiteTramoS == 2);
  prep();
  cmd("FORWARD");
  cmd("CFG TRAVEL 5"); // prohibido mientras esté armado/en movimiento
  assert(m.carro.limiteTramoS == 2);
  station(0);
  advance(1100);
  station(4);
  station(0);
  advance(1100);
  station(3); // más de 2 s totales, pero ambos tramos dentro del plazo
  assert(m.etapa == MANUAL_CARRO);
  station(0);
  advance(1100);
  station(2);
  station(0);
  advance(1100);
  station(1);
  assert(m.etapa == IDLE && m.armado);
  expectOff();

  // También en retorno: el mismo sensor o uno detrás no renuevan el plazo.
  cmd("HOME");
  station(0);
  advance(1000);
  station(2);
  station(0);
  advance(1000);
  station(2);
  station(0);
  station(1); // detección hacia atrás
  advance(1100);
  assert(m.etapa == FALLO && !m.armado);
  expectOff();

  // Comprobar que el IR mantenido no renueva el plazo.
  cmd("STOP");
  station(5);
  cmd("ARM");
  cmd("FORWARD");
  advance(2050);
  assert(m.etapa == FALLO && !m.armado);
  expectOff();

  cmd("STOP");
  // La EEPROM debe conservar el último plazo válido si una escritura se corta.
  EEPROM.limite = 1;
  cmd("CFG TRAVEL 9");
  EEPROM.limite = -1;
  assert(m.carro.limiteTramoS == 2);
  uint16_t tramoGuardado = 0;
  assert(Memoria::cargar(Memoria::TRAMO, tramoGuardado) && tramoGuardado == 2);
  cmd("CFG TRAVEL 15"); // restaurar el valor habitual para el resto de ensayos
  std::cout << "OK plazo por tramo, IR repetido, avance/retorno y configuracion\n";
  // Configuración persistente, inversión y bloqueo de cambios en marcha.
  cmd("STOP");
  station(5);
  advance(250); // respetar el tiempo muerto de inversión tras el ensayo anterior
  cmd("CFG CAR 123 0");
  assert(m.carro.pwmObjetivo == 123 && !m.carro.invertir);
  cmd("ARM");
  cmd("FORWARD");
  advance(100);
  assert(m.carro.sentidoSalida() == 1);
  cmd("CFG CAR 160 1");
  assert(!m.carro.invertir && m.carro.pwmObjetivo == 123);
  cmd("STOP");
  expectOff();

  // Escritura interrumpida: el último registro válido y el RAM no cambian.
  EEPROM.limite = 1;
  cmd("CFG CAR 160 1");
  EEPROM.limite = -1;
  assert(!m.carro.invertir && m.carro.pwmObjetivo == 123);
  AjusteCarro guardado;
  assert(Memoria::cargar(Memoria::CARRO, guardado));
  assert(guardado.pwm == 123 && !guardado.invertir);

  // Editor de perfiles: conservar la agitación calibrada y los otros dos sabores.
  Perfil anterior = m.dosis.perfiles[0];
  Perfil otro = m.dosis.perfiles[1];
  cmd("CFG DOSE 4 1 25 22 1 100 15 10 0");
  assert(m.dosis.perfiles[0].corte == 22 && m.dosis.perfiles[0].objetivo == 25);
  assert(m.dosis.perfiles[0].dirAg == anterior.dirAg && m.dosis.perfiles[0].pwm == anterior.pwm);
  assert(m.dosis.perfiles[0].patron().intervalo == anterior.patron().intervalo);
  assert(m.dosis.perfiles[1].objetivo == otro.objetivo && m.dosis.perfiles[1].modo == otro.modo);
  cmd("CFG DOSE 4 1 25 26 1 100 15 10 0"); // corte inválido
  assert(m.dosis.perfiles[0].corte == 22);
  cmd("ARM");
  cmd("CFG DOSE 4 1 25 21 1 100 15 10 0");
  assert(m.dosis.perfiles[0].corte == 22); // prohibido guardar armado
  cmd("STOP");
  EEPROM.limite = 1;
  cmd("CFG DOSE 4 1 25 19 1 100 15 10 0");
  EEPROM.limite = -1;
  assert(m.dosis.perfiles[0].corte == 22);
  Perfil perfilGuardado;
  assert(Memoria::cargar(Memoria::PERFIL_X, perfilGuardado) && perfilGuardado.corte == 22);
  cmd("STATUS");
  assert(Serial.log.find("DOSECFG:0,1,25.000000,22.000000") != std::string::npos);

  // Usar el perfil guardado en una dosis manual con la planta de prueba.
  prep();
  station(4);
  cmd("DOSIF DOSE 4");
  assert(m.etapa == MANUAL_DOSIS);
  bool vioCola = false;
  uint32_t finManual = msNow + 20000;
  while (m.etapa == MANUAL_DOSIS && msNow < finManual) {
    if (msNow % 500 == 0) m.heartbeat();
    if (m.dosis.fase == D_FEED || m.dosis.fase == D_TAIL || m.dosis.fase == D_SETTLE)
      hxRaw = 11000 + 100L * std::min(m.dosis.eje.emitidos, uint32_t(25));
    tick();
    if (m.dosis.fase == D_TAIL) {
      vioCola = true;
      assert(m.dosis.ganancia >= 22 && pwmPins[Pines::AG_PWM] == 0);
    }
  }
  assert(vioCola && m.etapa == IDLE);
  expectOff();
  cmd("STOP");
  std::cout << "OK corte de agitador por perfil, restauracion EEPROM y dosis manual\n";

  cmd("CFG MOTOR 4 -1 -1 125 2 300 1000 200 2 100 400 200 200");
  assert(ajustesMotor[0].dirTornillo == -1 && ajustesMotor[0].patron.direccion == -1);
  assert(ajustesMotor[0].patron.modo == 2 && ajustesMotor[0].pwm == 125);
  assert(ajustesMotor[1].pwm == 100 && ajustesMotor[2].pwm == 100);
  cmd("CFG MOTOR 4 1 1 200 2 500 600 200 3 0 400 200 200"); // ciclo demasiado corto
  assert(ajustesMotor[0].pwm == 125);
  cmd("CFG APPLY 4");
  assert(m.dosis.perfiles[0].direccion == -1 && m.dosis.perfiles[0].dirAg == -1);
  assert(m.dosis.perfiles[0].patron().intervalo == 1000);
  assert(m.dosis.perfiles[0].objetivo == 25); // masa/limites conservados
  cmd("DOSIF CAL -224.5");
  assert(m.peso.escala() == -224.5f && !m.peso.tarado());
  // Simular corte de alimentación: RAM y autorización desaparecen, EEPROM no.
  m.~Maquina();
  new (&m) Maquina();
  for (byte c = 0; c < 3; ++c) ajustesMotor[c] = AjusteMotor();
  setup();
  expectOff();
  assert(!m.armado && !m.peso.tarado() && m.peso.escala() == -224.5f);
  assert(m.carro.pwmObjetivo == 123 && !m.carro.invertir);
  assert(m.carro.limiteTramoS == 15 && m.configTramoValida);
  assert(ajustesMotor[0].pwm == 125 && ajustesMotor[0].patron.modo == 2);
  assert(m.dosis.perfiles[0].direccion == -1 && m.dosis.perfiles[0].objetivo == 25);
  assert(m.dosis.perfiles[0].corte == 22 && m.dosis.perfiles[0].cola == 15);
  std::cout << "OK EEPROM: factor, carro, ajuste independiente, perfil y recuperacion de escritura interrumpida\n";

  // Comprobar los tres patrones en pines con sentido inicial independiente.
  station(5);
  cmd("ARM");
  const int escrituras = EEPROM.escrituras;
  cmd("DOSIF TESTPAT 2 1 -1 90 2 300 1000 200 2 0 400 200 200");
  advance(100);
  assert(m.dosis.agitadores.canal == 2 && m.dosis.agitadores.sentido == -1);
  advance(250);
  assert(m.dosis.agitadores.pwmActual == 0);
  advance(200);
  assert(m.dosis.agitadores.sentido == 1);
  advance(300);
  assert(m.dosis.agitadores.pwmActual == 0);
  advance(200);
  assert(m.dosis.agitadores.sentido == -1);
  cmd("STOP");
  expectOff();

  advance(200);
  cmd("ARM");
  cmd("DOSIF TESTPAT 3 1 1 100 1 200 500 200 2 0 400 200 200");
  advance(100);
  assert(m.dosis.agitadores.canal == 1 && m.dosis.agitadores.sentido == 1);
  advance(450);
  assert(m.dosis.agitadores.sentido == -1);
  advance(500);
  expectOff();

  // Conjunto: el tornillo gira en sentido propio, agitador tras el retardo.
  advance(200);
  cmd("DOSIF TESTPAIR 4 -1 1 110 0 200 400 200 2 100 60 200 100");
  advance(50);
  assert(m.dosis.eje.activo && m.dosis.eje.sentido == -1);
  assert(m.dosis.agitadores.pwmActual == 0);
  advance(120);
  assert(m.dosis.agitadores.sentido == 1);
  advance(750);
  expectOff();
  assert(EEPROM.escrituras == escrituras); // pruebas nunca escriben memoria
  cmd("STOP");
  std::cout << "OK patrones, retardo, giro independiente y STOP sin escrituras EEPROM\n";
  // Perfil experimental completo en RAM, incluso con una receta distinta.
  prep();
  station(4);
  const int escriturasExp = EEPROM.escrituras;
  const float corteGuardado = m.dosis.perfiles[0].corte;
  const int sentidoGuardado = m.dosis.perfiles[0].direccion;
  Serial.log.clear();
  cmd("DOSIF EXP 17 3 1 25 20 1 100 20 10 0 1 90 0 1 300 200 500 200"); // otra estacion
  assert(m.etapa == IDLE && m.dosis.idExperimento == 0);
  cmd("DOSIF EXP 17 4 1 25 20 1 100 20 10 0 1 90 0 1 300 200 500 200");
  assert(m.etapa == MANUAL_DOSIS && m.dosis.idExperimento == 17);
  assert(m.dosis.enCurso.corte == 20 && m.dosis.enCurso.pwm == 90);
  assert(m.dosis.perfiles[0].corte == corteGuardado && m.dosis.perfiles[0].direccion == sentidoGuardado);
  bool colaExp = false;
  uint32_t finExp = msNow + 20000;
  while (m.etapa == MANUAL_DOSIS && msNow < finExp) {
    if (msNow % 500 == 0) m.heartbeat();
    if (m.dosis.fase == D_FEED || m.dosis.fase == D_TAIL || m.dosis.fase == D_SETTLE)
      hxRaw = 11000 + 100L * std::min(m.dosis.eje.emitidos, uint32_t(25));
    tick();
    if (m.dosis.fase == D_TAIL) {
      colaExp = true;
      assert(m.dosis.ganancia >= 20 && pwmPins[Pines::AG_PWM] == 0);
    }
  }
  if (m.etapa != IDLE) std::cerr << Serial.log << "\n";
  assert(colaExp && m.etapa == IDLE && m.dosis.idExperimento == 0);
  assert(Serial.log.find("EXP START 17") != std::string::npos);
  assert(Serial.log.find("EXP DATA 17") != std::string::npos);
  assert(Serial.log.find("EXP CUT 17") != std::string::npos);
  assert(Serial.log.find("EXP END 17 1 1") != std::string::npos);
  assert(EEPROM.escrituras == escriturasExp);
  expectOff();
  // Cancelar y perder estación: no informar masa final estable y no escribir EEPROM.
  cmd("DOSIF EXP 18 4 2 25 25 1 25 0 10 0 -1 90 0 1 300 200 500 200");
  assert(m.etapa == MANUAL_DOSIS);
  cmd("STOP");
  assert(Serial.log.find("EXP END 18 4 0") != std::string::npos);
  expectOff();
  advance(1300);
  cmd("ARM");
  cmd("DOSIF EXP 19 4 2 25 25 1 25 0 10 0 -1 90 0 1 300 200 500 200");
  assert(m.etapa == MANUAL_DOSIS);
  station(0);
  assert(m.etapa == FALLO && !m.armado);
  assert(Serial.log.find("EXP END 19 3 0") != std::string::npos);
  assert(EEPROM.escrituras == escriturasExp);
  expectOff();
  cmd("STOP");
  prep();
  station(4);
  const int escriturasVueltas = EEPROM.escrituras;
  cmd("DOSIF EXP 20 4 2 25 25 1 20 0 10 0 1 90 0 1 300 200 500 200");
  assert(m.etapa == MANUAL_DOSIS);
  finExp = msNow + 15000;
  while (m.etapa == MANUAL_DOSIS && msNow < finExp) {
    if (msNow % 500 == 0) m.heartbeat();
    if (m.dosis.fase == D_FEED || m.dosis.fase == D_SETTLE)
      hxRaw = 11000 + 100L * m.dosis.eje.emitidos;
    tick();
  }
  assert(m.etapa == FALLO && !m.armado);
  assert(Serial.log.find("EXP END 20 2 1 20") != std::string::npos);
  assert(EEPROM.escrituras == escriturasVueltas);
  expectOff();
  cmd("STOP");
  std::cout << "OK ensayo temporal GIW, telemetria, cancelacion y estacion perdida\n";
  // Ambas copias inválidas: no permitir ARM con polaridad desconocida.
  EEPROM.datos[Memoria::direccion(Memoria::CARRO, 0)] = 0;
  EEPROM.datos[Memoria::direccion(Memoria::CARRO, 1)] = 0;
  m.~Maquina();
  new (&m) Maquina();
  setup();
  assert(!m.configCarroValida);
  cmd("ARM");
  assert(!m.armado);
  expectOff();
  cmd("CFG CAR 100 1");
  assert(m.configCarroValida && m.carro.invertir);
  expectOff();
  std::cout << "OK corrupcion de configuracion bloquea ARM hasta reparar\n";
  // Corrupción del nuevo registro también bloquea ARM, sin perder los otros datos.
  EEPROM.datos[Memoria::direccion(Memoria::TRAMO, 0)] = 0;
  EEPROM.datos[Memoria::direccion(Memoria::TRAMO, 1)] = 0;
  m.~Maquina();
  new (&m) Maquina();
  setup();
  assert(m.configCarroValida && !m.configTramoValida);
  cmd("ARM");
  assert(!m.armado);
  cmd("CFG TRAVEL 25");
  assert(m.configTramoValida && m.carro.limiteTramoS == 25);
  expectOff();
  return 0;
}
