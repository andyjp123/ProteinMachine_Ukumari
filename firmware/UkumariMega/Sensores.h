#pragma once
#include "Pines.h"

class Sensores {
  bool muestra[5]={}, estable[5]={};
  uint32_t cambia[5]={};
 public:
  void begin(){
    for(byte i=0;i<5;i++){pinMode(Pines::IR[i],INPUT_PULLUP);muestra[i]=estable[i]=digitalRead(Pines::IR[i])==Pines::ACTIVE_IR;cambia[i]=millis();}
    pinMode(Pines::PUERTA_CARGA,INPUT_PULLUP);pinMode(Pines::PUERTA_ENTREGA,INPUT_PULLUP);
  }
  void tick(){
    uint32_t now=millis();
    for(byte i=0;i<5;i++){
      bool val=digitalRead(Pines::IR[i])==Pines::ACTIVE_IR;
      if(val!=muestra[i]){muestra[i]=val;cambia[i]=now;}
      if((uint32_t)(now-cambia[i])>=15)estable[i]=val;
    }
  }
  bool cargaCerrada()const{return digitalRead(Pines::PUERTA_CARGA)==Pines::CLOSED_DOOR;}
  bool entregaCerrada()const{return digitalRead(Pines::PUERTA_ENTREGA)==Pines::CLOSED_DOOR;}
  bool cerradas()const{return cargaCerrada()&&entregaCerrada();}
  bool en(byte est)const{return est>=1&&est<=5&&estable[est-1];}
  byte cantidad()const{byte n=0;for(byte i=0;i<5;i++)n+=estable[i];return n;}
};
