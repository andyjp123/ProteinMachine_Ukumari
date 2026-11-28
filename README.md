# ProteinMachine_Ukumari

Panel Tkinter de 800×480 para la dosificadora UKUMARI. Requiere Python 3.10 o posterior.

## Abrir el panel

```sh
python -m pip install -r requirements.txt
python -m dosificadora
```

En Raspberry Pi OS, instala Tkinter con `sudo apt install python3-tk` si falta y usa un entorno virtual para las dependencias de Python. En Windows puedes usar `py`. También puedes ejecutar directamente `dosificadora/__main__.py` desde el editor. El panel usa `logo.png` de tu carpeta de usuario si está disponible.

Entra en **Admin** con el PIN `123`, elige el puerto y pulsa **Conectar**. La comunicación usa 115200 baudios. Al conectar se envía `INVERT` y, si la conexión se pierde, se reintenta el puerto seleccionado. El Arduino ejecuta `RUN 4`, `RUN 3` o `RUN 2` con agua en la estación 5, entrega en la 1 y retorno configurable a la 5. **Probar Agua (6s)** envía `PUMP` una vez. Los seis segundos los controla Arduino.

## Probar con Arduino virtual

```sh
python -m dosificadora --arduino-virtual
python -m unittest discover -s tests -v
```

En **Admin**, conecta el puerto **Arduino virtual** y vuelve a Usuario para hacer un pedido. Este modo usa los mismos controles y comandos que el puerto físico. Emula los mensajes de las estaciones, los sensores IR, el agua y el retorno. Se basa en el protocolo de la interfaz. El firmware Arduino no está en el repositorio.

## Cobro QR con Stripe

El cobro está desactivado al abrir el panel. En **Admin**, activa **Cobro QR Stripe** para exigir pago antes de preparar el batido. Los precios de las estaciones 4, 3 y 2 son USD 3.50, 4.00 y 4.50, respectivamente. Configura estas variables en el entorno que inicia el panel:

| Variable | Valor |
|---|---|
| `UKUMARI_STRIPE_SECRET_KEY` | Clave de prueba de Stripe para validar el cobro. Con Arduino virtual solo se aceptan claves de prueba. |
| `UKUMARI_STRIPE_SUCCESS_URL` | URL HTTPS a la que Stripe envía al cliente después del pago. |
| `UKUMARI_STRIPE_CANCEL_URL` | URL HTTPS para la salida del cliente desde Checkout. |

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
