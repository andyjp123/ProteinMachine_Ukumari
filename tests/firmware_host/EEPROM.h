#pragma once
#include <stdint.h>
#include <string.h>

// Emula la EEPROM no volátil (permanece después de reinstanciar Maquina).
class EEPROMMock {
  public:
  uint8_t datos[4096];
  int escrituras = 0;
  int limite = -1;
  EEPROMMock() { memset(datos, 0xFF, sizeof datos); }
  int length() const { return sizeof datos; }
  uint8_t read(int addr) const { return datos[addr]; }
  template <class T> void get(int addr, T & val) {
    memcpy(&val, datos + addr, sizeof val);
  }
  template <class T> void put(int addr, const T & val) {
    const uint8_t * p = reinterpret_cast<const uint8_t *>(&val);
    for (unsigned i = 0; i < sizeof val; ++i) {
      if (datos[addr + i] == p[i]) continue;
      if (limite == 0) return;
      if (limite > 0) --limite;
      datos[addr + i] = p[i];
      ++escrituras;
    }
  }
};
static EEPROMMock EEPROM;
