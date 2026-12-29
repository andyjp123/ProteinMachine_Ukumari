// Sketch histórico de banda y bomba. Mantener separado del firmware integrado Mega V3.
/*
  BANDA TRANSPORTADORA + BOMBA DE AGUA EN ESTACIÓN 5
  Flujo: Estación 5 (Bomba 6,4s) -> [4, 3 o 2] -> Estación 1 -> Regreso a 5


  CONEXIONES:
    L298N IN1   -> Arduino D9
    L298N IN2   -> Arduino D8
    L298N ENA   -> Arduino D10 (PWM)
    RELAY BOMBA -> Arduino D12 (Active LOW: LOW = Encendida, HIGH = Apagada)
    SENSOR IR 1 -> Arduino D2 (Estación 1 - Fin)
    SENSOR IR 2 -> Arduino D3 (Estación 2)
    SENSOR IR 3 -> Arduino D4 (Estación 3)
    SENSOR IR 4 -> Arduino D5 (Estación 4)
    SENSOR IR 5 -> Arduino D6 (Estación 5 - Inicio + Agua)
*/


const byte IN1_PIN = 9;
const byte IN2_PIN = 8;
const byte ENA_PIN = 10;
const byte RELAY_PIN = 12;


const byte NUM_SENSORS = 5;
const byte IR_PINS[5] = {2, 3, 4, 5, 6}; // D2=Est.1 ... D6=Est.5


enum MotorDirection {
  STOPPED,
  TO_STATION_1, // Avance: 5 -> 4 -> 3 -> 2 -> 1
  TO_STATION_5  // Retorno: 1 -> 2 -> 3 -> 4 -> 5
};


enum ProcessState {
  STATE_IDLE,
  STATE_HOMING_TO_5,
  STATE_PUMPING_AT_5,
  STATE_GOING_TO_SELECTED,
  STATE_PAUSE_AT_SELECTED,
  STATE_GOING_TO_1,
  STATE_PAUSE_AT_1,
  STATE_RETURNING_TO_5,
  STATE_MANUAL_TO_1,
  STATE_MANUAL_TO_5
};


MotorDirection motorDirection = STOPPED;
ProcessState currentState = STATE_IDLE;


int targetPWM = 135;
int currentPWM = 0;
bool invertMotor = true; // Corregido para que avance hacia Estación 1


const unsigned long RAMP_INTERVAL_MS = 12;
unsigned long previousRampTime = 0;


const unsigned long PUMP_DURATION_MS = 6400;   // 6,4 segundos de agua en Estación 5
const unsigned long DWELL_TIME_MS = 3000;      // 3 segundos de pausa en estaciones
const unsigned long MOTION_TIMEOUT_MS = 15000; // Máx 15s por movimiento
unsigned long stateTimer = 0;


// Control manual de bomba
bool manualPumpActive = false;
unsigned long manualPumpTimer = 0;


int selectedStationIdx = -1; // 3=Est.4, 2=Est.3, 1=Est.2
bool autoReturnTo5 = true;
int confirmCount = 0;


unsigned long lastTelemetryTime = 0;
String command = "";


// Prototipos
void startProcess(int workStationIdx);
void goHomeTo5();
void startManualTravel(MotorDirection dir);
void updateStateMachine();
void updateManualPump();
void turnPumpOn();
void turnPumpOff();
void engageMotor(MotorDirection dir);
void stopMotorInternal();
void stopAll();
void updateMotorSpeed();
void readSerialCommands();
void processCommand(String cmd);
void sendTelemetry();


void setup() {
  // Asegurar que la bomba arranque apagada (Active LOW)
  digitalWrite(RELAY_PIN, HIGH);
  pinMode(RELAY_PIN, OUTPUT);


  pinMode(IN1_PIN, OUTPUT);
  pinMode(IN2_PIN, OUTPUT);
  pinMode(ENA_PIN, OUTPUT);


  for (int i = 0; i < NUM_SENSORS; i++) {
    pinMode(IR_PINS[i], INPUT_PULLUP);
  }


  digitalWrite(IN1_PIN, LOW);
  digitalWrite(IN2_PIN, LOW);
  analogWrite(ENA_PIN, 0);


  Serial.begin(115200);
  delay(200);
  Serial.println("LISTO: Sistema listo. Coloca el objeto en Estacion 5 y elige 4, 3 o 2.");
}


void loop() {
  updateStateMachine();
  updateManualPump();
  readSerialCommands();
  updateMotorSpeed();
  sendTelemetry();
}


// ==================================================
// CONTROL DE BOMBA DE AGUA (RELAY D12)
// ==================================================


void turnPumpOn() {
  digitalWrite(RELAY_PIN, LOW); // Active LOW: enciende el relé
}


void turnPumpOff() {
  digitalWrite(RELAY_PIN, HIGH); // Apaga el relé
  manualPumpActive = false;
}


void updateManualPump() {
  if (manualPumpActive && (millis() - manualPumpTimer >= PUMP_DURATION_MS)) {
    turnPumpOff();
    Serial.println("Bomba apagada (prueba manual finalizada).");
  }
}


// ==================================================
// MÁQUINA DE ESTADOS DEL RECORRIDO
// ==================================================


void goHomeTo5() {
  if (currentState == STATE_PUMPING_AT_5 || manualPumpActive) {
    Serial.println("Bomba apagada.");
  }
  turnPumpOff();
  selectedStationIdx = -1;
  if (digitalRead(IR_PINS[4]) == LOW) {
    stopMotorInternal();
    currentState = STATE_IDLE;
    Serial.println("LISTO: Objeto ya esta en Estacion 5");
    return;
  }
  confirmCount = 0;
  stateTimer = millis();
  currentState = STATE_HOMING_TO_5;
  engageMotor(TO_STATION_5);
  Serial.println("Buscando inicio en Estacion 5...");
}


void startManualTravel(MotorDirection dir) {
  if (currentState == STATE_PUMPING_AT_5 || manualPumpActive) {
    Serial.println("Bomba apagada.");
  }
  turnPumpOff();
  selectedStationIdx = -1;
  confirmCount = 0;
  byte sensorIdx = dir == TO_STATION_1 ? 0 : 4;
  if (digitalRead(IR_PINS[sensorIdx]) == LOW) {
    stopMotorInternal();
    currentState = STATE_IDLE;
    Serial.print("LISTO: Objeto ya esta en Estacion ");
    Serial.println(sensorIdx + 1);
    return;
  }
  stateTimer = millis();
  currentState = dir == TO_STATION_1 ? STATE_MANUAL_TO_1 : STATE_MANUAL_TO_5;
  engageMotor(dir);
  Serial.println(dir == TO_STATION_1 ? "Manual: Avanzando hacia 1" : "Manual: Regresando hacia 5");
}


void startProcess(int workStationIdx) {
  if (currentState != STATE_IDLE || manualPumpActive) {
    Serial.println("OCUPADO: Espera a que termine la operacion.");
    return;
  }
  if (workStationIdx < 1 || workStationIdx > 3) {
    Serial.println("ERROR: Selecciona Estacion 4, 3 o 2");
    return;
  }


  if (digitalRead(IR_PINS[workStationIdx]) == LOW) {
    Serial.print("ERROR: El Sensor ");
    Serial.print(workStationIdx + 1);
    Serial.println(" ya detecta presencia antes de iniciar.");
    return;
  }


  turnPumpOff();
  selectedStationIdx = workStationIdx;
  confirmCount = 0;


  // Paso 1: Si ya está en Estación 5, activa el agua antes de avanzar
  if (digitalRead(IR_PINS[4]) == LOW) {
    stopMotorInternal();
    stateTimer = millis();
    currentState = STATE_PUMPING_AT_5;
    turnPumpOn();
    Serial.println("Iniciando en Estacion 5: Bomba de agua encendida (6.4s)...");
  } else {
    // Si no está en Estación 5, primero lleva el objeto al inicio
    stateTimer = millis();
    currentState = STATE_HOMING_TO_5;
    engageMotor(TO_STATION_5);
    Serial.println("Moviendo primero al inicio (Estacion 5)...");
  }
}


void updateStateMachine() {
  unsigned long now = millis();

  if (motorDirection != STOPPED && now - stateTimer >= MOTION_TIMEOUT_MS) {
    stopAll();
    Serial.println("ERROR: Tiempo agotado durante el movimiento");
    return;
  }

  switch (currentState) {
    case STATE_IDLE:
      break;


    case STATE_HOMING_TO_5:
      if (digitalRead(IR_PINS[4]) == LOW) {
        confirmCount++;
        if (confirmCount >= 4) {
          stopMotorInternal();
          confirmCount = 0;
          if (selectedStationIdx != -1) {
            stateTimer = now;
            currentState = STATE_PUMPING_AT_5;
            turnPumpOn();
            Serial.println("En Estacion 5: Bomba de agua encendida (6.4s)...");
          } else {
            currentState = STATE_IDLE;
            Serial.println("LISTO: Objeto en Estacion 5");
          }
        }
      } else {
        confirmCount = 0;
      }
      break;


    case STATE_PUMPING_AT_5:
      if (now - stateTimer >= PUMP_DURATION_MS) {
        turnPumpOff();
        confirmCount = 0;
        stateTimer = now;
        currentState = STATE_GOING_TO_SELECTED;
        engageMotor(TO_STATION_1);
        Serial.print("Bomba apagada. Avanzando de 5 -> Estacion ");
        Serial.println(selectedStationIdx + 1);
      }
      break;


    case STATE_GOING_TO_SELECTED:
      if (digitalRead(IR_PINS[selectedStationIdx]) == LOW) {
        confirmCount++;
        if (confirmCount >= 4) {
          stopMotorInternal();
          confirmCount = 0;
          stateTimer = now;
          currentState = STATE_PAUSE_AT_SELECTED;
          Serial.print("LLEGADO A ESTACION ");
          Serial.print(selectedStationIdx + 1);
          Serial.println(" (Pausa 3s)...");
        }
      } else {
        confirmCount = 0;
      }
      break;


    case STATE_PAUSE_AT_SELECTED:
      if (now - stateTimer >= DWELL_TIME_MS) {
        confirmCount = 0;
        stateTimer = now;
        currentState = STATE_GOING_TO_1;
        engageMotor(TO_STATION_1);
        Serial.println("Continuando hacia Estacion 1 (Fin)...");
      }
      break;


    case STATE_GOING_TO_1:
      if (digitalRead(IR_PINS[0]) == LOW) {
        confirmCount++;
        if (confirmCount >= 4) {
          stopMotorInternal();
          confirmCount = 0;
          stateTimer = now;
          currentState = STATE_PAUSE_AT_1;
          Serial.println("LLEGADO A ESTACION 1 (Fin - Pausa 3s)...");
        }
      } else {
        confirmCount = 0;
      }
      break;


    case STATE_PAUSE_AT_1:
      if (now - stateTimer >= DWELL_TIME_MS) {
        if (autoReturnTo5) {
          confirmCount = 0;
          stateTimer = now;
          currentState = STATE_RETURNING_TO_5;
          engageMotor(TO_STATION_5);
          Serial.println("Regresando a Estacion 5...");
        } else {
          selectedStationIdx = -1;
          currentState = STATE_IDLE;
          Serial.println("PROCESO FINALIZADO EN ESTACION 1");
        }
      }
      break;


    case STATE_RETURNING_TO_5:
      if (digitalRead(IR_PINS[4]) == LOW) {
        confirmCount++;
        if (confirmCount >= 4) {
          stopMotorInternal();
          confirmCount = 0;
          selectedStationIdx = -1;
          currentState = STATE_IDLE;
          Serial.println("CICLO COMPLETADO - DE REGRESO EN ESTACION 5");
        }
      } else {
        confirmCount = 0;
      }
      break;

    case STATE_MANUAL_TO_1:
    case STATE_MANUAL_TO_5: {
      byte sensorIdx = currentState == STATE_MANUAL_TO_1 ? 0 : 4;
      if (digitalRead(IR_PINS[sensorIdx]) == LOW) {
        if (++confirmCount >= 4) {
          stopMotorInternal();
          confirmCount = 0;
          currentState = STATE_IDLE;
          Serial.print("LISTO: Objeto en Estacion ");
          Serial.println(sensorIdx + 1);
        }
      } else {
        confirmCount = 0;
      }
      break;
    }
  }
}


// ==================================================
// CONTROL DE MOTOR Y RAMPA PWM
// ==================================================


void engageMotor(MotorDirection dir) {
  if (motorDirection != STOPPED && motorDirection != dir && currentPWM > 0) {
    analogWrite(ENA_PIN, 0);
    currentPWM = 0;
    delay(150);
  }


  bool goForwardPins = (dir == TO_STATION_1);
  if (invertMotor) goForwardPins = !goForwardPins;


  if (goForwardPins) {
    digitalWrite(IN1_PIN, HIGH);
    digitalWrite(IN2_PIN, LOW);
  } else {
    digitalWrite(IN1_PIN, LOW);
    digitalWrite(IN2_PIN, HIGH);
  }


  motorDirection = dir;
  currentPWM = 0;
  analogWrite(ENA_PIN, 0);
}


void stopMotorInternal() {
  motorDirection = STOPPED;
  currentPWM = 0;
  analogWrite(ENA_PIN, 0);
  digitalWrite(IN1_PIN, LOW);
  digitalWrite(IN2_PIN, LOW);
}


void stopAll() {
  turnPumpOff(); // Apaga también la bomba por seguridad
  currentState = STATE_IDLE;
  selectedStationIdx = -1;
  confirmCount = 0;
  stopMotorInternal();
  Serial.println("Sistema detenido manualmente (Motor y Bomba OFF)");
}


void updateMotorSpeed() {
  if (motorDirection == STOPPED) {
    currentPWM = 0;
    analogWrite(ENA_PIN, 0);
    return;
  }


  unsigned long now = millis();
  if (now - previousRampTime < RAMP_INTERVAL_MS) return;
  previousRampTime = now;


  if (currentPWM < targetPWM) currentPWM++;
  else if (currentPWM > targetPWM) currentPWM--;


  analogWrite(ENA_PIN, currentPWM);
}


// ==================================================
// COMUNICACIÓN SERIAL
// ==================================================


void sendTelemetry() {
  unsigned long now = millis();
  if (now - lastTelemetryTime >= 250) {
    lastTelemetryTime = now;
    Serial.print("SENS:");
    for (int i = 0; i < NUM_SENSORS; i++) {
      Serial.print(digitalRead(IR_PINS[i]) == LOW ? "1" : "0");
      if (i < NUM_SENSORS - 1) Serial.print(",");
    }
    Serial.println();
  }
}


void readSerialCommands() {
  while (Serial.available() > 0) {
    char c = Serial.read();
    if (c == '\n') {
      command.trim();
      if (command.length() > 0) processCommand(command);
      command = "";
    } else if (c != '\r') {
      command += c;
    }
  }
}


void processCommand(String cmd) {
  if (cmd.startsWith("RUN ")) {
    int st = cmd.substring(4).toInt();
    startProcess(st - 1);
  }
  else if (cmd == "HOME") {
    goHomeTo5();
  }
  else if (cmd == "PUMP") {
    if (currentState == STATE_IDLE && !manualPumpActive) {
      manualPumpActive = true;
      manualPumpTimer = millis();
      turnPumpOn();
      Serial.println("Prueba manual: Bomba encendida por 6.4s...");
    } else {
      Serial.println("OCUPADO: Espera a que termine la operacion.");
    }
  }
  else if (cmd == "STOP") {
    stopAll();
  }
  else if (cmd == "INVERT") {
    invertMotor = !invertMotor;
    Serial.print("Sentido de motor invertido: ");
    Serial.println(invertMotor ? "SI" : "NO");
  }
  else if (cmd == "RETURN_ON") {
    autoReturnTo5 = true;
    Serial.println("Retorno automatico a Estacion 5: ACTIVADO");
  }
  else if (cmd == "RETURN_OFF") {
    autoReturnTo5 = false;
    Serial.println("Retorno automatico a Estacion 5: DESACTIVADO");
  }
  else if (cmd == "FORWARD") {
    startManualTravel(TO_STATION_1);
  }
  else if (cmd == "REVERSE") {
    startManualTravel(TO_STATION_5);
  }
  else if (cmd.startsWith("SPEED ")) {
    targetPWM = constrain(cmd.substring(6).toInt(), 0, 255);
    Serial.print("PWM objetivo: ");
    Serial.println(targetPWM);
  } else {
    Serial.println("ERROR: Comando desconocido");
  }
}
