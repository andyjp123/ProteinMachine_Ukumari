"""Orquestación web de ventas + Stripe QR sobre UkumariMega V2 (comparte MegaAdmin)."""
from math import isfinite
from threading import RLock
from time import monotonic
from uuid import uuid4

from ..pagos import EstadoPago, OperacionPago, PRODUCTOS
from .admin import VERSION
from .ciclo import AccionInvalida, DURACIONES, ETAPAS, SABORES

ETAPA_WEB = {
    1: "liquido",
    2: "hacia_polvo",
    3: "polvo",
    4: "hacia_entrega",
    5: "entrega",
    6: "entrega",
}
PASOS_HEARTBEAT = ("armando", "preparando", "recoger", "retorno")


# Coordina una compra física mediante el mismo enlace serie del administrador.
class CicloMega:
    def __init__(self, mega, checkout, *, stripe_modo="prueba", reloj=monotonic):
        self._lock = RLock()
        self._mega = mega
        self._checkout = checkout
        self._reloj = reloj
        self.usar_stripe = True
        self.stripe_modo = stripe_modo
        self.modo_fisico = True

        self._orig_recibir = mega.t.recibir
        mega.t.recibir = self._al_recibir

        self.perfiles = {}
        self._ultimo_error = ""
        self._pago = None
        self._pagos_cerrando = []

        self.paso = "inicio"
        self.pedido = None
        self.etapa = None
        self.inicio_etapa = reloj()
        self.error = ""
        self.aviso = ""
        self.aviso_seq = 0
        self.qr_url = ""
        self.pago_estado = ""

        self._accion_tras_arm = ""
        self._arm_inicio = 0.0
        self._run_inicio = 0.0
        self._home_inicio = 0.0
        self._vio_actividad = False
        self._esperando_home = False

    # Conservar los perfiles de las estaciones y delegar la telemetría habitual.
    def _al_recibir(self, linea):
        if linea.startswith("PROFILE "):
            partes = linea.split()
            if len(partes) == 4:
                try:
                    est, modo, obj = int(partes[1]), int(partes[2]), float(partes[3])
                    if est in (2, 3, 4) and 0 <= modo <= 10 and isfinite(obj):
                        self.perfiles[est] = {"modo": modo, "objetivo": obj, "t": self._reloj()}
                except ValueError:
                    pass
        elif linea.startswith("ERROR:"):
            self._ultimo_error = linea
        elif linea == "READY " + VERSION:
            self.perfiles.clear()
            self._ultimo_error = ""
        return self._orig_recibir(linea)

    # Mantener el enlace activo durante las fases que requieren control del Mega.
    def necesita_heartbeat(self):
        return self.paso in PASOS_HEARTBEAT

    # Incrementar la secuencia para que el cliente reconozca avisos nuevos.
    def _notificar(self, mensaje):
        self.aviso = mensaje
        self.aviso_seq += 1

    # Registrar el instante de entrada solo al cambiar de etapa.
    def _etapa(self, nombre):
        if self.etapa != nombre:
            self.etapa = nombre
            self.inicio_etapa = self._reloj()

    # Verificar que el perfil recibido sea reciente y esté configurado.
    def _perfil_listo(self, estacion):
        p = self.perfiles.get(estacion)
        return bool(p and self._reloj() - p["t"] < 3.0 and p["modo"] != 0)

    # Revocar la autorización de movimiento; solicitar STOP cuando corresponde.
    def _desarmar(self, enviar_stop=True):
        self._mega.autorizado = False
        self._mega.arm_pendiente = False
        if enviar_stop and not self._mega.fallo:
            try:
                self._mega.enviar("STOP")
            except (AccionInvalida, OSError, ValueError):
                pass

    # Centralizar el tratamiento de fallos del pedido.
    def _detener(self, mensaje, enviar_stop=True):
        self._desarmar(enviar_stop=enviar_stop)
        self.paso = "error"
        self.error = mensaje
        self._accion_tras_arm = ""
        self._esperando_home = False

    # Restablecer los datos del pedido sin crear otro cobro.
    def _limpiar(self):
        self.paso = "inicio"
        self.pedido = None
        self.etapa = None
        self.error = ""
        self.qr_url = ""
        self.pago_estado = ""
        self._accion_tras_arm = ""
        self._vio_actividad = False
        self._esperando_home = False

    # Gestionar el cierre de una sesión de pago cancelada.
    def _cancelar_pago_activo(self):
        if self._pago is not None:
            op = self._pago
            self._pago = None
            op.cancelar()
            self._pagos_cerrando.append(op)

    # Comprobar telemetría y condiciones antes de autorizar operaciones.
    def _requisitos(self, d, sabor=None, *, exigir_vaso=False, exigir_reposo=True):
        if self._mega.fallo:
            return ["Conexión serial perdida. Revisa el cable USB y reinicia el servidor."]
        if self._mega.reset:
            return ["El Mega se reinició. Verifica la máquina y reinicia el servidor."]
        if not d["conectado"]:
            return ["Esperando telemetría completa del UkumariMega V2."]
        faltan = []
        if not d["act"]["verificado"]:
            faltan.append(
                "Verificaciones pendientes en firmware "
                "(UKUMARI_PINOUT_VERIFICADO y UKUMARI_PROTECCION_FIJA_VERIFICADA en Pines.h)."
            )
        if sum(d["ir"]) > 1:
            faltan.append("Conflicto de sensores IR (más de un sensor activo).")
        if not d["peso"]["calibrado"]:
            faltan.append("Celda HX711 sin calibrar (DOSIF CAL desde /admin).")
        elif not d["estado"]["tara"]:
            faltan.append("Celda HX711 sin tara en vacío (DOSIF TARE EMPTY desde /admin).")
        if not d["seguridad"]["hx"]:
            faltan.append("Sin lectura válida/fresca del HX711.")
        if exigir_reposo and (d["estado"]["etapa"] != 0 or d["estado"]["banco"] or d["estado"]["dosis"]):
            faltan.append("El Mega no está en reposo (IDLE).")
        if exigir_reposo and not d["ir"][4]:
            faltan.append("El carro no está en la estación 5.")
        if sabor in SABORES:
            est = SABORES[sabor]["estacion"]
            if not self._perfil_listo(est):
                faltan.append(f"Perfil de {SABORES[sabor]['nombre']} (est. {est}) sin calibrar en RAM.")
        if exigir_vaso and not d["seguridad"]["vaso"]:
            faltan.append("Coloca el vaso sobre el carro (no detectado por HX711).")
        return faltan

    # Consultar el estado de Checkout y avanzar según la respuesta.
    def _revisar_pago(self):
        pendientes = []
        for op in self._pagos_cerrando:
            fin = False
            while not op.mensajes.empty():
                tipo, carga = op.mensajes.get_nowait()
                if tipo == "fin":
                    fin = True
                    sesion_id, estado = carga[0], carga[1]
                    if estado in (EstadoPago.PAGADO, EstadoPago.INCIERTO):
                        print(f"[STRIPE] Atención: sesión cancelada {sesion_id} terminó en {estado.value}", flush=True)
            if not fin:
                pendientes.append(op)
        self._pagos_cerrando = pendientes

        op = self._pago
        if op is None:
            return
        while not op.mensajes.empty():
            tipo, carga = op.mensajes.get_nowait()
            if tipo == "qr":
                if self.paso == "pago":
                    self.qr_url = str(carga)
                    self.pago_estado = "pendiente"
            elif tipo == "fin":
                self._pago = None
                sesion_id, estado = carga[0], carga[1]
                detalle = carga[2] if len(carga) > 2 else ""
                if self.paso != "pago":
                    if estado in (EstadoPago.PAGADO, EstadoPago.INCIERTO):
                        print(f"[STRIPE] Atención: sesión {sesion_id} terminó en {estado.value} fuera de pago", flush=True)
                    return
                if estado is EstadoPago.PAGADO:
                    self.pedido["pagado"] = True
                    self.pedido["sesion_id"] = sesion_id
                    self.paso = "vaso"
                    self.qr_url = ""
                    self.pago_estado = "pagado"
                    print(f"[STRIPE] Pago confirmado ({sesion_id})", flush=True)
                elif estado is EstadoPago.CERRADO:
                    self._limpiar()
                    self._notificar("El código de pago venció. Vuelve a elegir tu batido.")
                    print(f"[STRIPE] Sesión expirada/cerrada ({sesion_id})", flush=True)
                elif estado is EstadoPago.INCIERTO:
                    self.paso = "error"
                    self.qr_url = ""
                    self.pago_estado = "incierto"
                    self.error = f"No se pudo confirmar el pago ({sesion_id}). Revisa Stripe antes de reiniciar."
                    print(f"[STRIPE] Estado incierto ({sesion_id})", flush=True)
                else:
                    self.paso = "error"
                    self.qr_url = ""
                    self.pago_estado = "error"
                    self.error = "No se pudo crear el cobro en Stripe." + (
                        f" {detalle}" if detalle else " Revisa internet y la clave."
                    )
                    print(f"[STRIPE] Error al crear sesión: {detalle}", flush=True)

    # Enviar la orden pendiente cuando llega la confirmación de armado.
    def _despachar_tras_arm(self, d):
        if self._accion_tras_arm == "run":
            faltan = self._requisitos(d, self.pedido["sabor"], exigir_vaso=True)
            if faltan:
                self._detener("No se inició RUN: " + " ".join(faltan))
                return
            cmd = f"RUN {self.pedido['estacion']}"
            try:
                self._mega.enviar(cmd)
            except (AccionInvalida, OSError, ValueError) as err:
                self._detener(f"No se pudo enviar {cmd}: {err}", enviar_stop=False)
                return
            print(f"[MEGA] > {cmd}", flush=True)
            self._accion_tras_arm = ""
            self._run_inicio = self._reloj()
            self._vio_actividad = False
            self._ultimo_error = ""
            self.paso = "preparando"
            self._etapa("liquido")
        elif self._accion_tras_arm == "home":
            if (
                not d["conectado"]
                or not d["act"]["verificado"]
                or sum(d["ir"]) > 1
                or d["seguridad"]["vaso"]
                or d["estado"]["etapa"] != 0
            ):
                self._detener("No se inició HOME: verifica protecciones, sensores IR y retira el vaso.")
                return
            try:
                self._mega.enviar("HOME")
            except (AccionInvalida, OSError, ValueError) as err:
                self._detener(f"No se pudo enviar HOME: {err}", enviar_stop=False)
                return
            print("[MEGA] > HOME", flush=True)
            self._accion_tras_arm = ""
            self._esperando_home = False
            self._home_inicio = self._reloj()
            self._ultimo_error = ""
            self.paso = "retorno"

    # Separar la solicitud de armado del comando de movimiento.
    def _iniciar_arm_o_accion(self, d, accion):
        self._accion_tras_arm = accion
        self._ultimo_error = ""
        if d["estado"]["armado"] and self._mega.autorizado:
            self._despachar_tras_arm(d)
            return
        try:
            self._mega.enviar("ARM")
        except (AccionInvalida, OSError, ValueError) as err:
            self._detener(f"No se pudo enviar ARM: {err}", enviar_stop=False)
            return
        self._mega.arm_pendiente = True
        self._arm_inicio = self._reloj()
        self.paso = "armando"

    # Avanzar la máquina de estados a partir de telemetría, plazos y eventos.
    def _actualizar(self):
        self._revisar_pago()
        if self.paso not in PASOS_HEARTBEAT:
            return
        d = self._mega.estado()
        if self._mega.fallo or self._mega.reset or not d["conectado"]:
            self._detener(
                "Se perdió la conexión o se reinició el Mega durante el ciclo.",
                enviar_stop=not self._mega.fallo,
            )
            return
        etapa = d["estado"]["etapa"]
        if self.paso == "armando":
            if self._mega.autorizado and d["estado"]["armado"]:
                self._despachar_tras_arm(d)
            elif not self._mega.arm_pendiente:
                self._detener(self._ultimo_error or "El Mega rechazó ARM.", enviar_stop=True)
            elif self._reloj() - self._arm_inicio > 3.0:
                self._detener(self._ultimo_error or "Tiempo agotado esperando ARM OK.", enviar_stop=True)
        elif self.paso == "preparando":
            if etapa in (1, 2, 3, 4):
                self._vio_actividad = True
                self._etapa(ETAPA_WEB[etapa])
            elif etapa == 5:
                self._vio_actividad = True
                self.paso = "recoger"
                self._etapa("entrega")
                self._esperando_home = False
            elif etapa == 6:
                self._vio_actividad = True
                self.paso = "retorno"
                self._etapa("entrega")
            elif etapa == 10:
                self._detener(self._ultimo_error or "El Mega reportó FALLO durante la preparación.")
            elif etapa == 0:
                if self._vio_actividad:
                    self._detener(self._ultimo_error or "El ciclo se detuvo en el Mega.")
                elif self._reloj() - self._run_inicio > 3.0:
                    self._detener(self._ultimo_error or "El Mega no inició la orden RUN.")
        elif self.paso == "recoger":
            if etapa == 6:
                self._esperando_home = False
                self.paso = "retorno"
            elif etapa == 10:
                self._detener(self._ultimo_error or "El Mega reportó FALLO en recolección.")
            elif etapa == 0:
                if d["ir"][4]:
                    self._desarmar(enviar_stop=True)
                    self._limpiar()
                else:
                    self._esperando_home = True
        elif self.paso == "retorno":
            if etapa == 10:
                self._detener(self._ultimo_error or "El Mega reportó FALLO durante el retorno.")
            elif etapa == 0:
                if d["ir"][4]:
                    self._desarmar(enviar_stop=True)
                    self._limpiar()
                elif self._reloj() - self._home_inicio > 3.0:
                    self._detener(self._ultimo_error or "El carro no llegó a la estación 5.")

    # Actualizar el ciclo desde el bucle de sondeo del servidor.
    def tick(self):
        with self._lock:
            self._actualizar()

    # Entregar la URL únicamente para el token del pedido activo.
    def qr_url_para(self, token):
        with self._lock:
            self._actualizar()
            if self.paso == "pago" and self.pedido and token == self.pedido["token"] and self.qr_url:
                return self.qr_url
            return None

    # Validar y aplicar las acciones enviadas por la interfaz de usuario.
    def ejecutar(self, accion, datos):
        with self._lock:
            self._actualizar()
            d = self._mega.estado()
            if accion == "pedido":
                if self.paso != "inicio":
                    raise AccionInvalida("Ya existe un pedido en curso.")
                sabor = datos.get("sabor")
                if not isinstance(sabor, str) or sabor not in SABORES:
                    raise AccionInvalida("Selecciona uno de los tres sabores.")
                if "leche" in datos:
                    raise AccionInvalida("La bebida se prepara exclusivamente con agua.")
                faltan = self._requisitos(d, sabor)
                if faltan:
                    raise AccionInvalida(faltan[0])
                self.pedido = dict(SABORES[sabor], sabor=sabor, base="agua", token=uuid4().hex, pagado=False)
                self.paso = "pago"
                self.qr_url = ""
                self.pago_estado = "creando"
                producto = PRODUCTOS[self.pedido["estacion"]]
                op = OperacionPago(self._checkout, producto)
                self._pago = op
                op.iniciar()
            elif accion == "cancelar":
                if self.paso != "pago":
                    raise AccionInvalida("Solo se puede cancelar antes de confirmar el pago.")
                self._cancelar_pago_activo()
                self._limpiar()
            elif accion == "iniciar_mega":
                if self.paso != "vaso" or not self.pedido or not self.pedido["pagado"]:
                    raise AccionInvalida("Primero confirma el pago.")
                faltan = self._requisitos(d, self.pedido["sabor"], exigir_vaso=True)
                if faltan:
                    raise AccionInvalida(faltan[0])
                self._iniciar_arm_o_accion(d, "run")
            elif accion == "home_mega":
                if self.paso != "recoger" or not self._esperando_home:
                    raise AccionInvalida("HOME manual solo está disponible al finalizar la recolección.")
                if not d["conectado"] or not d["act"]["verificado"] or sum(d["ir"]) > 1:
                    raise AccionInvalida("Verifica la telemetría, las protecciones fijas y los sensores IR.")
                if d["seguridad"]["vaso"]:
                    raise AccionInvalida("Retira el vaso antes de enviar HOME.")
                self._iniciar_arm_o_accion(d, "home")
            elif accion == "cerrar_pedido":
                if self.paso != "recoger" or not self._esperando_home:
                    raise AccionInvalida("El pedido todavía no termina.")
                self._desarmar(enviar_stop=True)
                self._limpiar()
            elif accion == "stop":
                if self.paso not in ("vaso", "armando", "preparando", "recoger", "retorno"):
                    raise AccionInvalida("No hay ciclo activo para detener.")
                self._detener("Ciclo detenido manualmente (STOP).", enviar_stop=True)
            elif accion == "reiniciar":
                if self.paso != "error":
                    raise AccionInvalida("Solo está disponible tras una interrupción del ciclo.")
                self._desarmar(enviar_stop=True)
                self._limpiar()
            else:
                raise AccionInvalida("Acción no disponible en modo UkumariMega.")
            return self.estado()

    # Construir la vista serializable que consume la interfaz web.
    def estado(self):
        with self._lock:
            self._actualizar()
            d = self._mega.estado()
            ir = d["ir"] or []
            seg = d["seguridad"] or {}
            act = d["act"] or {}
            est = d["estado"] or {}
            peso = d["peso"] or {}
            estacion = next((i + 1 for i, v in enumerate(ir) if v == 1), None) if ir else None

            avance = 0
            if self.paso == "preparando" and self.etapa in ETAPAS:
                i = ETAPAS.index(self.etapa)
                transcurrido = max(0, self._reloj() - self.inicio_etapa)
                avance = round(100 * (sum(DURACIONES[:i]) + min(transcurrido, DURACIONES[i] * .95)) / sum(DURACIONES))
                avance = min(99, avance)
            elif self.paso in ("recoger", "retorno"):
                avance = 100

            faltan_base = self._requisitos(d)
            faltan_iniciar = (
                self._requisitos(d, self.pedido["sabor"], exigir_vaso=True)
                if self.paso == "vaso" and self.pedido
                else []
            )
            perfiles_listos = {str(e): self._perfil_listo(e) for e in (4, 3, 2)}
            return {
                "paso": self.paso,
                "pedido": dict(self.pedido) if self.pedido else None,
                "vaso": bool(seg.get("vaso")),
                "estacion": estacion,
                "etapa": self.etapa,
                "avance": avance,
                "error": self.error,
                "demo": False,
                "fisico": True,
                "mega": True,
                "mega_etapa": est.get("etapa"),
                "mega_armado": bool(est.get("armado")),
                "mega_verificado": bool(act.get("verificado")),
                "mega_ir_conflicto": len(ir) == 5 and sum(ir) > 1,
                "mega_calibrado": bool(peso.get("calibrado")),
                "mega_tara": bool(est.get("tara")),
                "mega_seguridad": seg,
                "mega_masa": d["masa"],
                "mega_perfiles": perfiles_listos,
                "mega_faltan": faltan_base,
                "mega_iniciar_faltan": faltan_iniciar,
                "mega_esperando_home": self._esperando_home,
                "mega_reset": bool(self._mega.reset),
                "stripe": True,
                "stripe_modo": self.stripe_modo,
                "conectado": bool(d["conectado"] and not self._mega.fallo and not self._mega.reset),
                "conexion_estado": (
                    "Reiniciado" if self._mega.reset else ("Error serial" if self._mega.fallo else "Conectando")
                ),
                "bomba_activa": bool(act.get("bomba")),
                "pago_estado": self.pago_estado,
                "qr_listo": bool(self.qr_url),
                "aviso": self.aviso,
                "aviso_seq": self.aviso_seq,
                "sabores": SABORES,
            }

    # Finalizar la coordinación del ciclo y restituir el receptor serie.
    def cerrar(self):
        with self._lock:
            self._cancelar_pago_activo()
