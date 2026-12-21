#pragma once
#include "Banco.h"
#include "Transporte.h"

enum Etapa : byte { IDLE, AGUA, MOV_POLVO, DOSIS, MOV_ENTREGA, RECOGER, RETORNO, MANUAL_CARRO, MANUAL_AGUA, MANUAL_DOSIS, FALLO };
class Maquina {
 public:
  Pesaje peso;
  Dosificacion dosis;
  Transporte carro;
  Sensores sensores;
  Banco banco;
  Etapa etapa=IDLE;
  bool armado=false, retAuto=false, leche=false, lecheHecha=false, puertaAbiertaEntrega=false;
  byte sabor=0,actual=0;
  uint32_t desde=0,ping=0,ultimaTelem=0;
  float umbralVaso=100.0f,umbralVacio=20.0f;
  const uint32_t DURACION_AGUA=6400;
  void begin(){
    salida(Pines::BOMBA,LOW);carro.begin();dosis.begin();sensores.begin();peso.begin();
    Serial.println(F("READY UKUMARI_MEGA_V1_GIW"));
    if(!Pines::VERIFICADO)Serial.println(F("INFO PINOUT_NO_VERIFICADO: solo diagnostico"));
  }
  bool ocupada()const{return (etapa!=IDLE&&etapa!=FALLO)||banco.ocupado();}
  bool enMovimiento()const{return etapa!=IDLE&&etapa!=RECOGER&&etapa!=FALLO;}
  bool autoActivo()const{return etapa==AGUA||etapa==MOV_POLVO||etapa==DOSIS||etapa==MOV_ENTREGA;}
  bool esperaOperador()const{return etapa==RECOGER;}
  bool libre()const{return etapa==IDLE&&!peso.tarando()&&!banco.ocupado()&&!dosis.ocupada();}
  bool listo()const{return armado&&libre()&&sensores.cerradas()&&sensores.cantidad()<=1&&(uint32_t)(millis()-ping)<=3000;}
  void heartbeat(){ping=millis();}
  void bombaOff(){digitalWrite(Pines::BOMBA,LOW);}
  void apagarTodo(){bombaOff();carro.stop();banco.stop(dosis);dosis.stop();}
  void stop(){apagarTodo();armado=false;etapa=IDLE;Serial.println(F("Sistema detenido manualmente (Motor y Bomba OFF)"));}
  void fallo(const __FlashStringHelper *razon){apagarTodo();armado=false;etapa=FALLO;Serial.print(F("ERROR: "));Serial.println(razon);}
  bool arm(){
    if(!Pines::VERIFICADO||ocupada()||peso.tarando()||!sensores.cerradas()||sensores.cantidad()>1)return false;
    apagarTodo();armado=true;etapa=IDLE;heartbeat();return true;
  }
  void cambiar(Etapa e){etapa=e;desde=millis();}
  bool presente()const{return peso.vaso(umbralVaso);}
  bool iniciarPedido(byte estacion,bool conLeche){
    if(!listo()||!sensores.en(5)||!peso.estable()||!presente()||(estacion!=4&&estacion!=3))return false;
    byte c=4-estacion;
    if(!dosis.calibrada(c)||(conLeche&&!dosis.calibrada(2)))return false;
    sabor=c;actual=c;leche=conLeche;lecheHecha=false;
    cambiar(AGUA);digitalWrite(Pines::BOMBA,HIGH);
    Serial.println(F("Iniciando en Estacion 5: Bomba de agua encendida (6.4s)..."));return true;
  }
  bool home(){
    if(!listo())return false;
    if(!carro.mover(5,1,sensores))return false;
    cambiar(MANUAL_CARRO);Serial.println(F("Buscando inicio en Estacion 5..."));return true;
  }
  bool manualCarro(byte destino,int dir){
    if(!listo()||!carro.mover(destino,dir,sensores))return false;
    cambiar(MANUAL_CARRO);return true;
  }
  bool manualAgua(){
    if(!listo()||!sensores.en(5)||!peso.estable()||!presente())return false;
    digitalWrite(Pines::BOMBA,HIGH);cambiar(MANUAL_AGUA);Serial.println(F("Prueba manual: Bomba encendida por 6.4s..."));return true;
  }
  bool manualDosis(byte c){
    if(!listo()||!sensores.en(4-c)||!peso.estable()||!presente()||!dosis.iniciar(c,peso))return false;
    cambiar(MANUAL_DOSIS);return true;
  }
  void iniciarViaje(byte est,Etapa e){
    if(!carro.mover(est,-1,sensores)){fallo(F("CARRO_NO_DISPONIBLE"));return;}
    cambiar(e);
  }
  void tick(){
    sensores.tick();peso.tick();
    // Entradas abiertas tienen prioridad sobre cualquier movimiento o dosificación.
    if((enMovimiento()||banco.ocupado())&&(!sensores.cerradas()||sensores.cantidad()>1)){
      fallo(F("PUERTA_ABIERTA_O_IR_CONFLICTO"));return;
    }
    if((enMovimiento()||banco.ocupado())&&(uint32_t)(millis()-ping)>3000){
      fallo(F("WATCHDOG_SERIAL"));return;
    }
    if((autoActivo()||etapa==MANUAL_AGUA||etapa==MANUAL_DOSIS)&&!presente()){
      fallo(F("VASO_AUSENTE_O_HX_SIN_LECTURA"));return;
    }
    carro.tick(sensores);
    if(carro.estado==C_ERROR){fallo(F("CARRO_TIEMPO_O_SENSOR"));return;}
    banco.tick(dosis);
    if(etapa==DOSIS||etapa==MANUAL_DOSIS){
      dosis.tick(peso);
      if(dosis.fase==D_FAIL){fallo(F("DOSIFICACION_ABORTADA"));return;}
    }
    uint32_t now=millis();
    switch(etapa){
      case AGUA:
        if(!sensores.en(5)){fallo(F("ESTACION_AGUA_PERDIDA"));break;}
        if((uint32_t)(now-desde)>=DURACION_AGUA){
          bombaOff();Serial.print(F("Bomba apagada. Avanzando de 5 -> Estacion "));Serial.println(4-actual);
          iniciarViaje(4-actual,MOV_POLVO);
        }break;
      case MOV_POLVO:
        if(carro.estado==C_LLEGADO){
          if(!sensores.en(4-actual)||!dosis.iniciar(actual,peso)){fallo(F("ESTACION_O_DOSIS_INVALIDA"));break;}
          Serial.print(F("LLEGADO A ESTACION "));Serial.print(4-actual);Serial.println(F(" (Dosificacion)..."));cambiar(DOSIS);
        }break;
      case DOSIS:
        if(!sensores.en(4-actual)){fallo(F("ESTACION_PERDIDA"));break;}
        if(dosis.fase==D_OK){
          dosis.stop();
          if(leche&&!lecheHecha){lecheHecha=true;actual=2;Serial.println(F("Continuando hacia Estacion 2 (Leche)..."));iniciarViaje(2,MOV_POLVO);}
          else{Serial.println(F("Continuando hacia Estacion 1 (Fin)..."));iniciarViaje(1,MOV_ENTREGA);}
        }break;
      case MOV_ENTREGA:
        if(carro.estado==C_LLEGADO){
          puertaAbiertaEntrega=false;cambiar(RECOGER);
          Serial.println(F("LLEGADO A ESTACION 1 (Fin)"));Serial.println(F("PROCESO FINALIZADO EN ESTACION 1"));
        }break;
      case RECOGER:
        if(!sensores.en(1)){fallo(F("ESTACION_ENTREGA_PERDIDA"));break;}
        // No retornar por tiempo: abrir puerta de entrega, retirar vaso y volver a cerrar.
        if(!sensores.entregaCerrada())puertaAbiertaEntrega=true;
        if(puertaAbiertaEntrega&&sensores.cerradas()&&peso.vacio(umbralVacio)){
          if(retAuto){
            if(!armado||(uint32_t)(now-ping)>3000||!carro.mover(5,1,sensores)){fallo(F("RETORNO_NO_AUTORIZADO"));break;}
            cambiar(RETORNO);Serial.println(F("Regresando a Estacion 5..."));
          }else{cambiar(IDLE);Serial.println(F("LISTO: Vaso retirado, retorno desactivado"));}
        }break;
      case RETORNO:
        if(!peso.fresh()||peso.instant>umbralVaso){fallo(F("RETORNO_CON_VASO_O_HX_FALLO"));break;}
        if(carro.estado==C_LLEGADO){cambiar(IDLE);Serial.println(F("CICLO COMPLETADO - DE REGRESO EN ESTACION 5"));}
        break;
      case MANUAL_CARRO:
        if(carro.estado==C_LLEGADO){cambiar(IDLE);Serial.print(F("LISTO: Objeto en Estacion "));for(byte i=1;i<=5;i++)if(sensores.en(i))Serial.println(i);}
        break;
      case MANUAL_AGUA:
        if(!sensores.en(5)){fallo(F("ESTACION_AGUA_PERDIDA"));break;}
        if((uint32_t)(now-desde)>=DURACION_AGUA){bombaOff();cambiar(IDLE);Serial.println(F("Bomba apagada (prueba manual finalizada)."));}
        break;
      case MANUAL_DOSIS:
        if(!sensores.en(4-dosis.canal)){fallo(F("ESTACION_PERDIDA"));break;}
        if(dosis.fase==D_OK){dosis.stop();cambiar(IDLE);}
        break;
      default:break;
    }
    if((uint32_t)(now-ultimaTelem)>=250){
      ultimaTelem=now;Serial.print(F("SENS:"));
      for(byte i=1;i<=5;i++){if(i>1)Serial.print(',');Serial.print(sensores.en(i)?1:0);}Serial.println();
      Serial.print(F("SAFE:"));Serial.print(sensores.cargaCerrada()?1:0);Serial.print(',');Serial.print(sensores.entregaCerrada()?1:0);Serial.print(',');Serial.print(presente()?1:0);Serial.print(',');Serial.println(peso.fresh()?1:0);
      if(peso.fresh()){
        Serial.print(F("DOSIF MASS "));Serial.print(now);Serial.print(' ');Serial.print(peso.instant,4);Serial.print(' ');Serial.print(peso.promedio,4);Serial.print(' ');Serial.print(dosis.agitadores[dosis.canal].pwmActual);Serial.print(' ');Serial.println(dosis.eje.activo?1:0);
      }
    }
  }
};
