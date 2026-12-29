#pragma once
#include <EEPROM.h>
#include <stddef.h>
#include <stdint.h>

// Dos ranuras por registro: el marcador se escribe al final. Si se interrumpe
// la escritura, se conserva la última copia válida. Solo se escribe por orden
// explícita de configuración, nunca en loop() ni durante una prueba.
namespace Memoria {
  constexpr int TAM = 128;
  constexpr uint16_t FIRMA = 0x554B;  // versión del formato EEPROM
  enum Grupo : byte { FACTOR, CARRO, MOTOR_X, MOTOR_Y, MOTOR_Z, PERFIL_X, PERFIL_Y, PERFIL_Z, TRAMO }; // nuevo registro, sin mover los anteriores

  template <typename T> struct Registro {
    uint16_t firma;
    uint32_t secuencia;
    T valor;
    uint32_t crc;
  };

  inline uint32_t agregar(uint32_t crc, const void * datos, size_t n) {
    const uint8_t * p = static_cast<const uint8_t *>(datos);
    while (n--) {
      crc ^= *p++;
      for (byte b = 0; b < 8; ++b)
        crc = (crc >> 1) ^ (0xEDB88320UL & (0UL - (crc & 1)));
    }
    return crc;
  }

  template <typename T> uint32_t checksum(const Registro<T> & r) {
    return ~agregar(agregar(0xFFFFFFFFUL, &r.secuencia, sizeof r.secuencia),
                    &r.valor, sizeof r.valor);
  }

  inline int direccion(byte grupo, byte ranura) {
    return (grupo * 2 + ranura) * TAM;
  }

  inline bool tieneDatos(byte grupo) {
    for (byte slot = 0; slot < 2; ++slot) {
      const int addr = direccion(grupo, slot);
      if (addr + TAM > EEPROM.length()) return true;
      for (int i = 0; i < TAM; ++i)
        if (EEPROM.read(addr + i) != 0xFF) return true;
    }
    return false;
  }

  template <typename T> bool leer(byte grupo, byte ranura, Registro<T> & r) {
    static_assert(sizeof(Registro<T>) <= TAM, "Registro EEPROM demasiado grande");
    const int addr = direccion(grupo, ranura);
    if (addr + TAM > EEPROM.length()) return false;
    EEPROM.get(addr, r);
    return r.firma == FIRMA && r.crc == checksum(r);
  }

  template <typename T> int ultima(byte grupo, Registro<T> & r) {
    Registro<T> a{}, b{};
    const bool va = leer(grupo, 0, a), vb = leer(grupo, 1, b);
    if (!va && !vb) return -1;
    if (vb && (!va || int32_t(b.secuencia - a.secuencia) > 0)) {
      r = b;
      return 1;
    }
    r = a;
    return 0;
  }

  template <typename T> bool cargar(byte grupo, T & valor) {
    Registro<T> r{};
    if (ultima(grupo, r) < 0) return false;
    valor = r.valor;
    return true;
  }

  template <typename T> bool guardar(byte grupo, const T & valor) {
    Registro<T> anterior{}, r{};
    const int slot = ultima(grupo, anterior);
    const byte nuevo = slot == 0 ? 1 : 0;
    const int addr = direccion(grupo, nuevo);
    if (addr + TAM > EEPROM.length()) return false;
    r.firma = 0;
    r.secuencia = slot < 0 ? 1 : anterior.secuencia + 1;
    r.valor = valor;
    r.crc = checksum(r);
    // Invalidar la ranura antes de cambiar su contenido.
    EEPROM.put(addr, r.firma);
    EEPROM.put(addr, r);
    EEPROM.put(addr, FIRMA);
    Registro<T> comprobacion{};
    return leer(grupo, nuevo, comprobacion) &&
      comprobacion.secuencia == r.secuencia;
  }
}
