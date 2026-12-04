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

El cobro está desactivado al abrir el panel. En **Admin**, activa **Cobro QR Stripe** para exigir pago antes de preparar el batido. Los precios de las estaciones 4, 3 y 2 son USD 3.50, 4.00 y 4.50, respectivamente.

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
