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
- En la demo: ARM explícito, movimiento hacia estaciones 1/5, PWM de transporte, bomba, prueba de agitador (máx. 10 s), prueba de eje X/Y/Z (máx. 30 s) y STOP global. En el Mega real se permite solo diagnóstico y calibración/configuración sin energizar hasta validar pinout, guardas fijas y paro físico independiente; ambos indicadores del firmware V2 están en 0 por defecto. Tras una validación física por el equipo responsable, el banco exige ARM explícito.
- En el modo real, primero actualiza el sketch integrado, cierra otras aplicaciones que usen el puerto serie y ejecuta `python -m dosificadora --web --mega-admin COM5` (Linux: sustituye por el puerto correspondiente). Define un PIN distinto del de demo; solo se permite acceso local. La web cliente, Stripe y la interfaz Tkinter no se conectan al firmware real por esta vía.
- El nuevo firmware sigue bloqueado por defecto para diagnóstico. Al no instalar sensores de puerta, la activación física queda pendiente de la protección de acceso alternativa. D42/D48 ya no se configuran ni se leen. El paro físico independiente y las guardas fijas deben comprobarse antes de habilitar cualquier movimiento; su validación sigue pendiente. La mera confirmación de que se instalarán no habilita el banco.
- Al salir, ocultar la pestaña o perder la sesión (3 s sin sondeo), se solicita STOP y se deja de enviar PING; el Mega mantiene su watchdog serial. Si se pierde la telemetría, los valores se muestran como no disponibles.

### Uso con pantalla táctil (Raspberry Pi)

- **Acceso:** el teclado numérico incorporado permite introducir un PIN numérico, borrarlo con C o corregir el último carácter con ⌫. El campo sigue ocultando el código y admite también el teclado físico para PIN alfanuméricos. No cambia el PIN ni se guarda en el navegador.
- **Parámetros:** toca cualquier campo numérico de pesaje o pruebas para abrir el teclado compartido. Admite decimales donde el campo los permita y signo negativo para el factor HX711. Aceptar actualiza únicamente el campo, no envía órdenes. Cancelar conserva el valor anterior.
- **Calibración, tara y ARM:** las tres confirmaciones se muestran dentro de la página. No bloquean el sondeo de 400 ms: puedes leerlas y responder sin que expire la sesión por una ventana emergente. Cancelar no envía ninguna orden.
- **Parar todo:** el botón de cabecera permanece accesible sobre las ventanas y descarta cualquier confirmación o edición pendiente. Si se pierde la sesión o la conexión, las ventanas se cierran. Se conserva el límite de 3 s sin sondeo, el envío de STOP y el watchdog; no constituye un paro de emergencia físico.
- La pantalla está adaptada al formato horizontal de 800 × 480 y a pantallas estrechas, sin depender del teclado virtual del sistema operativo. Para arrancar el servidor sin escribir un nuevo PIN en la terminal, configura localmente `UKUMARI_ADMIN_PIN` antes del inicio; el modo real sigue exigiendo un PIN distinto de 123 de al menos cuatro caracteres.
- El HX711 del montaje actual utiliza DT D38 y SCK D40. La rotulación del administrador refleja estos pines.


## Temperatura desde la Raspberry Pi 4 (1-Wire)

El administrador de `--mega-admin` y `--mega-unificado` muestra dos lecturas
DS18B20 en °C, independientes del Mega. No hay control térmico, alarmas de
seguridad ni valores ficticios: la demo muestra los sensores como deshabilitados.
El módulo `dosificadora/temperatura.py` consulta `/sys/bus/w1/devices/28-*/w1_slave`
en un hilo propio; nunca accede al hardware desde el sondeo HTTP del administrador
ni desde el bucle de control de actuadores. La lectura se realiza sucesivamente
para cada sensor, con una pausa de 0,5 s entre ciclos (el tiempo de conversión
depende de la resolución del DS18B20). Una trama con CRC incorrecto, un sensor
ausente o una lectura sin actualizar en 6 s se muestra sin valor.

### Cableado y habilitación de 1-Wire

Con Raspberry Pi apagada, si son DS18B20 de tres cables, conecta VCC a 3V3,
GND a GND y DQ de ambos sensores al GPIO BCM4 (pin físico 7). En la placa
HCDC HD040 de borneras corresponde a IO4. Utiliza una resistencia de 4,7 kΩ
entre DQ y 3V3, compartida por los sensores si el bus no incluye ya una
resistencia. Verifica las etiquetas/pinout de tus sensores y que GPIO4 esté libre.
No conectes ninguna señal de 5 V a un GPIO. Los LED de la placa pueden afectar
al bus; comprueba la estabilidad física de las lecturas, y en caso de error
prueba un acceso directo al GPIO sin la extensión.

1. Ejecuta `sudo raspi-config`, selecciona **Interface Options → 1-Wire** y
   habilita la interfaz. Reinicia con `sudo reboot` (máquina desenergizada).
2. Comprueba que existan uno o dos directorios de sensores:

   ```sh
   ls /sys/bus/w1/devices/
   cat /sys/bus/w1/devices/28-*/w1_slave
   ```

   Espera CRC `YES` y un valor `t=` en milésimas de grado; por ejemplo
   `t=23125` corresponde a 23,125 °C. El prefijo `28-` identifica DS18B20.
3. Puedes verificar las temperaturas sin iniciar el servidor ni acceder al Mega:

   ```sh
   python -m dosificadora.temperatura
   ```

4. Inicia el administrador web del Mega de forma habitual y consulta
   la sección **Temperatura**, debajo de los sensores de posición.

La asignación automática toma las ROM detectadas en orden ascendente y conserva
el número de cada sensor durante la sesión. Para garantizar la identidad física
aunque falte uno al reiniciar, puedes fijar los identificadores antes de arrancar
el servidor (sustituye los siguientes ejemplos por las ROM reales):

```sh
export UKUMARI_TEMP_SENSOR_1=28-000000000001
export UKUMARI_TEMP_SENSOR_2=28-000000000002
python -m dosificadora --web --mega-admin /dev/ttyUSB0
```

Para identificar cada ROM, conecta los sensores de uno en uno, apagando la
Raspberry antes de cambiar las conexiones, y consulta el directorio 1-Wire.
Ajusta el puerto USB del Mega según corresponda. Sin identificadores explícitos,
si solo uno está conectado al iniciar, se asignará al primer hueco disponible;
no utilices esa numeración para distinguir ubicaciones físicas permanentes.
No se modifican los pines del Arduino ni se requiere recompilar su firmware.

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
