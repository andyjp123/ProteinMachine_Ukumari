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

Selecciona un sabor y con/sin leche, pulsa Continuar al pago. El QR lleva a una página de confirmación de demostración. Puedes pulsar **Abrir enlace de prueba** o **Simular pago confirmado**. No se abre Stripe, ni se solicitan datos de tarjeta ni se cobra. La pantalla de la máquina se actualiza al confirmar el pago.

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

- Los cinco IR muestran estación y nivel lógico; también se visualizan puertas, presencia derivada del peso y estado del HX711.
- El pesaje incluye ADC bruto, masa instantánea, promedio y gráfico de 30 segundos. Se puede introducir el factor calibrado y tarar la plataforma vacía.
- El transporte y los agitadores muestran PWM y sentido lógico; la bomba muestra el estado comandado del relé; el último tornillo muestra pulsos, objetivo, vueltas estimadas y frecuencia configurada. No se mide físicamente el giro, las rpm reales o el caudal.
- ARM explícito, movimiento hacia estaciones 1/5, PWM de transporte, bomba durante el tiempo del firmware, prueba de agitador (máx. 10 s), prueba de eje X/Y/Z (máx. 30 s según frecuencia) y STOP global. En la demo pueden conmutarse sensores simulados.
- En el modo real, primero actualiza el sketch integrado, cierra otras aplicaciones que usen el puerto serie y ejecuta `python -m dosificadora --web --mega-admin COM5` (Linux: sustituye por el puerto correspondiente). Define un PIN distinto del de demo; solo se permite acceso local. La web cliente, Stripe y la interfaz Tkinter no se conectan al firmware real por esta vía.
- El nuevo firmware sigue bloqueado por defecto para diagnóstico. Las puertas aún no cableadas impiden ARM. No puentear entradas ni anular protecciones. El paro físico y la validación del hardware siguen pendientes.
- Al salir, ocultar la pestaña o perder la sesión (3 s sin sondeo), se solicita STOP y se deja de enviar PING; el Mega mantiene su watchdog serial. Si se pierde la telemetría, los valores se muestran como no disponibles.

## Recorrido del cliente

1. Bienvenida y selección de Chocolate o Vainilla.
2. Elección con leche o sin leche.
3. Resumen y QR de pago: confirmación de prueba.
4. Apertura de puerta, colocación del vaso, detección y cierre de puerta. Las entradas de sensor se simulan mediante botones claramente etiquetados.
5. Preparación animada. Se envía RUN 4 (chocolate) o RUN 3 (vainilla) al mismo PuertoArduinoVirtual de la interfaz antigua. El servidor procesa los mensajes del simulador durante todo el ciclo, aunque se recargue la página.
6. Llegada a la estación 1 y fin del proceso. Abre la puerta virtual, retira el vaso y cierra la puerta. Solo entonces se envía HOME para regresar a la estación 5 y se vuelve a la bienvenida.
7. Si se abre la puerta durante la preparación, la máquina virtual recibe STOP, entra en fallo y permite reiniciar la demo. No es una función de seguridad validada para equipos físicos.

Los importes conservan los precios de estación existentes: estación 4 = $3.50, estación 3 = $4.00. El mapeo de sabores y la ausencia de recargo por leche son provisionales, sujetos a confirmación del equipo. Las imágenes de los productos y el oso son recortes de la referencia gráfica que compartiste; no representan una formulación o valores nutricionales verificados.

## Alcance y límites

- La bomba y el carro se simulan con el protocolo existente. Los sensores de vaso y puertas son estados virtuales independientes de los sensores de posición del carro.
- La etapa de polvo se basa en la pausa de 3 segundos del carro en la estación del sabor. No ejecuta todavía un control gravimétrico real. No se ha combinado el código Arduino de los dos subsistemas.
- La selección de leche se registra; el suministro de leche es visual/simulado. No existe en esta entrega control físico de leche.
- El progreso porcentual es orientativo; la finalización y la posición dependen de los eventos del simulador, no del porcentaje.
- El pedido y el estado están en memoria de un solo servidor para una sola máquina. Si cierras el servidor, se reinician. La demo no admite cobros reales ni utiliza credenciales.
- Diseño adaptable a pantalla táctil, con objetivo 800 × 480 horizontal y versión vertical para móvil. La interfaz fue aprobada en la revisión del prototipo local; queda pendiente la validación en la Raspberry Pi y la pantalla física.
- Para una futura integración, sustituir las entradas simuladas por lecturas reales, integrar dosificación y leche, validar los interbloqueos de hardware e implementar confirmación segura de Stripe en servidor. No basta conectar el Arduino al prototipo.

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
firmware/                   Firmwares anteriores, sin cambios
```

## Pruebas

```cmd
python -m unittest discover -s tests -v
```

Resultado en el entorno de desarrollo: 44 pruebas aprobadas (38 anteriores y 6 nuevas). Se verificaron las rutas HTTP y la generación de matriz QR mediante Node.js, que se usó solo para validar el script y no es necesario al ejecutar la aplicación. El prototipo fue revisado por el equipo antes de incorporarlo al repositorio.
