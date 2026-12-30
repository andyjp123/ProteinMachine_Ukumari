# UKUMARI Mega 2560 — firmware unificado (GIW)
 
## Estado de esta versión

Primer firmware conjunto para tres tornillos (X/Y/Z) y tres agitadores, carro,
bomba, cinco sensores IR y **un solo HX711 en el carro**. La revisión UKUMARI_MEGA_V2_AGUA no usa sensores de puerta. Se han previsto guardas mecánicas fijas que impidan acceder a mecanismos móviles incluso desde la carga y la entrega. Su comprobación física sigue pendiente. Es un
firmware de puesta en marcha, no una versión validada para dispensar a clientes.
Los sketches `arduino_control` y `BancoPruebas` anteriores se conservan
intactos. Las interfaces Tkinter y web continúan funcionando con sus modos
anteriores; la web cliente sigue virtual y el administrador web del Mega real permite diagnóstico y calibración sin energizar. Por defecto no se habilitan pruebas físicas mientras falte validar pinout, guardas fijas y paro físico independiente. No mezclar comandos de los sketches anteriores sin adaptar
el controlador.

## Pines

| Elemento | STEP / PWM / DT | DIR / IN1 / SCK | ENABLE / IN2 |
|---|---:|---:|---:|
| Tornillo chocolate X (est. 4) | D2 | D5 | D8 |
| Tornillo vainilla Y (est. 3) | D3 | D6 | D8 |
| Tornillo fresa Z (est. 2) | D4 | D7 | D8 |
| Agitador chocolate | D44 común | D49 | D47 |
| Agitador vainilla | D44 común | D43 | D41 |
| Agitador fresa | D44 común | D39 | D37 |
| Motor carro | D45 | D53 | D51 |
| HX711 del carro | D38 | D40 | — |

| Elemento | Pin | Lógica |
|---|---|---|
| Relé bomba agua | D33 | HIGH = encendido |
| IR estación 1 | D23 | LOW = detectado |
| IR estación 2 | D25 | LOW = detectado |
| IR estación 3 | D27 | LOW = detectado |
| IR estación 4 | D29 | LOW = detectado |
| IR estación 5 | D31 | LOW = detectado |

Pinout del shield personalizado comunicado el 22/12/2026. DC 2 = chocolate,
DC 3 = vainilla, DC 4 = fresa (nuevo sabor en estación 2). El HX711 mide la plataforma con el
vaso, no la tolva; no hay sensor digital independiente de vaso. Se conserva la
polaridad activa HIGH del relé indicada para el montaje anterior, ahora en D33.
ENABLE D8 activo LOW es compartido por los tres drivers del CNC Shield; solo un
eje recibe pulsos a la vez, aunque el ENABLE pueda energizar los otros drivers.

El PWM D44 se comparte entre los tres EN de los agitadores. Un controlador
único selecciona el par IN del agitador activo y mantiene los otros pares
LOW/LOW; siempre apaga D44 y neutraliza las direcciones antes de cambiar de
canal o sentido, con pausa mínima de 200 ms. No se permite girar varios
agitadores simultáneamente ni definir PWM distintos al mismo tiempo. La
combinación LOW/LOW suele indicar frenado en el XY-160D; comprobar en el
modelo real que no produce movimiento no deseado. Medir la corriente
combinada de las tres entradas EN (no la corriente de motores): el pinout
oficial del Mega indica 20 mA máximos por E/S, y además existen límites de
corriente conjunta del microcontrolador. Si se requiere, usar un buffer
lógico compatible; no asumir que las tres entradas pueden conectarse
directamente sin medir. D45 es el PWM independiente del transporte.
No conectar cargas de potencia a los pines del Mega: son señales de control.

D42 y D48 quedan libres, sin configurar ni leer. El software no simula
señales de seguridad inexistentes. El conjunto de indicadores de configuración
`UKUMARI_PINOUT_VERIFICADO` y `UKUMARI_PROTECCION_FIJA_VERIFICADA`
están configurados en 1 en la revisión actual de Pines.h. Estos valores no
demuestran una validación física. Se requiere que ambos estén realmente comprobados antes de ARM.
No se deben marcar como verificados hasta que el responsable haya inspeccionado
la instalación real, confirmado que las guardas impiden acceder a zonas móviles
en toda la trayectoria y comprobado un paro físico independiente.
Los indicadores son declaraciones de puesta en marcha, no entradas de seguridad.

Verificar pinout del shield concreto, polaridad de motor, microstepping, sentido,
tensión de señales, referencias de masa y drivers con el equipo desenergizado.
La inicialización mantiene los actuadores apagados, pero no garantiza el estado
eléctrico de los pines durante el reinicio; se requieren medidas físicas para
mantener relés y drivers desactivados y un paro de emergencia independiente. Los
interbloqueos implementados aquí son lógica de software de prototipo, no
funciones certificadas de seguridad.

## Carga y primeras comprobaciones

1. Arduino IDE: seleccionar **Arduino Mega or Mega 2560**, procesador ATmega2560
   y el puerto correspondiente. Instalar la librería **HX711 de Bogde**.
2. Abrir `UkumariMega.ino` y verificar/compilar. En esta entrega no se pudo
   ejecutar el compilador AVR; sí se compiló el código C++ con un entorno de
   Arduino/HX711 de pruebas y se ejecutaron los casos descritos abajo.
3. Cargar **sin potencia en actuadores**. Para diagnóstico con actuadores desenergizados, compilar con los dos valores de verificación en 0; bloquean ARM y comandos que energizan salidas. Inspeccionar señales, IR y HX711
   por serie. Confirmar D33 apagado LOW, D8 deshabilitado HIGH, PWM apagado y
   polaridad de todas las entradas.
4. Una vez comprobados el pinout, guardas instaladas y paro independiente, el responsable de puesta en marcha puede registrar sus dos verificaciones. Hasta entonces mantener diagnóstico. La protección por ARM y watchdog permanece activa; la prueba de software no sustituye la inspección física.
5. Ejecutar la terminal de banco desde el repositorio:

   ```cmd
   python -m pip install -r requirements.txt
   python -m dosificadora.mega_terminal COM5 --telemetria
   ```

   Sustituir COM5 por el puerto del Mega; en Linux puede ser /dev/ttyACM0.
   La terminal identifica la versión antes de enviar comandos y mantiene
   `PING` cada 0,5 s. No arma automáticamente. Al salir intenta `STOP`.
   No abrir al mismo tiempo el monitor serie, Tkinter ni otro puerto.

## Protocolo (115200, línea ASCII LF)

### Diagnóstico / configuración

| Comando | Acción |
|---|---|
| `HELLO`, `STATUS` | Identificar versión y conocer estado, perfiles y tara. |
| `PING` | Mantener heartbeat; al superar 3 s sin comunicación en movimiento, se apagan actuadores y se exige rearme. |
| `ARM` | Habilitar después de comprobar el pinout, guardas fijas y estado. No inicia un movimiento. |
| `STOP` | Paro global de todos los motores, relé y operaciones; desarma. |
| `DOSIF RAW` | Última lectura sin calibrar de HX711 si está disponible. |
| `DOSIF CAL <factor>` | Factor real medido en cuentas/g, admite signo según montaje. Guarda en EEPROM estando desarmado e invalida la tara. |
| `DOSIF TARE EMPTY` | Confirmación explícita de plataforma vacía; no colocar vaso durante tara. |
| `CUP <umbral_g> <vacio_g>` | Presencia y retorno. Por defecto >100 g para presencia y menos de 20 g (valor absoluto, estable) para plataforma vacía. Verificar con el vaso real. |
| `SPEED <1..255>` | PWM máximo de banda (135 inicial), solo libre; guarda en EEPROM. |
| `INVERT` | Cambiar sentido de banda en reposo; guarda en EEPROM. Verificar físicamente. |
| `RETURN_ON` / `RETURN_OFF` | Habilitar o deshabilitar retorno tras recolección; deshabilitado por defecto. |

Calibrar con plataforma vacía y masa conocida y estable: tomar RAW en vacío y
RAW con masa conocida; factor = (RAW con masa − RAW vacío) / masa_g.
Introducir factor medido y realizar `TARE EMPTY` tras quitar la masa.
El factor 224 del banco anterior no se aplica automáticamente. La masa instantánea
sirve para presencia/fallo; una ventana de diez muestras ~1 s determina estabilidad
y la referencia de cada ingrediente.

### Configuración persistente y pruebas de patrones

Estas órdenes adicionales no cambian el identificador del protocolo V2. La
web comprueba la telemetría `CONFIG`/`MOTORCFG` para detectar el soporte actualizado.

```text
CFG CAR <pwm> <invertir>
CFG TRAVEL <segundos>
CFG MOTOR <estacion> <dir_tornillo> <dir_agitador> <pwm> <modo> <on_ms> <intervalo_ms> <pausa_ms> <ciclos> <retardo_ms> <pasos> <spr> <pps>
CFG APPLY <estacion>
CFG DOSE <estacion> <modo> <objetivo_g> <corte_g> <tolerancia_g> <limite_pasos> <cola_pasos> <pps> <ciclos_previos>
DOSIF TESTPAT <estacion> <dir_tornillo> <dir_agitador> <pwm> <modo> <on_ms> <intervalo_ms> <pausa_ms> <ciclos> <retardo_ms> <pasos> <spr> <pps>
DOSIF TESTPAIR <estacion> <dir_tornillo> <dir_agitador> <pwm> <modo> <on_ms> <intervalo_ms> <pausa_ms> <ciclos> <retardo_ms> <pasos> <spr> <pps>
```

- `CFG CAR`, `CFG TRAVEL`, `CFG MOTOR`, `CFG APPLY`, `CFG DOSE`: exclusivamente en reposo desarmado.
  `invertir=1` usa IN2 HIGH hacia estación 1; `invertir=0`, IN1 HIGH.
  El destino lógico y su IR no cambian. Verificar la correspondencia física
  antes de autorizar movimiento.
- `CFG TRAVEL` guarda 1–60 segundos enteros por tramo (15 por defecto).
  Se renueva al detectar una estación distinta, en el sentido del movimiento
  y antes del destino. El IR de partida, los repetidos, los que quedan detrás
  y los conflictos no prolongan el plazo. El destino detiene el motor.
  Si vence el plazo, `ERROR: CARRO_TIEMPO_TRAMO` desarma y apaga salidas.
  Se guarda en un grupo EEPROM nuevo sin alterar registros anteriores.
  STATUS reporta `TRAVELCFG:segundos,valido`, incluso en movimiento;
  `CFG TRAVEL OK` confirma el guardado.
- Los signos +1/-1 de tornillo y agitador son independientes y representan
  polaridad lógica (no un sentido horario observado).
- Modo 0: sentido fijo (activo durante on_ms; inactivo el resto del intervalo).
  Modo 1: alternar el sentido en cada activación; intervalo >= on_ms + pausa_ms.
  Modo 2: ambos sentidos por ciclo con pausas; intervalo >= 2*(on_ms+pausa_ms).
  Pausa mínima 200 ms, patrón aislado máximo 60 s.
- TESTPAT inicia únicamente el agitador seleccionado. TESTPAIR inicia tornillo
  y permite retardo de agitación; se detiene cuando termina el tornillo, máximo
  30 s nominales. Ambos requieren ARM, watchdog y exclusividad. No guardan ajustes.
- CFG APPLY exige un perfil existente y revalida los límites del ciclo. No
  habilita un perfil sin calibrar; nunca inicia una receta.
- CFG DOSE guarda únicamente el perfil seleccionado (modo 1 GIW o 2 TURNS),
  revalidando límites; para TURNS corte=objetivo y cola=0. Los ajustes de
  giro y patrón del perfil previo se conservan; uno sin calibrar hereda
  los ajustes manuales guardados del canal. Confirma `CFG DOSE OK <estacion>`
  tras verificar persistencia. No cambia el formato EEPROM de los perfiles.
- STATUS en reposo reporta tres líneas
  `DOSECFG:canal,modo,objetivo,corte,tolerancia,limite,cola,pps,previos,dir_tornillo,pwm,modoAg,dirAg,on,pausa,intervalo`.
  Modo 0 representa SIN_CALIBRAR; unidades de masa en gramos, pasos en pulsos
  y tiempos del agitador en milisegundos. La web necesita esta telemetría
  para habilitar el editor de perfiles; PROFILE conserva su sintaxis histórica.
- El registro EEPROM utiliza dos copias con secuencia y CRC; se valida la
  escritura antes de responder OK. Si ambas copias de transporte están dañadas,
  se bloquea ARM hasta que el operador guarde una configuración revisada.
- En reposo STATUS informa `CONFIG:factor,pwm,invertir` y tres líneas
  `MOTORCFG:canal,dir_tornillo,dir_agitador,pwm,modo,on_ms,intervalo_ms,pausa_ms,ciclos,retardo_ms,pasos,spr,pps`.
  Las líneas CFG CAR OK, CFG MOTOR OK <estacion>, CFG APPLY OK <estacion> y
  DOSIF CAL <factor> confirman el guardado. Los ensayos no escriben EEPROM.

### Perfiles por dosificador

Los tres perfiles tienen objetivo nominal de **25 g**; están inicialmente
**SIN_CALIBRAR**. Mantener separados los datos de los tres ingredientes.
Los perfiles configurados se guardan en EEPROM y se restauran al iniciar.
El factor de pesaje, el PWM/polaridad del carro y los ajustes manuales por sabor
también se conservan. La tara, ARM, el pedido, los contadores y las operaciones
en curso no se restauran. Después de actualizar por primera vez será necesario
volver a introducir los factores y perfiles que solo estaban en RAM.

```text
DOSIF CONF <estacion> GIW <objetivo_g> <corte_g> <max_alimentacion_pasos> <cola_pasos> <pasos_s> <dir> <pwm_agitador> <ciclos_previos> <ms_por_sentido> <ms_pausa> <tolerancia_g>
DOSIF CONF <estacion> TURNS <objetivo_g> <pasos_calibrados> <pasos_s> <dir> <pwm_agitador> <ciclos_previos> <ms_por_sentido> <ms_pausa> <tolerancia_g>
```

Estación 4 chocolate, 3 vainilla, 2 fresa. Los pulsos del tornillo se configuran
según pasos/vuelta y microstepping comprobados. Los números experimentales
del módulo anterior no se copian automáticamente: se requiere calibrar cada
tornillo, residual, sentido, PWM, velocidad y tolerancia. GIW toma referencia
estable del vaso y contenido **después del transporte y antes de la agitación**.
El perfil histórico alterna ambos sentidos con pausa; tornillo mantiene un sentido.
`CFG APPLY` permite copiar expresamente el sentido y patrón de agitación desde
los ajustes guardados de ensayo sin cambiar la masa objetivo, los límites de
pulsos o los ciclos previos. Se requiere verificar la dosificación resultante.
Al alcanzar corte (ganancia reciente de tres muestras) apaga agitador y permite
cola limitada; al objetivo detiene tornillo. Si falla en alcanzar corte dentro
del límite de pulsos, si hay exceso, pérdida de HX711 o tiempo agotado, no
entrega el pedido. La masa final se verifica estable después del asentamiento.

TURNS sigue un número de pulsos previamente calibrado y mantiene la comprobación
de masa final. **No autoriza operar sin HX711:** la celda común también detecta
el vaso. Se rechaza el perfil si supera los límites temporales y de pulsos.
No se puede asumir que los 25 g de proteína en polvo corresponden a 25 g de
proteína nutricional. La masa objetivo se refiere al polvo suministrado.

### Banco manual

| Comando | Función |
|---|---|
| `DOSIF SELECT 4/3/2` | Seleccionar canal para pruebas y contador. |
| `DOSIF RUN <pwm> <dir> <ms> <pausa_ms>` | Agitador por tiempo. |
| `DOSIF CYCLE <pwm> <dir> <ms> <pausa_ms>` | Agitador en ambos sentidos. |
| `DOSIF XRUN <modo> <dir> <pulsos> <pasos_s> <pasos_vuelta>` | Tornillo; modo 0 finito, modo 1 limitado a 120 s. No giro indefinido. |
| `DOSIF PAT <pulsos> <pasos_s> <dir_x> <pwm> <dir_ag> <on_ms> <intervalo_ms> <retardo_ms> <habilitado> <modo_ag> <pausa_ms> <pasos_vuelta>` | Patrón de ensayo con agitador fijo, alternado o ambos sentidos (0/1/2). |
| `DOSIF DOSE <estacion>` | Una dosis calibrada con vaso presente y carro en estación indicada. |
| `DOSIF XZERO` | Poner contador de pulsos a cero en reposo. |
| `DOSIF STOP`, `DOSIF DCSTOP`, `DOSIF XSTOP` | Paro global y desarme en firmware conjunto. |

Los comandos de banco solo se aceptan con ambas verificaciones realizadas, sistema armado,
libre y con heartbeat. Los actuadores de transporte y banco se excluyen
mutuamente. El contador representa pulsos STEP, no medición de posición
por encoder. Se conserva la sintaxis básica de mantenimiento, no se simula
una firma de firmware anterior: `GDOSE` y `FEEDOFF` del banco GIW antiguo
se sustituyen aquí por perfil y corte local autónomo.

### Ensayo experimental temporal

El firmware anuncia `EXP CAP 1` durante STATUS. Solo las versiones con
esta capacidad aceptan una prueba de perfil no guardado:

```text
DOSIF EXP <id> <estacion> <modo> <objetivo_g> <corte_g> <tolerancia_g> <limite_pasos> <cola_pasos> <pps> <previos> <dir_tornillo> <pwm> <modo_ag> <dir_ag> <on_ms> <pausa_ms> <intervalo_ms> <spr>
```

ID positivo (hasta 2147483647), estaciones 4/3/2, modo 1 GIW o 2 TURNS
(cola=0). La línea se valida completa, incluyendo perfil, límites físicos,
patrón, ARM, reposo, heartbeat, IR de la estación, tara y vaso.
Se ejecuta con una copia temporal de Perfil; no escribe memoria ni inicia
pedido, transporte o bomba. La dosificación automática también trabaja con
una copia del perfil reservado. SPR solo convierte pulsos a vueltas en
la telemetría y no reconfigura el microstepping físico.

```text
EXP START <id>
EXP DATA <id> <ms> <fase> <referencia_valida> <ganancia_instantanea_g> <ganancia_filtrada_g> <pulsos> <pwm_ag> <sentido_ag> <eje_activo>
EXP CUT <id> <ganancia_g> <pulsos> <ms>
EXP END <id> <resultado> <estable> <ganancia_g> <pulsos> <ms>
```

DATA se reporta aproximadamente cada 250 ms; fases 1–5: referencia, previa,
alimentación, cola, asentamiento. Si referencia_valida=0, las ganancias
no representan una medición válida. CUT registra el instante en que se
detiene la alimentación activa por masa (GIW). END: 1 dentro de tolerancia,
2 masa final estable fuera de tolerancia, 3 fallo, 4 cancelación.
Solo los resultados 1/2 tienen estable=1 y masa final utilizable. El host no
debe inferir una masa final a partir de una muestra parcial. Cualquier pérdida
de estación o seguridad corta las salidas y termina el ensayo.

### Recorrido automático

**Nota:** recorrido probado con Arduino simulado. El modo físico queda en diagnóstico de inicio hasta verificar el pinout y las guardas fijas con paro independiente.

| Comando | Flujo |
|---|---|
| `RUN 4` | Est. 5 agua → 4 chocolate → 1 entrega. |
| `RUN 3` | 5 agua → 3 vainilla → 1 entrega. |
| `RUN 2` | 5 agua → 2 fresa → 1 entrega. |
| `HOME`, `REVERSE`, `FORWARD` | Movimiento manual a 5/5/1 si sistema libre. |
| `PUMP` | Agua 6,4 s; requiere estación 5, verificaciones realizadas, vaso estable y ARM. |

RUN requiere estación 5, HX711 calibrado/tarado, vaso estable, ambas verificaciones realizadas
y perfil calibrado del sabor elegido. No se aceptan modificadores de ingredientes ni combinaciones: RUN 2, RUN 3 y RUN 4 son pedidos independientes con agua. Agua sigue temporizada a 6,4 s; no se presume que entregue una masa exacta. Cada dosificación toma como referencia la masa estable tras el agua.

En estación 1 no se retorna por simple tiempo: se requiere retirada del vaso
confirmada por masa baja estable. Si RETURN_ON, retorna con heartbeat vigente y
sistema armado; por defecto permanece en estación 1 listo para HOME. Si HX711
pierde señal, se interrumpe el pedido. Las guardas fijas deben separar al usuario
de los mecanismos durante todo el movimiento, incluido el retorno. Se conservan
el filtro IR de 15 ms, exclusión de sensores contradictorios, plazo configurable
entre sensores (15 s iniciales), watchdog y STOP global.

Telemetría: `SENS:1,0,0,0,0` (ejemplo posición), `SAFE:vaso,hx`
(1 = vaso presente o HX con lectura válida), `DOSIF MASS ms instant promedio pwm x_activo`
y `DOSIF XCOUNT`.
El administrador web utiliza además, cada 250 ms:

- `ACT:verificado,bomba,carro_pwm,carro_dir,ag_canal,ag_pwm,ag_dir,eje_canal,eje_activo,eje_dir,pasos,objetivo,spr,pps`. verificado=1 únicamente si ambas validaciones están registradas; canal -1: ninguno; 0=X, 1=Y, 2=Z. Sentido lógico -1/0/+1; el eje conserva su último DIR cuando se detiene. El contador corresponde al último eje utilizado. Las señales son comandadas y los pasos son pulsos emitidos, no feedback de encoder o caudal. `spr` corresponde al valor declarado para el microstepping y `pps` es la frecuencia configurada.
- `WEIGHT:raw_valido,raw,calibrado,tarando`. RAW es el ADC sin convertir; usar únicamente si raw_valido=1. SAFE HX indica masa fresca después de calibración y tara, no disponibilidad del ADC bruto.
- Pruebas atómicas del banco: `DOSIF TESTDC estacion pwm dir dur_ms pausa_ms` (100–10000 ms) y `DOSIF TESTSTEP estacion dir pasos pps spr` (hasta 30 s nominales, 1–1000 pps y máx. 100000 pulsos). Estaciones 4=X, 3=Y, 2=Z. Requieren ARM, libre y protecciones activas; no cambian la selección global DOSIF SELECT.

El firmware emite mensajes de etapa de banda y de dosis
`D_START`, `D_SCREW_START`, `D_FEED_OFF`, `D_DONE` y `ERROR:`.

## Validación

En Linux con g++:

```sh
bash tests/firmware_host/run_tests.sh
```

Compila el sketch en C++11 con Arduino, HX711 y EEPROM simulados (sin energizar hardware).
Prueba asignación del shield, selección exclusiva de los tres agitadores por D44,
pausa de conmutación, bloqueo de ARM si falta cualquiera de las dos verificaciones (cuatro combinaciones de prueba), pedidos independientes de chocolate, vainilla y fresa,
referencias independientes, recolección/retorno, conflicto IR, watchdog, STOP,
exclusividad del banco, retirada del vaso, desconexión de HX711, falta de flujo,
perfil inválido, masa insuficiente, timeout del carro, inversión, persistencia EEPROM, escritura interrumpida y patrones de agitación. Falta compilar con
Arduino AVR real, probar continuidad, electrónica y calibrar mecánica/polvos.
