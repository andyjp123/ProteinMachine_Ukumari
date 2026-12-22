#pragma once
#include "Actuadores.h"
#include "Sensores.h"

enum EstadoCarro : byte { C_IDLE,C_MOVIENDO,C_LLEGADO,C_ERROR };
class Transporte {
  MotorDC motor{Pines::CARRO_PWM,Pines::CARRO_IN1,Pines::CARRO_IN2};
  uint32_t inicio=0,ultimaRampa=0;
  byte destino=0;
  int dir=0;
 public:
  EstadoCarro estado=C_IDLE;
  bool invertir=true; // mismo valor inicial del firmware anterior, verificar físicamente
  int pwmObjetivo=135,pwmActual=0;
  int pwmSalida() const {return motor.pwmActual;}
  int sentidoSalida() const {return motor.sentido;}
  void begin(){motor.begin();}
  bool mover(byte d,int direccion, const Sensores &s){
    if(estado==C_MOVIENDO||d<1||d>5||(direccion!=1&&direccion!=-1)||!Pines::VERIFICADO||s.cantidad()>1)return false;
    destino=d;dir=direccion;inicio=ultimaRampa=millis();pwmActual=0;motor.stop();
    if(s.en(d)){estado=C_LLEGADO;return true;}
    estado=C_MOVIENDO;return true;
  }
  void stop(){motor.stop();pwmActual=0;estado=C_IDLE;}
  void error(){stop();estado=C_ERROR;}
  void tick(const Sensores &s){
    if(estado!=C_MOVIENDO)return;
    uint32_t now=millis();
    if(!Pines::VERIFICADO||s.cantidad()>1||(uint32_t)(now-inicio)>=15000UL){error();return;}
    if(s.en(destino)){stop();estado=C_LLEGADO;return;}
    // No seguir contra un extremo si se alcanzó un extremo diferente al esperado.
    if((dir<0&&s.en(1))||(dir>0&&s.en(5))){error();return;}
    if((uint32_t)(now-ultimaRampa)>=12){
      ultimaRampa=now;if(pwmActual<pwmObjetivo)pwmActual++;else if(pwmActual>pwmObjetivo)pwmActual--;
      // El firmware anterior usaba IN1 HIGH para avance antes de invertir.
      int salidaDir=(dir<0?1:-1)*(invertir?-1:1);
      motor.set(salidaDir,pwmActual);
    }
  }
};
