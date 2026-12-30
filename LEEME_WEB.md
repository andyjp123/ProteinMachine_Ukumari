# UKUMARI · Prototipo de interfaz web (v0.1)

La interfaz web se incorpora como alternativa al panel Tkinter del repositorio. Se ejecuta **localmente**, no requiere Arduino conectado y no realiza pagos reales. El panel Tkinter y los dos firmwares originales se mantienen. También existe un administrador web dedicado al nuevo firmware integrado del Mega.

## Ejecutar en Windows

1. Actualiza tu copia local de la rama `feat/simulador-dosificadora` mediante `git pull --ff-only`.
2. Abre CMD o Anaconda Prompt, entra en la raíz del repositorio (la que contiene `README.md` y `dosificadora`).
3. Activa el mismo entorno de Python que has utilizado para UKUMARI. Se recomienda Python 3.10 o superior.
4. Para iniciar el prototipo:

```cmd
python -m dosificadora --web --arduino-virtual
```

Se abrirá el navegador predeterminado. Si no lo hace, escribe `http://127.0.0.1:8765` en su barra de direcciones. El botón **Pantalla completa** permite ocultar el navegador (también puedes usar F11). La consola queda abierta hasta presionar Ctrl+C.

La nueva interfaz usa Python (servidor de la biblioteca estándar), HTML, CSS y JavaScript sin servicios externos. El generador QR es local. **No necesitas la clave de Stripe, internet ni instalar librerías adicionales para la demo web.**

### Abrir la interfaz antigua de Tkinter

```cmd
python -m dosificadora --arduino-virtual
```

Este es el comando habitual, sin `--web`. El administrador sigue allí. Por ahora, el panel Tkinter se inicia mediante este comando, no desde la página web. Aquí sí se aplican los requisitos de la versión anterior:

```cmd
python -m pip install -r requirements.txt
```

Para arrancar el Tkinter con Arduino físico se conserva su comando original `python -m dosificadora`. No se ha cambiado su integración ni se ha probado contra hardware en esta fase.

### Probar el pago desde el mismo ordenador

Selecciona Chocolate, Vainilla o Fresa y pulsa Continuar al pago. Todos los sabores se preparan con agua. El QR lleva a una página de confirmación de demostración. Puedes pulsar **Abrir enlace de prueba** o **Simular pago confirmado**. No se abre Stripe, ni se solicitan datos de tarjeta ni se cobra. La pantalla de la máquina se actualiza al confirmar el pago.

### Probar escaneando el QR desde el móvil o tablet

La opción es exclusivamente de demostración. Conecta el equipo y el móvil a una misma red privada de pruebas.

```cmd
python -m dosificadora --web --arduino-virtual --host 0.0.0.0 --sin-navegador
ipconfig
```

Identifica la dirección IPv4 de tu adaptador Wi-Fi (p. ej. 192.168.1.20). En el navegador **del equipo donde se ejecuta UKUMARI**, abre `http://<IPv4-del-equipo>:8765` en lugar de localhost. Así, el QR incluirá una dirección que el móvil puede alcanzar. Si tu firewall bloquea el acceso, permite el puerto solo en la red privada de laboratorio. No publiques ni expongas este servidor a internet: la demo cliente no incluye aislamiento entre múltiples clientes. El administrador tiene PIN, pero el modo real no se expone a la red.

Por defecto el servidor escucha solamente en `127.0.0.1`. Puedes cambiar el puerto con `--port 8766`.

## Administrador web

En el pie de la página cliente, pulsa **Administrador**. PIN de demostración: `123` (puede cambiarse mediante `UKUMARI_ADMIN_PIN`). No necesitas Stripe. Al entrar, el cliente queda temporalmente en mantenimiento. Solo se admite una sesión y no se puede entrar durante un pedido.

- Los cinco IR muestran estación y nivel lógico; también se visualiza la presencia derivada del peso y el estado del HX711. No hay sensores de puerta en la interfaz.
- El pesaje incluye ADC bruto, masa instantánea, promedio y gráfico de 30 segundos. Se puede introducir el factor calibrado y tarar la plataforma vacía.
- El transporte y los agitadores muestran PWM y sentido lógico; la bomba muestra el estado comandado del relé; el último tornillo muestra pulsos, objetivo, vueltas estimadas y frecuencia configurada. No se mide físicamente el giro, las rpm reales o el caudal.
- En la demo: ARM explícito, movimiento hacia estaciones 1/5, PWM de transporte, bomba, prueba de patrón de agitador (máx. 60 s), prueba de eje X/Y/Z (máx. 30 s) y STOP global. En el Mega real se permite solo diagnóstico y calibración/configuración sin energizar hasta validar pinout, guardas fijas y paro físico independiente; la revisión actual tiene ambos indicadores en 1; no son confirmación física. Tras una validación física por el equipo responsable, el banco exige ARM explícito.
- En el modo real, primero actualiza el sketch integrado, cierra otras aplicaciones que usen el puerto serie y ejecuta `python -m dosificadora --web --mega-admin COM5` (Linux: sustituye por el puerto correspondiente). Define un PIN distinto del de demo; solo se permite acceso local. La web cliente, Stripe y la interfaz Tkinter no se conectan al firmware real por esta vía.
- El nuevo firmware sigue bloqueado por defecto para diagnóstico. Al no instalar sensores de puerta, la activación física queda pendiente de la protección de acceso alternativa. D42/D48 ya no se configuran ni se leen. El paro físico independiente y las guardas fijas deben comprobarse antes de habilitar cualquier movimiento; su validación sigue pendiente. La mera confirmación de que se instalarán no habilita el banco.
- Al salir, ocultar la pestaña o perder la sesión (3 s sin sondeo), se solicita STOP y se deja de enviar PING; el Mega mantiene su watchdog serial. Si se pierde la telemetría, los valores se muestran como no disponibles.

### Navegación por sistemas

Las pestañas **General**, **Transporte**, **Dosificación**, **Pesaje**, **Agua**
y **Temperatura** agrupan lecturas y ajustes de cada subsistema. ARM y PARAR TODO
permanecen visibles. Cambiar de pestaña no envía órdenes al Arduino.
Los botones muestran respuesta inmediata al toque en dorado, solicitud pendiente
en ámbar, confirmación verificada en verde y error en rojo; el botón de parada
conserva su color rojo.

### Uso con pantalla táctil (Raspberry Pi)

- **Acceso:** el teclado numérico incorporado permite introducir un PIN numérico, borrarlo con C o corregir el último carácter con ⌫. El campo sigue ocultando el código y admite también el teclado físico para PIN alfanuméricos. No cambia el PIN ni se guarda en el navegador.
- **Parámetros:** toca cualquier campo numérico de pesaje o pruebas para abrir el teclado compartido. Admite decimales donde el campo los permita y signo negativo para el factor HX711. Aceptar actualiza únicamente el campo, no envía órdenes. Cancelar conserva el valor anterior.
- **Calibración, tara y ARM:** las tres confirmaciones se muestran dentro de la página. No bloquean el sondeo de 400 ms: puedes leerlas y responder sin que expire la sesión por una ventana emergente. Cancelar no envía ninguna orden.
- **Parar todo:** el botón de cabecera permanece accesible sobre las ventanas y descarta cualquier confirmación o edición pendiente. Si se pierde la sesión o la conexión, las ventanas se cierran. Se conserva el límite de 3 s sin sondeo, el envío de STOP y el watchdog; no constituye un paro de emergencia físico.
- La pantalla está adaptada al formato horizontal de 800 × 480 y a pantallas estrechas, sin depender del teclado virtual del sistema operativo. Para arrancar el servidor sin escribir un nuevo PIN en la terminal, configura localmente `UKUMARI_ADMIN_PIN` antes del inicio; el modo real sigue exigiendo un PIN distinto de 123 de al menos cuatro caracteres.
- El HX711 del montaje actual utiliza DT D38 y SCK D40. La rotulación del administrador refleja estos pines.


## Ajustes persistentes de motores y pesaje

Actualiza primero el repositorio y carga el sketch `firmware/UkumariMega/UkumariMega.ino`
en el Mega, con actuadores desenergizados. La compatibilidad de comandos V2 se
mantiene, pero los nuevos controles requieren el firmware actualizado.

1. En `/admin`, pulsa **PARAR TODO** antes de guardar parámetros de motor.
   En **Transporte**, selecciona PWM y polaridad hacia estación 1, confirma
   **Guardar transporte** y comprueba la respuesta del Mega. No inviertas un
   motor en movimiento. Verifica el sentido físico con el equipo protegido y
   supervisado antes de utilizar los pedidos.
2. En **Pesaje**, introduce el factor medido y pulsa **Calibrar y guardar**.
   Después realiza la tara del carro vacío. El factor persiste; la tara no.
3. En **Dosificación**, selecciona X, Y o Z. Elige por separado el signo lógico
   del tornillo y el primer signo del agitador, PWM, modo, tiempos, ciclos,
   pasos/vuelta, vueltas, frecuencia y retardo para ensayo conjunto.
   **Guardar ajuste del conjunto** memoriza solo el sabor seleccionado;
   **Cargar guardado** descarta el borrador seleccionado.
4. Selecciona **Probar patrón** para el agitador solo o **Probar conjunto**
   para tornillo y agitador juntos (con retardo opcional del agitador). El
   primero dura hasta 60 s; el segundo está limitado a 30 s y finaliza con los
   pulsos del tornillo. ARM es explícito. La agitación previa al tornillo del
   perfil automático conserva su propia lógica.
5. Para transferir orientación y patrón al perfil automático ya calibrado,
   guarda el conjunto y confirma **Copiar giro y patrón al perfil automático**.
   La acción no cambia objetivo de masa ni pulsos calibrados y no inicia un
   pedido. Repite las comprobaciones de dosificación antes del uso automático.

**Si los agitadores no responden tras actualizar Python:** un Mega con el
sketch V2 anterior no reconoce TESTPAT/TESTPAIR ni reporta CONFIG/MOTORCFG.
Subir el firmware actualizado es necesario para probar patrones y guardar
configuración. **Probar giro directo · 2 s** usa el comando existente TESTDC,
solo requiere los parámetros de canal, sentido y PWM (además de ARM y las
protecciones). El patrón aislado tampoco depende de los pasos, velocidad o
retardo del tornillo. Las salidas y la aceptación o error del Mega aparecen
junto a los botones; un PWM positivo indica salida comandada, no que el
motor haya girado físicamente. No se debe cambiar cableado con potencia.

En **Transporte**, el campo **Tiempo máximo entre sensores (s)**
permite ajustar el plazo (1–60 s, inicialmente 15 s). Pulsa **PARAR TODO**,
edita el campo, pulsa **Guardar tiempo** y confirma; comprueba el valor reportado.
Se aplica a viajes manuales y automáticos. Solo una nueva estación detectada
en el sentido de avance renueva el plazo; el destino siempre detiene el
motor. Una detección repetida o fija no evita `ERROR: CARRO_TIEMPO_TRAMO`.
El ajuste necesita cargar el firmware actualizado. En modo virtual, las
estaciones se simulan sucesivamente; si cambias un IR durante un viaje, las
detecciones pasan a ser manuales para probar la detención por tiempo.

### Umbral de corte por dosificador

En **Dosificación**, selecciona chocolate (X), vainilla (Y) o fresa (Z).
En el perfil automático selecciona **Ganancia de peso** e introduce objetivo,
umbral de corte del agitador, tolerancia, límite de alimentación, cola máxima,
frecuencia del tornillo y ciclos previos. Los límites en vueltas se convierten
a pulsos con los pasos/vuelta guardados para ese conjunto. Guarda el perfil
con el sistema desarmado y en reposo. No cambia los otros dosificadores
ni inicia actuadores. Los perfiles existentes conservan su patrón y orientación;
para cambiarlos, guarda el conjunto y usa **Copiar giro y patrón al perfil automático**.

Por ejemplo, con objetivo de 25 g y corte de 22 g, al detectar 22 g de
ganancia de peso el agitador se apaga. El tornillo continúa hacia el objetivo
dentro del límite de cola calibrado; los 3 g restantes son una estimación,
no un resultado garantizado. El límite de pulsos, el tiempo y la tolerancia
siguen vigentes. En modo por vueltas no hay corte por masa.
No se asignan automáticamente límites de pulsos no calibrados.

**Recuperar perfil guardado** reemplaza la edición con los valores reportados
para el sabor elegido. **Probar dosis guardada** requiere ARM, vaso presente,
carro en la estación correspondiente y las mismas protecciones de la máquina.
En el simulador las ganancias de masa son ilustrativas; no predicen el flujo
físico del polvo.

### Banco experimental: tornillo + agitador + HX711

Dentro de **Dosificación**, elige el conjunto X/Y/Z. Edita el sentido,
pasos/vuelta y velocidad del tornillo y el sentido, PWM y patrón del agitador
en los bloques de ensayo. Luego abre **Banco experimental**. Sus parámetros
de masa son independientes del perfil automático; usa **Copiar masas y
límites del perfil editado** si quieres partir de ese borrador.

- **Corte gravimétrico (GIW):** objetivo, corte del agitador, tolerancia,
  límite de vueltas de alimentación, cola máxima y ciclos de agitación previa.
  Al alcanzarse el corte se apaga el agitador y continúa el tornillo hasta
  el objetivo o el límite de cola.
- **Vueltas fijas y medición final:** usa las vueltas del bloque del tornillo;
  registra la ganancia estable y el error respecto al objetivo. No utiliza
  corte gravimétrico ni cola, pero mantiene el límite de sobredosis
  (objetivo + tolerancia) y el resto de protecciones.
- Ambos modos usan los parámetros de giro, PWM, patrón, pasos/vuelta y
  pasos/s **editados**, no necesitan una receta calibrada guardada y no
  escriben EEPROM. El patrón se repite durante la alimentación; la cantidad
  de ciclos previos se define en el banco, no en el ensayo de agitador aislado.

Con la plataforma tarada, el vaso presente, el carro en la estación del
sabor y las protecciones comprobadas, activa ARM y confirma **Iniciar ensayo
experimental**. El firmware obtiene una referencia estable, hace los ciclos
previos, dispensa y espera la estabilización. La gráfica muestra ganancias
instantánea y filtrada respecto a la referencia, junto con objetivo y corte;
se registran pulsos, PWM, sentido, fase y tiempo. Las salidas se reportan
como comandos, no como giro o caudal medido.

La masa final y el error se muestran solamente si existe una lectura final
estable, incluso cuando está fuera de tolerancia. El residual medido es
masa final menos ganancia registrada en el corte GIW. Un fallo de seguridad,
pérdida de estación/HX711/vaso, STOP o pérdida de enlace no se convierte en
un resultado válido. Se conservan las comprobaciones del firmware, el
watchdog y el límite máximo de cinco minutos por ensayo. Tras un fallo,
comprueba las condiciones y desarma antes de reintentar.

**Reutilizar parámetros del último ensayo** devuelve los parámetros a los
campos editables sin iniciar ni guardar. La tabla compara hasta 20 resultados
durante la ejecución del servidor. Descarga **muestras y parámetros (CSV)**
tras cada prueba para conservar su serie completa; la comparación también
se puede descargar como CSV. Las muestras y la tabla no se restauran al
reiniciar el servidor. Para cambiar una receta, utiliza explícitamente los
controles de guardado y verifica su calibración.

En modo virtual, selecciona la estación con los interruptores IR de
simulación (solo uno activo). La planta experimental de demostración usa
0,04 g/pulso; no reproduce la influencia física del PWM, la fluidez o la
inercia del polvo. Los datos virtuales están identificados y no sirven
para calibrar la máquina.

### Recuperación de configuración

El Mega conserva los ajustes y perfiles en EEPROM incluso tras desconexión.
Se muestra la confirmación del hardware; enviar un comando no equivale a
guardarlo. Si la conexión se pierde, revisa los valores reportados. Una
reconfiguración no restaura ARM, tara ni una prueba previa. En el simulador se
conservan preferencias separadas en `~/.config/ukumari/admin_virtual.json`
(o XDG_CONFIG_HOME); se cargan al iniciar. Para hardware real, el administrador
crea `~/.config/ukumari/admin_mega.json` con una copia de los valores completos
reportados por el Mega en reposo y desarmado, incluidos los perfiles. No se
envía ese archivo automáticamente al dispositivo: la EEPROM del Mega es la
fuente de verdad, y sus valores se recuperan al obtener telemetría válida.
Una pérdida de comunicación no se oculta mostrando la copia como lectura
actual. Ninguno de los archivos restablece ARM ni contiene claves de pago. En ambos modos los signos
representan niveles de pines, no medición física de giro.

## Temperatura desde la Raspberry Pi 4 (dos buses 1-Wire)

El administrador de `--mega-admin` y `--mega-unificado` muestra dos DS18B20
en °C. Cada sonda dispone de un bus y un hilo de lectura independientes,
sin órdenes al Arduino ni acceso a hardware desde el sondeo HTTP.
Una lectura con CRC incorrecto, desconectada o caducada (6 s) queda sin valor.
La temperatura es informativa, no controla calentadores ni constituye una
alarma de seguridad. En la demo no se simulan temperaturas.

### Cableado

Con Raspberry Pi apagada y los actuadores desenergizados:

| DS18B20 | VCC | GND | DQ | Resistencia |
| --- | --- | --- | --- | --- |
| Sensor 1 | 3V3 | GND | IO4 (BCM4, pin físico 7) | 4,7 kΩ de IO4 a 3V3 |
| Sensor 2 | 3V3 | GND | IO17 (BCM17, pin físico 11) | 4,7 kΩ de IO17 a 3V3 |

Comparte alimentación y tierra, pero no unas las dos líneas DQ. Cada bus
requiere su propia resistencia de pull-up (si el módulo no la incorpora).
Verifica los datos del sensor, los pines disponibles y no conectes 5 V a los
GPIO. Los LED del adaptador HCDC HD040 pueden afectar a las señales; si las
lecturas no son fiables, prueba los GPIO directamente sin esa extensión.

### Configuración del sistema operativo

Edita `sudo nano /boot/firmware/config.txt` (en instalaciones antiguas,
`sudo nano /boot/config.txt`). En la sección `[all]`, configura únicamente
estas dos instancias de 1-Wire; sustituye cualquier línea previa
`dtoverlay=w1-gpio` o activación duplicada como `dtparam=onewire=on`:

```
dtoverlay=w1-gpio,gpiopin=4
dtoverlay=w1-gpio,gpiopin=17
```

Guarda y reinicia con `sudo reboot`, manteniendo la máquina desenergizada.
Comprueba los dos masters y los dos DS18B20:

```sh
ls -l /sys/bus/w1/devices/
cat /sys/bus/w1/devices/28-*/w1_slave
```

La respuesta debe contener CRC `YES` y un valor `t=` en milésimas de grado.
El número de `w1_bus_masterN` no garantiza qué GPIO corresponde a cada master.

### Identificación física (una vez, o al reemplazar una sonda)

Desde el proyecto y con el ambiente virtual activo:

```sh
python -m dosificadora.temperatura --listar
```

Identifica qué ROM corresponde a IO4 y cuál a IO17 calentando suavemente
una sonda con la mano y repitiendo la consulta. Si no es concluyente, identifica
las ROM con una sonda conectada a la vez, apagando la Raspberry antes de
cambiar el cableado. Con ambas conectadas, guarda las ROM reales en este orden
(los números siguientes son solo ejemplos):

```sh
python -m dosificadora.temperatura --asignar 28-000000000001 28-000000000002
```

El primer identificador corresponde a IO4 y el segundo a IO17. La utilidad
comprueba que sean dos sondas detectadas en masters distintos y guarda la
asignación en `~/.config/ukumari/temperatura.json` (o en XDG_CONFIG_HOME).
El programa no deduce automáticamente el GPIO por el ID de master: conserva
las etiquetas físicas establecidas. Si se intercambian los cables o se
reemplaza un sensor, repite la identificación. Las variables de entorno
`UKUMARI_TEMP_SENSOR_1` y `UKUMARI_TEMP_SENSOR_2`, si se definieron, siguen
teniendo prioridad; elimínalas con `unset` si deben usarse los IDs guardados.

Comprueba las dos temperaturas sin iniciar el administrador:

```sh
python -m dosificadora.temperatura
```

Después inicia el modo administrador habitual. Las tarjetas Sensor 1 · IO4
y Sensor 2 · IO17 conservan su identidad aunque se desconecte una sonda.
Si ambos sensores quedan por error en el mismo bus, se informa del problema.
No se requieren cambios en el firmware del Arduino Mega.

## Recorrido del cliente

1. Bienvenida y selección de Chocolate, Vainilla o Fresa. Todos se preparan con agua; no hay selección de líquido.
2. Resumen y QR de pago: confirmación de prueba.
3. Colocación del vaso. El botón de simulación de detección inicia el ciclo sin pasos de puerta.
4. Preparación animada: RUN 4 (chocolate), RUN 3 (vainilla) o RUN 2 (fresa) al PuertoArduinoVirtual. El servidor procesa los mensajes incluso si se recarga la página.
5. Llegada a la estación 1 y fin del proceso. Al simular la retirada del vaso, HOME devuelve el carro a la estación 5 y a la bienvenida.
6. Simular la pérdida del vaso durante la preparación envía STOP y permite reiniciar. No es una función de seguridad validada para el equipo físico.

Se conservan los precios de estación: 4 = $3.50, 3 = $4.00 y 2 = $4.50. Fresa usa la estación 2 y el nuevo recurso gráfico strawberry.webp. Las imágenes son ilustrativas, no representan una formulación verificada.

## Alcance y límites

- La bomba y el carro se simulan con el protocolo existente. La detección de vaso es un estado virtual independiente de los sensores de posición del carro.
- La etapa de polvo se basa en la pausa de 3 segundos del carro en la estación del sabor. No ejecuta todavía un control gravimétrico real. El firmware integrado tiene perfiles independientes para los tres sabores, pero la compra web sigue siendo virtual.
- El progreso porcentual es orientativo; la finalización y la posición dependen de los eventos del simulador, no del porcentaje.
- El pedido y el estado están en memoria de un solo servidor para una sola máquina. Si cierras el servidor, se reinician. La demo no admite cobros reales ni utiliza credenciales.
- Diseño adaptable a pantalla táctil, con objetivo 800 × 480 horizontal y versión vertical para móvil. La interfaz fue aprobada en la revisión del prototipo local; queda pendiente la validación en la Raspberry Pi y la pantalla física.
- Para una futura integración, sustituir las entradas simuladas por lecturas reales, integrar la dosificación de los tres sabores, validar los interbloqueos de hardware e implementar confirmación segura de Stripe en servidor. No basta conectar el Arduino al prototipo.

## Organización de los archivos

```text
dosificadora/
    interfaz.py            Selección --web o Tkinter (comando anterior)
    interfaz_tk.py         Panel anterior intacto
    arduino_virtual.py     Simulador original intacto
    web/
        ciclo.py           Máquina de estados y gestión del Arduino virtual
        servidor.py        API HTTP y archivos estáticos
        static/
            index.html     Pantalla cliente
            app.js         Flujo interactivo y animaciones
            estilo.css     Diseño verde oscuro y dorado adaptable
            pago.html      Confirmación de pago de prueba
            pago.js        Control de confirmación
            qr.js          Generación local del QR
            LICENSE-QR.txt Avisos de licencia
            assets/        Imágenes del material de referencia
tests/test_web.py           Pruebas del nuevo flujo de cliente
tests/test_admin_touch.py   Pruebas opcionales del panel táctil (Playwright + Chromium)
tests/test_admin_touch_js.cjs  Pruebas deterministas del JavaScript (Node.js)
firmware/                   Firmwares anteriores, sin cambios
```

## Pruebas

```cmd
python -m unittest discover -s tests -v
```

Resultado en el entorno de desarrollo: 44 pruebas aprobadas (38 anteriores y 6 nuevas). Se verificaron las rutas HTTP y la generación de matriz QR mediante Node.js, que se usó solo para validar el script y no es necesario al ejecutar la aplicación. El prototipo fue revisado por el equipo antes de incorporarlo al repositorio.

### Pruebas del administrador táctil

Además de las pruebas Python habituales, si Playwright y Chromium están disponibles se pueden ejecutar las pruebas de navegador en el servidor virtual:

```sh
python -m unittest discover -s tests -p test_admin_touch.py -v
```

Estas pruebas no conectan hardware, no realizan pagos y verifican el teclado, las confirmaciones no bloqueantes y el cierre por pérdida real de sondeo. Se omiten automáticamente cuando no está disponible Playwright o Chromium. Las comprobaciones físicas siguen siendo independientes.

Sin navegador también se puede probar la lógica JavaScript (requiere Node.js, sin dependencias npm):

```sh
node tests/test_admin_touch_js.cjs
```

Esta prueba usa un DOM simulado y verifica el sondeo durante la confirmación, los teclados, la cancelación, STOP y la invalidación de sesión; no sustituye las pruebas visuales o táctiles en Chromium.
