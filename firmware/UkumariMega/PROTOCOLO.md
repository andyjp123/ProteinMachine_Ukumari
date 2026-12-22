# UKUMARI Mega 2560 — firmware unificado (GIW)
 
## Estado de esta versión

Primer firmware conjunto para tres tornillos (X/Y/Z) y tres agitadores, carro,
bomba, cinco sensores IR, dos puertas y **un solo HX711 en el carro**. Es un
firmware de puesta en marcha, no una versión validada para dispensar a clientes.
Los sketches `arduino_control` y `BancoPruebas` anteriores se conservan
intactos. Las interfaces Tkinter y web continúan funcionando con sus modos
anteriores; **todavía no controlan este firmware nuevo**. Usar la terminal de
banco incluida. No mezclar comandos de los sketches anteriores sin adaptar
el controlador.

## Pines

| Elemento | STEP / PWM / DT | DIR / IN1 / SCK | ENABLE / IN2 |
|---|---:|---:|---:|
| Tornillo chocolate X (est. 4) | D2 | D5 | D8 |
| Tornillo vainilla Y (est. 3) | D3 | D6 | D8 |
| Tornillo leche Z (est. 2) | D4 | D7 | D8 |
| Agitador chocolate | D44 común | D49 | D47 |
| Agitador vainilla | D44 común | D43 | D41 |
| Agitador leche | D44 común | D39 | D37 |
| Motor carro | D45 | D53 | D51 |
| HX711 del carro | D36 | D38 | — |

| Elemento | Pin | Lógica |
|---|---|---|
| Relé bomba agua | D33 | HIGH = encendido |
| IR estación 1 | D23 | LOW = detectado |
| IR estación 2 | D25 | LOW = detectado |
| IR estación 3 | D27 | LOW = detectado |
| IR estación 4 | D29 | LOW = detectado |
| IR estación 5 | D31 | LOW = detectado |
| Puerta carga | D42 | LOW = cerrada |
| Puerta recolección | D48 | LOW = cerrada |

Pinout del shield personalizado comunicado el 22/12/2026. DC 2 = chocolate,
DC 3 = vainilla, DC 4 = leche (confirmado). El HX711 mide la plataforma con el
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

D42 y D48 quedan **previstos, todavía no cableados**. Se conserva su
interbloqueo activo y las entradas INPUT_PULLUP interpretan una puerta
desconectada como abierta (HIGH); el firmware rechaza ARM hasta que ambas se
encuentren cerradas (LOW). No puentear los sensores para realizar pedidos.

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
3. Cargar **sin potencia en actuadores**. El valor
   `UKUMARI_PINOUT_VERIFICADO 0` en `Pines.h` bloquea `ARM` y todos los
   comandos que energizan salidas. Inspeccionar señales, IR, puertas y HX711
   por serie. Confirmar D33 apagado LOW, D8 deshabilitado HIGH, PWM apagado y
   polaridad de todas las entradas.
4. Después de verificar el montaje, y solo para puesta en marcha supervisada,
   modificar el valor a 1 y volver a compilar/cargar. No iniciar un pedido aún;
   comprobar cada eje y actuador individualmente en condiciones controladas.
   La protección por `ARM` y watchdog permanece activa.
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
| `ARM` | Habilitar después de comprobar el pinout, puertas y estado. No inicia un movimiento. |
| `STOP` | Paro global de todos los motores, relé y operaciones; desarma. |
| `DOSIF RAW` | Última lectura sin calibrar de HX711 si está disponible. |
| `DOSIF CAL <factor>` | Factor real medido en cuentas/g, admite signo según montaje. Invalida la tara. |
| `DOSIF TARE EMPTY` | Confirmación explícita de plataforma vacía; no colocar vaso durante tara. |
| `CUP <umbral_g> <vacio_g>` | Presencia y retorno. Por defecto >100 g para presencia y menos de 20 g (valor absoluto, estable) para plataforma vacía. Verificar con el vaso real. |
| `SPEED <1..255>` | PWM máximo de banda (135 inicial), solo libre. |
| `INVERT` | Cambiar sentido de banda en reposo; verificar físicamente. |
| `RETURN_ON` / `RETURN_OFF` | Habilitar o deshabilitar retorno tras recolección; deshabilitado por defecto. |

Calibrar con plataforma vacía y masa conocida y estable: tomar RAW en vacío y
RAW con masa conocida; factor = (RAW con masa − RAW vacío) / masa_g.
Introducir factor medido y realizar `TARE EMPTY` tras quitar la masa.
El factor 224 del banco anterior no se aplica automáticamente. La masa instantánea
sirve para presencia/fallo; una ventana de diez muestras ~1 s determina estabilidad
y la referencia de cada ingrediente.

### Perfiles por dosificador

Los tres perfiles tienen objetivo nominal de **25 g**; están inicialmente
**SIN_CALIBRAR**. Mantener separados los datos de los tres ingredientes.
La configuración es volátil (RAM): se pierde al reiniciar. El controlador
Python futuro deberá cargar y conservar perfiles verificados.

```text
DOSIF CONF <estacion> GIW <objetivo_g> <corte_g> <max_alimentacion_pasos> <cola_pasos> <pasos_s> <dir> <pwm_agitador> <ciclos_previos> <ms_por_sentido> <ms_pausa> <tolerancia_g>
DOSIF CONF <estacion> TURNS <objetivo_g> <pasos_calibrados> <pasos_s> <dir> <pwm_agitador> <ciclos_previos> <ms_por_sentido> <ms_pausa> <tolerancia_g>
```

Estación 4 chocolate, 3 vainilla, 2 leche. Los pulsos del tornillo se configuran
según pasos/vuelta y microstepping comprobados. Los números experimentales
del módulo anterior no se copian automáticamente: se requiere calibrar cada
tornillo, residual, sentido, PWM, velocidad y tolerancia. GIW toma referencia
estable del vaso y contenido **después del transporte y antes de la agitación**.
Agitador alterna horario/pausa/antihorario/pausa; tornillo mantiene un sentido.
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

Los comandos de banco solo se aceptan con puertas cerradas, sistema armado,
libre y con heartbeat. Los actuadores de transporte y banco se excluyen
mutuamente. El contador representa pulsos STEP, no medición de posición
por encoder. Se conserva la sintaxis básica de mantenimiento, no se simula
una firma de firmware anterior: `GDOSE` y `FEEDOFF` del banco GIW antiguo
se sustituyen aquí por perfil y corte local autónomo.

### Recorrido automático

| Comando | Flujo |
|---|---|
| `RUN 4` | Est. 5 agua → 4 chocolate → 1 entrega. |
| `RUN 4 MILK` | 5 agua → 4 chocolate → 2 leche → 1 entrega. |
| `RUN 3` | 5 agua → 3 vainilla → 1 entrega. |
| `RUN 3 MILK` | 5 agua → 3 vainilla → 2 leche → 1 entrega. |
| `HOME`, `REVERSE`, `FORWARD` | Movimiento manual a 5/5/1 si sistema libre. |
| `PUMP` | Agua 6,4 s; requiere estación 5, puertas cerradas, vaso estable y ARM. |

RUN requiere estación 5, HX711 calibrado/tarado, vaso estable, puertas cerradas
y perfiles calibrados de todos los ingredientes seleccionados. No acepta
`RUN 2` como tercer sabor: leche es complemento. Agua sigue siendo temporizada
6,4 s como el firmware original; no se presume que ese tiempo entregue una
masa exacta. Antes de cada ingrediente se toma una referencia nueva, por lo que
no se interpreta el agua ni el sabor anterior como masa de leche.

En estación 1 no se retorna por simple tiempo. Se espera apertura de la puerta
de recolección, retirada del vaso confirmada por masa baja estable y cierre
de ambas puertas. Si RETURN_ON, retorna con heartbeat vigente; de lo contrario
permanece en estación 1 listo para HOME. Si HX711 pierde señal, se interrumpe
el pedido: el firmware no puede comprobar presencia por otra entrada.
Mantener puertas cerradas durante toda maniobra. Los sensores de posición
se filtran 15 ms y un movimiento tiene plazo máximo de 15 s. Las vibraciones
del carro pueden provocar falsos negativos conservadores en detección de vaso;
comprobar y calibrar en banco antes de uso físico.

Telemetría: `SENS:1,0,0,0,0` (ejemplo posición), `SAFE:carga,entrega,vaso,hx`
(1 = estado válido/cerrado/presente), `DOSIF MASS ms instant promedio pwm x_activo`
y `DOSIF XCOUNT`.
El administrador web utiliza además, cada 250 ms:

- `ACT:verificado,bomba,carro_pwm,carro_dir,ag_canal,ag_pwm,ag_dir,eje_canal,eje_activo,eje_dir,pasos,objetivo,spr,pps`. Canal -1: ninguno; 0=X, 1=Y, 2=Z. Sentido lógico -1/0/+1; el eje conserva su último DIR cuando se detiene. El contador corresponde al último eje utilizado. Las señales son comandadas y los pasos son pulsos emitidos, no feedback de encoder o caudal. `spr` corresponde al valor declarado para el microstepping y `pps` es la frecuencia configurada.
- `WEIGHT:raw_valido,raw,calibrado,tarando`. RAW es el ADC sin convertir; usar únicamente si raw_valido=1. SAFE HX indica masa fresca después de calibración y tara, no disponibilidad del ADC bruto.
- Pruebas atómicas del banco: `DOSIF TESTDC estacion pwm dir dur_ms pausa_ms` (100–10000 ms) y `DOSIF TESTSTEP estacion dir pasos pps spr` (hasta 30 s nominales, 1–1000 pps y máx. 100000 pulsos). Estaciones 4=X, 3=Y, 2=Z. Requieren ARM, libre y protecciones activas; no cambian la selección global DOSIF SELECT.

El firmware emite mensajes de etapa de banda y de dosis
`D_START`, `D_SCREW_START`, `D_FEED_OFF`, `D_DONE` y `ERROR:`.

## Validación

En Linux con g++:

```sh
bash tests/firmware_host/run_tests.sh
```

Compila el sketch en C++11 con Arduino y HX711 simulados (sin energizar hardware).
Prueba asignación del shield, selección exclusiva de los tres agitadores por D44,
pausa de conmutación, puertas desconectadas bloqueando ARM, pinout bloqueado por defecto, pedidos chocolate+leche y vainilla sin leche,
referencias independientes, recolección/retorno, puerta abierta, watchdog, STOP,
exclusividad del banco, retirada del vaso, desconexión de HX711, falta de flujo,
perfil inválido, masa insuficiente y timeout del carro. Falta compilar con
Arduino AVR real, probar continuidad, electrónica y calibrar mecánica/polvos.
