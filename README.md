# ProteinMachine_Ukumari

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

Abre [`firmware/arduino_control/arduino_control.ino`](firmware/arduino_control/arduino_control.ino) en Arduino IDE, selecciona la placa y el puerto de la banda y carga el sketch. Es el código de control de banda y bomba aportado por el equipo, adaptado al protocolo modular.

| Elemento | Pin Arduino |
|---|---|
| L298N IN1, IN2, ENA (PWM) | D9, D8, D10 |
| Relé bomba (activo en LOW) | D12 |
| IR estaciones 1 a 5 (activos en LOW) | D2, D3, D4, D5, D6 |

**Importante:** se conserva el pinout del compañero. Los pines D2, D5, D8 y D9 coinciden con señales del CNC Shield de las pruebas de dosificación. No cargar este firmware en un Mega con ese shield conectado sin resolver previamente las asignaciones y verificar el cableado. El firmware aún no controla el tornillo, los agitadores ni la celda de carga.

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

## Cobro QR con Stripe

El cobro está activado al abrir el panel con Arduino real y desactivado con Arduino virtual. En **Admin**, cambia **Cobro QR Stripe** para exigir o desactivar el pago antes de preparar el batido. Los precios de las estaciones 4, 3 y 2 son USD 3.50, 4.00 y 4.50, respectivamente.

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
| `conexion_serial.py`, `arduino_virtual.py` | Transporte serial y emulador del protocolo. |
| `carro.py`, `sistema_agua.py` | Comandos de movimiento, lecturas IR por estación y prueba de bomba. |
| `dosificacion.py`, `pesaje.py`, `recetas.py`, `sensores.py` | Módulos reservados para la integración de la dosificación y el pesaje. |

Para colaboración, coordinen los cambios en los contratos compartidos y ejecuten las pruebas antes de abrir un pull request.
