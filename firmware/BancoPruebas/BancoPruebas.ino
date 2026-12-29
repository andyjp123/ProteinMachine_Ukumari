// Sketch histórico de ensayos GIW de un solo dosificador. No utiliza el pinout Mega V3.
// Dosificación por ganancia de peso. HX711 bogde, plataforma vacía al arrancar.
#define HX_ENABLED 1
const byte HX_DT_PIN = 12;
const byte HX_SCK_PIN = 13;
const float factor = 224.0f; // Factor calibrado, cuentas por gramo.
const byte HX_AVERAGE_SAMPLES = 10; // Promedio móvil, no espera 10 conversiones
#if HX_ENABLED
#include <HX711.h> // HX711 de bogde/Bogdan Necula
HX711 balanza;
bool hxConfigured = false;
bool hxTaring = false, hxTared = false;
byte tareCount = 0;
long tareSum = 0;
unsigned long tareStarted = 0;
float hxSamples[HX_AVERAGE_SAMPLES], hxSum = 0;
byte hxCount = 0, hxIndex = 0;
void resetHxAverage() {
  hxCount = hxIndex = 0;
  hxSum = 0;
}
void beginTare() {
  hxTaring = true;
  hxTared = false;
  tareCount = 0;
  tareSum = 0;
  tareStarted = millis();
  resetHxAverage();
  Serial.println("TARE START");
}
void reportTare() {
  Serial.println(hxTaring ? "TARE START" : hxTared ? "TARE DONE" : "TARE REQUIRED");
}
#endif
#include <stdlib.h>
#include <string.h>
#include <errno.h>
const byte ENABLE_PIN = 10, IN1_PIN = 11, IN2_PIN = 9;
// Enable activo HIGH. Compatible con puentes de interfaz EN/IN1/IN2 (p.ej. L298N).
enum State {
  IDLE, WAIT_START, FIRST, WAIT_RETURN, SECOND
};
State state = IDLE;
char buffer[128];
byte used = 0;
bool overflow = false, cycle = false;
int pwm = 0, direction = 1, dcOutput = 0;
unsigned long duration = 0, pauseMs = 1000, since = 0, heartbeat = 0;
void off() {
  dcOutput = 0;
  analogWrite(ENABLE_PIN, 0);
  digitalWrite(IN1_PIN, LOW);
  digitalWrite(IN2_PIN, LOW);
}
void halt(const char * msg) {
  off();
  state = IDLE;
  cycle = false;
  Serial.println(msg);
}
void drive(int dir) {
  off();
  digitalWrite(IN1_PIN, dir > 0 ? HIGH : LOW);
  digitalWrite(IN2_PIN, dir > 0 ? LOW : HIGH);
  analogWrite(ENABLE_PIN, pwm);
  dcOutput = pwm;
  since = millis();
}
bool number(char * s, long & v) {
  if (!s || !* s) return false;
  char * end;
  errno = 0;
  v = strtol(s, & end, 10);
  return !errno && * end == '\0';
}
// Motor de pasos X: pulsos generados sin modificar temporizadores PWM.
const byte X_STEP = 2, X_DIR = 5, X_ENABLE = 8;
bool xBusy = false, xContinuous = false;
unsigned long xRemaining = 0, xPeriod = 5000, xLast = 0;
unsigned long xEmitted = 0, xTarget = 0, xStepsPerRev = 200;
// Dosificación: tornillo continuo con sentido fijo elegido al arrancar.
bool doseActive = false;
bool doseGravimetric = false, doseFeedActive = false, dosePriming = false;
unsigned long dosePrimeMs = 0;
unsigned long doseFeedLimit = 0, doseAgStart = 0, doseAgOn = 5000, doseAgPause = 500;
void doseFeedOff(unsigned long tailSteps) {
  doseFeedActive = false;
  off();
  state = IDLE;
  unsigned long end = xEmitted + tailSteps;
  if (end < xTarget) xTarget = end;
  Serial.print("D_FEED_OFF ");
  Serial.print(millis());
  Serial.print(' ');
  Serial.println(xEmitted);
}
void doseAgTick() {
  if (!doseGravimetric || !doseActive || !doseFeedActive) return;
  unsigned long phase = (millis() - doseAgStart) % (2 * doseAgOn + 2 * doseAgPause);
  bool on = phase < doseAgOn || (phase >= doseAgOn + doseAgPause && phase < 2 * doseAgOn + doseAgPause);
  int dir = phase < doseAgOn ? 1 : -1;
  if (on && state == IDLE) {
    drive(dir);
    state = FIRST;
  }
  else if (!on && state != IDLE) {
    off();
    state = IDLE;
  }
}
void reportXCount() {
  Serial.print("XCOUNT ");
  Serial.print(millis());
  Serial.print(' ');
  Serial.print(xEmitted);
  Serial.print(' ');
  Serial.print(xStepsPerRev);
  Serial.print(' ');
  Serial.println(xTarget);
}
void xHalt(const char * message) {
  digitalWrite(X_STEP, LOW);
  digitalWrite(X_ENABLE, HIGH);
  if (doseActive) {
    off();
    state = IDLE;
    cycle = false;
  }
  doseFeedActive = doseGravimetric = dosePriming = false;
  xBusy = false;
  doseActive = false;
  xRemaining = 0;
  reportXCount();
  Serial.println(message);
}
bool pattern = false, patternAgitator = false;
unsigned long patternStart = 0, patternInterval = 3000, patternOn = 1000, patternDelay = 0, patternPause = 500;
byte patternMode = 0;
void patternEnd(const char * why) {
  pattern = false;
  off();
  state = IDLE;
  cycle = false;
  digitalWrite(X_STEP, LOW);
  digitalWrite(X_ENABLE, HIGH);
  xBusy = false;
  xRemaining = 0;
  reportXCount();
  Serial.print(why);
  Serial.print(' ');
  Serial.println(millis());
}
void patternTick() {
  if (!pattern) return;
  unsigned long elapsed = millis() - patternStart;
  bool on = false;
  int targetDir = direction;
  if (patternAgitator && elapsed >= patternDelay) {
    unsigned long local = elapsed - patternDelay;
    unsigned long slot = local / patternInterval, phase = local % patternInterval;
    if (patternMode == 1) {
      // alterna el sentido de cada activación
      targetDir = (slot % 2) ? -direction: direction;
      on = phase < patternOn;
    } else if (patternMode == 2) {
      // ambos sentidos en cada ciclo
      if (phase < patternOn) on = true;
      else if (phase >= patternOn + patternPause && phase < 2 * patternOn + patternPause) {
        on = true;
        targetDir = -direction;
      }
    } else on = phase < patternOn;
  }
  if (on && state == IDLE) {
    drive(targetDir);
    state = FIRST;
    Serial.print("P_DC_ON ");
    Serial.println(targetDir);
  }
  else if (!on && state != IDLE) {
    off();
    state = IDLE;
    Serial.println("P_DC_OFF");
  }
}
void xRun() {
  if (!xBusy) return;
  if (doseGravimetric && dosePriming) {
    if ((unsigned long)(millis() - doseAgStart) < dosePrimeMs) return;
    dosePriming = false;
    digitalWrite(X_ENABLE, LOW);
    xLast = micros();
    Serial.print("D_SCREW_START ");
    Serial.println(millis());
    return;
  }
  unsigned long now = micros();
  if ((unsigned long)(now - xLast) < xPeriod) return;
  xLast = now;
  digitalWrite(X_STEP, HIGH);
  delayMicroseconds(3);
  digitalWrite(X_STEP, LOW);
  ++xEmitted;
  if (doseGravimetric && doseFeedActive && xEmitted >= doseFeedLimit) {
    Serial.println("D_FEED_LIMIT");
    xHalt("X_STOPPED");
    return;
  }
  if (doseGravimetric && xEmitted >= xTarget) {
    xHalt("X_DONE");
    return;
  }
  if (!xContinuous &&--xRemaining == 0) {
    if (pattern) patternEnd("P_DONE");
    else xHalt("X_DONE");
  }
}
void printCalibration() {
  Serial.print("CAL ");
  Serial.println(factor, 6);
}
void reportState() {
  Serial.print("STATE BANCO_V9_GIW ");
  Serial.print(state != IDLE ? 1 : 0);
  Serial.print(' ');
  Serial.print(xBusy ? 1 : 0);
  Serial.print(' ');
  Serial.println(pattern ? 1 : 0);
}
void command(char * line) {
  if (!strcmp(line, "HELLO")) {
    Serial.println("READY BANCO_V9_GIW");
    printCalibration();
#if HX_ENABLED
    reportTare();
#endif
    reportXCount();
    Serial.println("CAP STATE");
    reportState();
#if !HX_ENABLED
    Serial.println("HX DISABLED");
#endif
    return;
  }
  if (!strcmp(line, "STATUS")) {
    reportState();
    return;
  }
  if (!strcmp(line, "PING")) {
    heartbeat = millis();
    Serial.println("PONG");
    return;
  }
  if (!strcmp(line, "STOP")) {
    if (pattern) patternEnd("P_ABORT");
    else {
      halt("STOPPED");
      xHalt("X_STOPPED");
    }
    return;
  }
  if (!strcmp(line, "TARE")) {
    if (pattern || xBusy || state != IDLE) {
      Serial.println("TARE BUSY");
      return;
    }
#if HX_ENABLED
    if (hxConfigured) beginTare();
    else Serial.println("TARE UNAVAILABLE");
#else
    Serial.println("TARE UNAVAILABLE");
#endif
    return;
  }
#if HX_ENABLED
  if (hxTaring) {
    Serial.println("ERR TARE_ACTIVE");
    return;
  }
#endif
  if (pattern) {
    Serial.println("ERR PATTERN_ACTIVE");
    return;
  }
  if (!strncmp(line, "FEEDOFF ", 8)) {
    long tail;
    char * arg = line + 8;
    if (!number(arg, tail) || tail < 1 || tail > 1000000L) {
      Serial.println("ERR TAIL_RANGE");
      return;
    }
    if (!doseActive || !doseGravimetric) {
      Serial.println("ERR NO_GRAVIMETRIC_DOSE");
      return;
    }
    // Idempotente: una repetición confirma el corte sin extender la descarga.
    if (dosePriming) {
      Serial.println("ERR PRIMING_ACTIVE");
      return;
    }
    if (doseFeedActive) doseFeedOff((unsigned long) tail);
    else {
      Serial.print("D_FEED_OFF ");
      Serial.print(millis());
      Serial.print(' ');
      Serial.println(xEmitted);
    }
    return;
  }
  if (doseActive && strcmp(line, "XSTOP")) {
    Serial.println("ERR DOSE_ACTIVE");
    return;
  }
  if (!strcmp(line, "XZERO")) {
    if (xBusy) {
      Serial.println("X_ERR BUSY");
      return;
    }
    xEmitted = 0;
    xTarget = 0;
    reportXCount();
    return;
  }
  if (!strcmp(line, "DCSTOP")) {
    halt("STOPPED");
    return;
  }
  if (!strcmp(line, "XSTOP")) {
    xHalt("X_STOPPED");
    return;
  }
  if (!strncmp(line, "GDOSE ", 6)) {
    strtok(line, " ");
    long v[9];
    for (byte i = 0; i < 9; i++) if (!number(strtok(NULL, " "), v[i])) {
      Serial.println("X_ERR GDOSE_RANGE");
      return;
    }
    if (strtok(NULL, " ") || v[0] < 1 || v[0] > 1000000L || v[1] < 1 || v[1] > 1000000L ||
      v[0] + v[1] > 1000000L || v[2] < 1 || v[2] > 1000 || v[3] < 1 || v[3] > 10000 ||
      (v[4] != 1 && v[4] != -1) || v[5] < 1 || v[5] > 255 || v[6] < 100 || v[6] > 60000 ||
          v[7] < 200 || v[7] > 30000 || v[8] < 0 || v[8] > 10) {
      Serial.println("X_ERR GDOSE_RANGE");
      return;
    }
    if (xBusy || state != IDLE) {
      Serial.println("X_ERR BUSY");
      return;
    }
#if HX_ENABLED
    if (!hxTared) {
      Serial.println("X_ERR TARE_REQUIRED");
      return;
    }
#else
    Serial.println("X_ERR HX_REQUIRED");
    return;
#endif
    xEmitted = 0;
    xTarget = v[0] + v[1];
    xStepsPerRev = v[3];
    xPeriod = 1000000UL / v[2];
    xContinuous = false;
    xRemaining = xTarget;
    digitalWrite(X_DIR, v[4] > 0 ? HIGH : LOW);
    doseFeedLimit = v[0];
    pwm = v[5];
    doseAgOn = v[6];
    doseAgPause = v[7];
    off();
    state = IDLE;
    cycle = false;
    digitalWrite(X_STEP, LOW);
    digitalWrite(X_ENABLE, LOW);
    dosePrimeMs = (unsigned long) v[8] * 2UL * (doseAgOn + doseAgPause);
    dosePriming = true;
    digitalWrite(X_ENABLE, HIGH); // El tornillo permanece deshabilitado durante la agitación previa.
    xBusy = doseActive = doseGravimetric = doseFeedActive = true;
    heartbeat = doseAgStart = millis();
    xLast = micros();
    doseAgTick();
    Serial.print("D_START ");
    Serial.println(millis());
    reportXCount();
    return;
  }
  if (!strncmp(line, "PAT ", 4)) {
    strtok(line, " ");
    long v[12];
    for (byte i = 0; i < 12; i++) if (!number(strtok(NULL, " "), v[i])) {
      Serial.println("ERR PAT_RANGE");
      return;
    }
    // pulses,speed,xdir,pwm,dcdir,on,interval,delay,enabled,dc_mode,pause,steps_per_rev
    if (strtok(NULL, " ") || v[0] < 1 || v[0] > 1000000L || v[1] < 1 || v[1] > 1000 ||
      (v[2] != 1 && v[2] != -1) || v[3] < 0 || v[3] > 255 || (v[4] != 1 && v[4] != -1) ||
      v[5] < 100 || v[5] > 3600000L || v[6] < 100 || v[6] > 3600000L || v[5] > v[6] ||
      v[7] < 0 || v[7] > 3600000L || (v[8] != 0 && v[8] != 1) || v[9] < 0 || v[9] > 2 ||
          v[10] < 200 || v[10] > 30000 || v[11] < 1 || v[11] > 10000) {
      Serial.println("ERR PAT_RANGE");
      return;
    }
    if (v[8] && ((v[9] == 1 && v[6] < v[5] + v[10]) || (v[9] == 2 && v[6] < 2 * v[5] + 2 * v[10]))) {
      Serial.println("ERR PAT_PAUSE");
      return;
    }
    if (xBusy || state != IDLE) {
      Serial.println("ERR BUSY");
      return;
    }
    xEmitted = 0;
    xTarget = v[0];
    xStepsPerRev = v[11];
    patternMode = v[9];
    patternPause = v[10];
    xRemaining = v[0];
    xPeriod = 1000000UL / v[1];
    xContinuous = false;
    pwm = v[3];
    direction = v[4];
    patternOn = v[5];
    patternInterval = v[6];
    patternDelay = v[7];
    patternAgitator = v[8];
    off();
    digitalWrite(X_STEP, LOW);
    digitalWrite(X_DIR, v[2] > 0 ? HIGH : LOW);
    digitalWrite(X_ENABLE, LOW);
    xLast = micros();
    heartbeat = patternStart = millis();
    xBusy = pattern = true;
    Serial.print("P_START ");
    Serial.println(patternStart);
    reportXCount();
    patternTick();
    return;
  }
  if (!strncmp(line, "XRUN ", 5)) {
    strtok(line, " ");
    long v[5];
    for (byte i = 0; i < 5; i++) if (!number(strtok(NULL, " "), v[i])) {
      Serial.println("X_ERR RANGE");
      return;
    }
    // XRUN modo(0=finito/1=continuo) sentido pulsos velocidad_pasos_s
    if (strtok(NULL, " ") || (v[0] != 0 && v[0] != 1) || (v[1] != 1 && v[1] != -1) ||
      v[2] < 1 || v[2] > 1000000L || v[3] < 1 || v[3] > 1000 || v[4] < 1 || v[4] > 10000) {
      Serial.println("X_ERR RANGE");
      return;
    }
    if (xBusy) {
      Serial.println("X_ERR BUSY");
      return;
    }
    xEmitted = 0;
    xTarget = v[0] ? 0 : v[2];
    xStepsPerRev = v[4];
    xContinuous = v[0];
    xRemaining = v[2];
    xPeriod = 1000000UL / v[3];
    digitalWrite(X_STEP, LOW);
    digitalWrite(X_DIR, v[1] > 0 ? HIGH : LOW);
    digitalWrite(X_ENABLE, LOW);
    xLast = micros();
    heartbeat = millis();
    xBusy = true;
    reportXCount();
    Serial.println("X_BUSY");
    return;
  }
  char * kind = strtok(line, " ");
  if (!kind || (strcmp(kind, "RUN") && strcmp(kind, "CYCLE"))) {
    Serial.println("ERR COMMAND");
    return;
  }
  long values[4];
  for (byte i = 0; i < 4; i++) {
    if (!number(strtok(NULL, " "), values[i])) {
      Serial.println("ERR RANGE");
      return;
    }
  }
  if (strtok(NULL, " ") || values[0] < 0 || values[0] > 255 ||
    (values[1] != 1 && values[1] != -1) || values[2] < 100 || values[2] > 3600000L ||
    values[3] < 200 || values[3] > 30000) {
    Serial.println("ERR RANGE");
    return;
  }
  if (state != IDLE) {
    Serial.println("ERR BUSY");
    return;
  }
  pwm = values[0];
  direction = values[1];
  duration = values[2];
  pauseMs = values[3];
  cycle = !strcmp(kind, "CYCLE");
  off();
  since = heartbeat = millis();
  state = WAIT_START;
  Serial.println("WAIT_START");
}
void setup() {
  digitalWrite(ENABLE_PIN, LOW);
  pinMode(ENABLE_PIN, OUTPUT);
  digitalWrite(IN1_PIN, LOW);
  pinMode(IN1_PIN, OUTPUT);
  digitalWrite(IN2_PIN, LOW);
  pinMode(IN2_PIN, OUTPUT);
  // Deshabilita los drivers de pasos del shield; no usa sus salidas de potencia.
  digitalWrite(8, HIGH);
  pinMode(8, OUTPUT);
  pinMode(X_STEP, OUTPUT);
  pinMode(X_DIR, OUTPUT);
  digitalWrite(X_STEP, LOW);
  off();
  Serial.begin(115200);
  Serial.println("READY BANCO_V9_GIW");
  printCalibration();
  Serial.println("CAP STATE");
  reportState();
#if HX_ENABLED
  balanza.begin(HX_DT_PIN, HX_SCK_PIN);
  balanza.set_scale(factor);
  hxConfigured = true;
  beginTare();
#else
  Serial.println("HX DISABLED");
#endif
}
void hxTick() {
#if HX_ENABLED
  static unsigned long last = 0, lastGood = 0, report = 0;
  unsigned long now = millis();
  if (!hxConfigured) return;
  if (hxTaring && now - tareStarted > 5000) {
    hxTaring = false;
    resetHxAverage();
    Serial.println("TARE FAILED");
  }
  if (now - last >= 100 && balanza.is_ready()) {
    last = now;
    // Una sola conversión por iteración; sin rangos RAW de calibración/presencia.
    long reading = balanza.read();
    lastGood = now;
    if (reading >= 8388607L || reading <= -8388608L) {
      resetHxAverage();
      hxTared = false;
      if (hxTaring) {
        hxTaring = false;
        Serial.println("TARE FAILED");
      }
      Serial.println("HX SATURATED");
      return;
    }
    if (hxTaring) {
      tareSum += reading;
      if (++tareCount >= HX_AVERAGE_SAMPLES) {
        balanza.set_offset(tareSum / HX_AVERAGE_SAMPLES);
        hxTaring = false;
        hxTared = true;
        resetHxAverage();
        Serial.println("TARE DONE");
      }
      return;
    }
    if (!hxTared) return;
    float masa = (reading - balanza.get_offset()) / factor;
    if (hxCount < HX_AVERAGE_SAMPLES)++hxCount;
    else hxSum -= hxSamples[hxIndex];
    hxSamples[hxIndex] = masa;
    hxSum += masa;
    hxIndex = (hxIndex + 1) % HX_AVERAGE_SAMPLES;
    // Esperar ventana completa tras cada tara/fallo.
    if (hxCount < HX_AVERAGE_SAMPLES) return;
    Serial.print("MASS ");
    Serial.print(now);
    Serial.print(' ');
    Serial.print(masa, 4);
    Serial.print(' ');
    Serial.print(hxSum / hxCount, 4);
    Serial.print(' ');
    Serial.print(dcOutput);
    Serial.print(' ');
    Serial.println(xBusy && !dosePriming ? 1 : 0);
  } else if (now - lastGood > 2000 && now - report > 2000) {
    report = now;
    resetHxAverage();
    Serial.println("HX TIMEOUT");
  }
#endif
}
void loop() {
  xRun();
  for (byte i = 0; i < 16 && Serial.available(); i++) {
    xRun();
    char c = Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      buffer[used] = '\0';
      if (overflow) Serial.println("ERR LINE_TOO_LONG");
      else command(buffer);
      used = 0;
      overflow = false;
    } else if (used < sizeof (buffer) - 1) buffer[used++] = c;
    else overflow = true;
  }
  unsigned long now = millis();
  if ((state != IDLE || xBusy) && (unsigned long)(now - heartbeat) > 3000UL) {
    if (pattern) patternEnd("P_TIMEOUT");
    else {
      halt("ERR TIMEOUT_STOPPED");
      xHalt("X_ERR TIMEOUT_STOPPED");
    }
    return;
  }
  if (!pattern && !doseActive) {
    if (state == WAIT_START && (unsigned long)(now - since) >= pauseMs) {
      drive(direction);
      state = FIRST;
      Serial.println("BUSY");
    }
    else if (state == FIRST && (unsigned long)(now - since) >= duration) {
      off();
      if (cycle) {
        state = WAIT_RETURN;
        since = now;
        Serial.println("PAUSE");
      }
      else halt("DONE");
    } else if (state == WAIT_RETURN && (unsigned long)(now - since) >= pauseMs) {
      drive(-direction);
      state = SECOND;
      Serial.println("RETURN");
    } else if (state == SECOND && (unsigned long)(now - since) >= duration) halt("DONE");
  }
  patternTick();
  doseAgTick();
  xRun();
  hxTick();
  static unsigned long lastCount = 0;
  if (xBusy && (unsigned long)(millis() - lastCount) >= 200) {
    lastCount = millis();
    reportXCount();
  }
}
