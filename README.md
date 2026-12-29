# ProteinMachine_Ukumari

## Alternativas de interfaz

- **Web (demostración local):** `python -m dosificadora --web --arduino-virtual`. Abre el navegador en `http://127.0.0.1:8765`. No necesita Arduino físico ni clave Stripe.
- **Tkinter con Arduino virtual:** `python -m dosificadora --arduino-virtual`. Conserva el panel original y el modo administrador.
- **Tkinter con Arduino físico:** `python -m dosificadora`. Comportamiento original.

### Administrador web del Mega

En la demo, pulsa **Administrador** o abre `http://127.0.0.1:8765/admin`. PIN demo: `123`. Lecturas y pruebas simuladas; no se interrumpe un pedido en curso.

Para el banco real, carga `firmware/UkumariMega/UkumariMega.ino` actualizado en el Mega, cierra el monitor serie y otras interfaces y ejecuta:

```cmd
python -m dosificadora --web --mega-admin COM5
```

En Linux usa el puerto asignado, por ejemplo `/dev/ttyACM0`. El programa solicita un PIN de operador nuevo (o lee `UKUMARI_ADMIN_PIN`). Solo acepta conexiones HTTP locales, sin pedidos reales ni Stripe. El panel muestra IR, vaso por peso, ADC HX711, gramos, PWM, dirección lógica, relé de bomba y pulsos del tornillo. Las vueltas son estimadas a partir de pulsos y pasos/vuelta; no hay encoders ni caudalímetro. La calibración y la tara requieren el carro vacío y desarmado. **Revisión sin sensores de puerta:** la interfaz ya no muestra ni solicita puertas. El firmware V2 ya no usa D42/D48. El administrador del Mega real permite diagnóstico, calibración/tara y configuración sin energizar de inicio. ARM y las pruebas solo quedan disponibles si el equipo responsable valida físicamente el pinout y las guardas fijas con paro independiente, y registra ambas comprobaciones en Pines.h; en la revisión actual ambos indicadores están en 1, sin que esto sustituya la comprobación física. No representan sensores ni certificación de seguridad. STOP desarma todas las salidas; el cierre de sesión o pérdida de sondeo hace que el servidor solicite STOP y deje de emitir PING. No equivale a un paro de emergencia físico.

Consulta [LEEME_WEB.md](LEEME_WEB.md) para el flujo web, la configuración y el alcance de la simulación.

Panel Tkinter de referencia de 800×480 y pantalla completa para la dosificadora UKUMARI (Escape sale de pantalla completa). Requiere Python 3.10 o posterior.

## Abrir el panel

```sh
python -m pip install -r requirements.txt
python -m dosificadora
```

En Raspberry Pi OS, instala Tkinter con `sudo apt install python3-tk` si falta y usa un entorno virtual para las dependencias de Python. En Windows puedes usar `py`. También puedes ejecutar directamente `dosificadora/__main__.py` desde el editor. El panel usa `logo.png` de tu carpeta de usuario si está disponible.

Al abrir el panel se intenta conectar automáticamente al puerto seleccionado (se prioriza `/dev/ttyACM0` si está disponible). En **Admin**, con el PIN `123`, puedes desconectar, seleccionar el puerto correcto y volver a conectar. Si se pierde la conexión se reintenta el mismo puerto. La comunicación usa 115200 baudios. Al conectar se envían `INVERT`, el PWM configurado y la opción de retorno. Comprueba el sentido de giro antes de ejecutar un pedido: `INVERT` alterna el sentido y presupone que Arduino se reinicia al abrir el puerto.

## Probar con Arduino virtual

```sh
python -m dosificadora --arduino-virtual
python -m unittest discover -s tests -v
```

El puerto **Arduino virtual** se conecta automáticamente. Puedes realizar pedidos y probar los controles de Admin sin placa, USB ni credenciales de Stripe (el cobro está desactivado de inicio en este modo). Usa los mismos comandos, estados del proceso y tiempos de espera que el firmware. Emula las cinco señales IR, la bomba, la rampa PWM, el movimiento hacia ambas direcciones, el retorno opcional y el paro. El tiempo de desplazamiento es una aproximación: 0,5 s por tramo al PWM 135 una vez alcanzada esa velocidad, con aceleración inicial. No representa una calibración mecánica de la banda real.

## Firmware Arduino

### Firmware integrado Mega 2560 (banco de puesta en marcha)

Se incorpora [firmware/UkumariMega/UkumariMega.ino](firmware/UkumariMega/UkumariMega.ino), con tres tornillos X/Y/Z, tres agitadores con PWM D44 compartido, bomba D33 activa HIGH, carro con PWM D45, HX711 único en el carro, cinco IR. Las entradas de puerta se han retirado del nuevo firmware y de la interfaz; la protección de acceso será mediante guardas mecánicas fijas, cuya validación todavía está pendiente. Chocolate/vainilla/fresa tienen objetivos nominales de 25 g y perfiles independientes, inicialmente sin calibrar. Los pedidos son RUN 4 (chocolate), RUN 3 (vainilla) o RUN 2 (fresa), todos con agua. Las salidas arrancan desactivadas y requieren ARM explícito; la validación física sigue siendo imprescindible. Véase el [pinout, protocolo y validación](firmware/UkumariMega/PROTOCOLO.md).

La terminal de puesta en marcha es `python -m dosificadora.mega_terminal COM5 --telemetria` (ajustar puerto). El nuevo firmware se conecta al **administrador web local** (ver abajo). La interfaz cliente web y Tkinter siguen con su integración anterior; los firmwares originales se conservan.

### Firmware original de transporte (respaldo)

Abre [`firmware/arduino_control/arduino_control.ino`](firmware/arduino_control/arduino_control.ino) en Arduino IDE, selecciona la placa y el puerto de la banda y carga el sketch. Es el código de control de banda y bomba aportado por el equipo, adaptado al protocolo modular.

| Elemento | Pin Arduino |
|---|---|
| L298N IN1, IN2, ENA (PWM) | D9, D8, D10 |
| Relé bomba (activo en LOW) | D12 |
| IR estaciones 1 a 5 (activos en LOW) | D2, D3, D4, D5, D6 |

**Importante:** se conserva el pinout del compañero. Los pines D2, D5, D8 y D9 coinciden con señales del CNC Shield de las pruebas de dosificación. No cargar este firmware en un Mega con ese shield conectado sin resolver previamente las asignaciones y verificar el cableado. Este sketch de banda aún no controla el tornillo, los agitadores ni la celda de carga. El sketch experimental de dosificación está guardado por separado; no deben cargarse ambos como si fueran un único programa.

Secuencia automática:

1. Llevar el carro a la estación 5 si no está allí.
2. Encender la bomba durante 6,4 s y apagarla.
3. Avanzar a la estación elegida (4, 3 o 2) y esperar 3 s.
4. Avanzar a la estación 1 (entrega) y esperar 3 s.
5. Regresar a la estación 5 si el retorno automático está activado, o terminar en la 1.

| Comando | Función |
|---|---|
| `RUN 4`, `RUN 3`, `RUN 2` | Iniciar pedido. |
| `HOME`, `REVERSE`, `FORWARD` | Buscar estación 5, retroceder a 5 o avanzar a 1. |
| `PUMP` | Prueba manual de agua de 6,4 s. |
| `SPEED n` | PWM objetivo de 0 a 255 (inicial 135). Rampa de 1 unidad cada 12 ms. |
| `INVERT` | Alternar sentido de giro. |
| `RETURN_ON`, `RETURN_OFF` | Activar o desactivar retorno automático. |
| `STOP` | Apagar motor y bomba, cancelar ciclo. |

La placa envía telemetría `SENS:` de los cinco sensores cada 250 ms. Se rechazan pedidos y pruebas de agua simultáneos; los movimientos se detienen al detectar el destino o superar 15 s. El límite es preventivo y debe comprobarse en el prototipo con la velocidad real. El paro por software no sustituye un paro físico de emergencia.

## Banco de dosificación en Admin (modo virtual)

Arranca con `python -m dosificadora --arduino-virtual`. Entra en Admin (PIN `123`).
La cabecera conserva una única conexión serie y un paro global. Las cuatro pestañas son:

- **Banda y agua:** sensores IR, velocidad, movimiento, bomba y consola existente.
- **Control manual:** agitador DC por tiempo o alternado, PWM y pausas; tornillo continuo,
  por pasos o vueltas, sentido fijo, contador y puesta a cero; tara y parámetros HX711.
- **Dosificación:** objetivo, perfiles, previsión de corte, preagitación, alimentación,
  descarga residual y evaluación de la masa final.
- **Experimentos:** editor de patrones, ensayo por vueltas, gráfica de ganancia de peso
  y exportación CSV. La cabecera de masa, vueltas y estado y los botones de inicio/paro
  quedan fijos: desplaza solo los parámetros mediante la barra lateral. En Dosificación
  y Experimentos, la gráfica y el último resultado permanecen a la derecha. Puedes
  colocar/retirar el vaso virtual o tarar desde cualquiera de las tres pestañas del banco.

Para realizar la primera dosis virtual:

1. Ve a Control manual, espera la tara automática (sin vaso) y activa **Vaso colocado
   (102,4 g)** en las entradas del banco virtual. Espera la lectura estable.
2. Ve a Dosificación. El perfil predeterminado de una instalación nueva es **Último ensayo**.
   Pulsa **Previsión** y **Iniciar dosis**. Al iniciar se mide la
   referencia del vaso en software; no se vuelve a tarar físicamente el HX711.
3. Espera que el tornillo y el agitador finalicen y la masa se estabilice. La pantalla y
   el registro muestran el resultado, error y corte real. Para ensayar otro vaso vacío,
   retira el vaso virtual y colócalo de nuevo desde cualquiera de las pestañas del banco.
4. Usa **Detener** para detener solo dosificación o **DETENER TODO** para cancelar banda,
   bomba, dosificación y cualquier pago en espera. No se puede mover la banda ni iniciar
   pedidos de cliente durante ensayos de dosificación, ni iniciar dosificación cuando
   la banda, la bomba o un pago estén activos.

| Parámetro | Último ensayo (predeterminado) | Inicial |
|---|---:|---:|
| Objetivo | 25 g | 25 g |
| Caudal del controlador | 1,90885 g/vuelta | 1,90885 g/vuelta |
| Residual previsto | 11 g | 4,4146 g |
| Corte estimado (sin margen) | 14 g | 20,5854 g |
| Velocidad del tornillo | 200 pasos/s | 100 pasos/s |
| PWM agitador | 255 | 150 |
| Sentido fijo del tornillo | Antihorario | Horario |
| Pasos/vuelta | 200 | 200 |
| Preagitación (1 ciclo) | 11 s | 11 s |
| Máximo de descarga | 9 vueltas | 9 vueltas |
| Asentamiento / tolerancia | 2,5 s / ±0,5 g | 2,5 s / ±0,5 g |

Los valores proceden del archivo adjunto `Banco_Ganancia_Peso.rar` (BANCO_V9_GIW).
Los datos transcritos de los 7 ensayos de alimentación y 5 de descarga están en
[`datos/calibracion_ensayos.csv`](datos/calibracion_ensayos.csv).
El perfil se puede editar, guardar, o restaurar desde ambos botones. Los 66 registros
históricos originales no se publican en el repositorio.

El programa conserva el factor HX711 224 cuentas/g, usa una referencia medida
con vaso estable (mínimo 0,8 s de cobertura reciente y umbral inicial >100 g),
y decide el corte por una media corta de 0,3 s. La tara física se hace sin vaso,
el gráfico usa el promedio móvil de 10 muestras y se mide el resultado tras el asentamiento.
Se mantienen los límites de alimentación y descarga, confirmación de corte, parada ante
retirada de vaso, pérdida de masa o fallo HX711 y watchdog de 3 s. El contador representa
pulsos STEP, no mediciones de un encoder.

El modelo virtual de la planta es **independiente** del perfil del controlador. En Control
manual se puede seleccionar la planta **Calibración inicial** (1,90885 g/vuelta, residual
4,4146 g durante unas 8,028 vueltas) o **Ensayo posterior** (estimación de ~1,49 g/vuelta
y descarga de 10,845 g en 9 vueltas a partir del ensayo de 26/11/2026 12:49:20). La ganancia
es aproximada por vueltas, con variaciones reproducibles y ruido de medición. No reproduce
la física real de preagitación, atascos, cambio de PWM ni caída del polvo con precisión:
las masas de la simulación no certifican el rendimiento del prototipo. Se pueden inyectar
retirada de vaso, flujo bloqueado, ausencia de señal HX711 y saturación para probar fallos.

### Datos locales

Los ensayos nuevos guardan CSV y JSON con la etiqueta `simulated: true` en
`~/.ukumari/dosificacion/registros/virtual/` (en Windows, dentro de la carpeta del usuario).
Los perfiles, parámetros de balanza y patrones editados se guardan en
`~/.ukumari/dosificacion/`. Opcionalmente `UKUMARI_DATOS_DOSIFICACION` indica otra carpeta.
No se requieren variables de entorno para el funcionamiento predeterminado ni nuevas librerías.

### Contrato serial del simulador y versión anterior de banco

El simulador expone los comandos y respuestas del banco original en un canal lógico
encapsulado: `DOSIF <comando>` / `DOSIF <respuesta>`. Esto evita confundir `RUN 4` (pedido)
con `DOSIF RUN 255 1 5000 500` (agitador). El `STOP` sin prefijo es paro global;
`DOSIF STOP` detiene solo los motores de dosificación.

| Comando encapsulado | Función |
|---|---|
| `DOSIF HELLO`, `STATUS`, `PING` | Identificación, estado y heartbeat (añadir DOSIF a cada comando). |
| `DOSIF TARE`, `XZERO` | Tara vacía y contador (añadir DOSIF a cada comando). |
| `DOSIF RUN …`, `DOSIF CYCLE …`, `DOSIF DCSTOP` | Control DC. |
| `DOSIF XRUN …`, `DOSIF XSTOP` | Control tornillo. |
| `DOSIF PAT …` | Patrón experimental. |
| `DOSIF GDOSE …`, `DOSIF FEEDOFF …` | Dosis por masa y corte de alimentación. |

Se conservan los mensajes `MASS`, `XCOUNT`, `D_START`, `D_SCREW_START`,
`D_FEED_OFF`, `X_DONE`, `P_START`, etc. El prefijo se implementa en el emulador; el firmware integrado utiliza un protocolo
versionado con nuevos perfiles por canal y no debe confundirse con el banco antiguo.

El código original del banco se almacena sin unificar en
[`firmware/BancoPruebas/BancoPruebas.ino`](firmware/BancoPruebas/BancoPruebas.ino).
Requiere HX711 de bogde/Bogdan Necula, 115200 baudios y los pines originales del banco:
HX711 DT D12 y SCK D13; tornillo STEP D2, DIR D5, ENABLE D8; agitador EN D10,
IN1 D11, IN2 D9. El código de banda utiliza varios de estos mismos pines.
No cargar ambos sketches sobre el Mega con actuadores conectados ni unirlos sin revisar
el pinout, la separación de los comandos y las condiciones de seguridad.
El modo físico Tkinter conserva el control de banda y bomba con el firmware original;
la nueva versión Mega se prueba por separado mediante la terminal de banco hasta adaptar
las interfaces y validar el hardware. Los pedidos de cliente y pagos existentes no cambian.

## Cobro QR con Stripe

El cobro está activado al abrir el panel con Arduino real y desactivado con Arduino virtual. En **Admin**, cambia **Cobro QR** para exigir o desactivar el pago antes de preparar el batido. Los precios de las estaciones 4, 3 y 2 son USD 3.50, 4.00 y 4.50, respectivamente.

En cada equipo, instala las dependencias y guarda la clave de prueba de Stripe una sola vez en el almacén de credenciales del sistema. El segundo comando solicita la clave sin mostrarla en pantalla.

```sh
python -m pip install -r requirements.txt
python -m keyring set UKUMARI Stripe
```

En la Raspberry Pi puedes guardar la clave directamente en código Python local. Crea `dosificadora/stripe_local.py` con permisos de lectura y escritura para el usuario que ejecuta el panel (`chmod 600 dosificadora/stripe_local.py`) y añade esta línea con tu clave:

```python
STRIPE_SECRET_KEY = "sk_test_REEMPLAZA_CON_TU_CLAVE"
```

Git ignora ese archivo. Reinicia el panel después de actualizar la clave. Si existe `UKUMARI_STRIPE_SECRET_KEY`, esa variable tiene prioridad sobre el archivo local. El almacén de credenciales se usa cuando ambas configuraciones están vacías o ausentes. En Arduino virtual se aceptan claves de prueba `sk_test_` o `rk_test_`.

Para publicar las páginas de retorno por primera vez, selecciona **Deploy from a branch**, la rama `feat/simulador-dosificadora` y la carpeta `/docs` en [Settings → Pages](https://github.com/andyjp123/ProteinMachine_Ukumari/settings/pages). El panel usa las URLs de GitHub Pages por defecto. Para usar otras páginas HTTPS, configura `UKUMARI_STRIPE_SUCCESS_URL` y `UKUMARI_STRIPE_CANCEL_URL`.

El QR lleva al cliente a Stripe Checkout. El panel consulta la sesión y habilita un solo `RUN` si Stripe confirma el pago por el importe esperado. Al cancelar desde el panel o vencer la espera de tres minutos, el programa intenta expirar la sesión de Stripe. Si se confirma el pago y falla el envío de `RUN`, Admin registra la referencia de la sesión y el panel solicita asistencia. La escritura al puerto no confirma por sí sola que Arduino haya completado el pedido.

El flujo local consulta Stripe mientras el panel está abierto. Para uso desatendido, se requiere persistir los pedidos y reconciliar el pago con la entrega incluso tras un reinicio. Véase la [guía de cumplimiento de Checkout](https://docs.stripe.com/checkout/fulfillment).

## División del código

| Archivo en `dosificadora/` | Función |
|---|---|
| `interfaz_tk.py`, `interfaz.py` | Vistas Usuario y Admin, diálogo QR y arranque del panel. |
| `pagos.py` | Precios, sesiones Stripe y verificación de pago. |
| `conexion_serial.py`, `arduino_virtual.py` | Transporte serial compartido y emulador de banda. |
| `interfaz_dosificacion.py` | Pestañas de mantenimiento, ciclo GIW y registro de ensayos. |
| `experimentos.py` | Modelos de control, validación, patrones y persistencia CSV/JSON. |
| `dosificacion_virtual.py` | Emulación de la planta y del protocolo BANCO_V9_GIW. |
| `carro.py`, `sistema_agua.py` | Comandos de movimiento, lecturas IR por estación y prueba de bomba. |
| `dosificacion.py`, `pesaje.py`, `recetas.py`, `sensores.py` | Contratos previos para la futura integración de recetas y hardware. |

Para colaboración, coordinen los cambios en los contratos compartidos y ejecuten las pruebas antes de abrir un pull request.


## Lectura y mantenimiento del código

Los comentarios de implementación se escriben en español. El código Python usa
cuatro espacios por nivel y el firmware C++/Arduino, JavaScript, HTML y CSS
usan dos. Se conservan los nombres, mensajes serie, comandos, pinout y
comportamiento de la versión V2; los archivos de biblioteca QR externos no se
reformatean.

| Archivo o carpeta | Responsabilidad |
| --- | --- |
| `dosificadora/interfaz.py` | Selección de interfaz y modo de conexión. |
| `dosificadora/interfaz_tk.py` / `interfaz_dosificacion.py` | Cliente Tkinter y banco GIW anterior. |
| `dosificadora/arduino_virtual.py` / `dosificacion_virtual.py` | Simulación del transporte y banco experimental anterior. |
| `dosificadora/web/ciclo.py` / `ciclo_mega.py` | Ciclo de compra virtual y coordinación del pedido en Mega V2. |
| `dosificadora/temperatura.py` | Monitor DS18B20 de los buses GPIO4 y GPIO17. |
| `dosificadora/web/admin.py` / `configuracion.py` | Telemetría, validación de órdenes, persistencia virtual y sesión del administrador. |
| `dosificadora/web/servidor.py` | Rutas HTTP, API y sincronización. |
| `dosificadora/web/static/` | Pantallas, eventos del navegador, estilos y código QR. |
| `firmware/UkumariMega/Pines.h` | Mapa de pines y declaraciones de verificación física. |
| `firmware/UkumariMega/Actuadores.h` / `Transporte.h` | Accionamiento de motores y carro. |
| `firmware/UkumariMega/Sensores.h` / `Pesaje.h` | Entradas IR, HX711, tara y filtrado de masa. |
| `firmware/UkumariMega/Dosificacion.h` / `Banco.h` | Control de dosificación y pruebas manuales. |
| `firmware/UkumariMega/Memoria.h` / `Patron.h` | Persistencia EEPROM y patrones temporales de los motores. |
| `firmware/UkumariMega/Ciclo.h` | Coordinación de los subsistemas y transiciones del ciclo. |
| `firmware/UkumariMega/UkumariMega.ino` | Recepción serial, protocolo y loop principal. |
| `firmware/LoadCell/LoadCell.ino` | Ensayo independiente del HX711. |
| `tests/` | Comprobaciones automatizadas sin hardware real. |

Para consultar el protocolo del Mega V2, ver
[`firmware/UkumariMega/PROTOCOLO.md`](firmware/UkumariMega/PROTOCOLO.md).
Los sketches anteriores son históricos, con sus propios pines y protocolo.

### Ajustes del administrador web
El transporte dispone de PWM y polaridad configurables; cada conjunto X/Y/Z de
dosificación admite sentido independiente del tornillo y agitador, patrones
fijo/alterno/ambos sentidos y pruebas combinadas. El factor de calibración y
los ajustes se conservan en EEPROM del Mega; la demo guarda sus propios
parámetros en un archivo local independiente. No se restauran ARM ni tara.
Para los pasos de operación y actualización del firmware, consultar
[`LEEME_WEB.md`](LEEME_WEB.md).
