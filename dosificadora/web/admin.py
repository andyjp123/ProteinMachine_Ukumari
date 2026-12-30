"""Telemetría y pruebas acotadas del Mega. Nunca inicia pedidos ni cobra."""
from collections import deque
from copy import deepcopy
from hmac import compare_digest
from math import ceil, isfinite
from secrets import token_urlsafe
from time import monotonic

from .ciclo import AccionInvalida
from .experimentos import Experimentos, validar_experimento
from .configuracion import (
    CAMPOS, cargar_virtual, entero, guardar_virtual, motor_default,
    sentido_agitador, validar_motor, validar_patron,
    TIEMPO_TRAMO_DEFAULT, TIEMPO_TRAMO_MIN, TIEMPO_TRAMO_MAX,
    PERFIL_CAMPOS, DOSIS_CAMPOS, perfil_default, validar_dosis, validar_perfil,
    editar_perfil, copiar_motor_perfil, guardar_json,
)

VERSION = "UKUMARI_MEGA_V2_AGUA"
ACT = ("verificado", "bomba", "carro_pwm", "carro_dir", "ag_canal", "ag_pwm",
       "ag_dir", "eje_canal", "eje_activo", "eje_dir", "pasos", "objetivo", "spr", "pps")


# Acciones de persistencia/configuración: requieren reposo y STOP explícito.
CONFIGURAR = ("guardar_carro", "guardar_tramo", "guardar_motor", "guardar_perfil", "aplicar_perfil")
PATRONES = ("patron", "conjunto")
ENSAYOS_AGITADOR = ("agitador", *PATRONES)


def comandos(accion, d, id_exp=1):
    """Lista cerrada: no se transmite texto arbitrario recibido del navegador."""
    simples = {"armar": "ARM", "stop": "STOP", "inicio": "HOME", "avance": "FORWARD",
               "retorno": "REVERSE", "bomba": "PUMP", "tara": "DOSIF TARE EMPTY",
               "cero": "DOSIF XZERO"}
    if not isinstance(accion, str):
        raise AccionInvalida("Acción inválida.")
    if accion in simples:
        if accion == "tara" and d.get("confirmar") is not True:
            raise AccionInvalida("Confirma que el carro está vacío.")
        return [simples[accion]]
    if accion == "calibrar":
        f = d.get("factor")
        if type(f) not in (int, float) or not .01 <= abs(f) <= 1000000 or d.get("confirmar") is not True:
            raise AccionInvalida("Confirma un factor de calibración válido (magnitud 0.01–1000000).")
        return [f"DOSIF CAL {f:.6f}"]
    if accion == "velocidad":
        return [f"SPEED {entero(d, 'pwm', 1, 255)}"]
    if accion == "guardar_carro":
        pwm = entero(d, "pwm", 1, 255)
        invertir = entero(d, "invertir", 0, 1)
        if d.get("confirmar") is not True:
            raise AccionInvalida("Confirma el sentido del transporte.")
        return [f"CFG CAR {pwm} {invertir}"]
    if accion == "guardar_tramo":
        s = entero(d, "tiempo_tramo_s", TIEMPO_TRAMO_MIN, TIEMPO_TRAMO_MAX)
        if d.get("confirmar") is not True:
            raise AccionInvalida("Confirma el tiempo máximo entre sensores.")
        return [f"CFG TRAVEL {s}"]
    if accion in ("guardar_motor", *PATRONES):
        c = entero(d, "canal", 0, 2)
        motor = validar_patron(d) if accion == "patron" else validar_motor(d)
        if accion == "conjunto" and motor["retardo_ms"] * motor["pps"] >= motor["pasos"] * 1000:
            raise AccionInvalida("El retardo del agitador debe ser menor que la duración del tornillo.")
        if accion == "guardar_motor" and d.get("confirmar") is not True:
            raise AccionInvalida("Confirma el guardado de los parámetros.")
        prefijo = {"guardar_motor": "CFG MOTOR", "patron": "DOSIF TESTPAT",
                   "conjunto": "DOSIF TESTPAIR"}[accion]
        valores = " ".join(str(motor[k]) for k in CAMPOS)
        return [f"{prefijo} {4-c} {valores}"]
    if accion == "guardar_perfil":
        c = entero(d, "canal", 0, 2)
        p = validar_dosis(d)
        if d.get("confirmar") is not True:
            raise AccionInvalida("Confirma que los límites proceden de tu calibración física.")
        valores = " ".join(f"{p[k]:.6f}" if type(p[k]) is float else str(p[k])
                           for k in DOSIS_CAMPOS)
        return [f"CFG DOSE {4-c} {valores}"]
    if accion == "experimentar":
        c = entero(d, "canal", 0, 2)
        p = validar_experimento(d)
        valores = " ".join(f"{p[k]:.6f}" if type(p[k]) is float else str(p[k])
                           for k in PERFIL_CAMPOS)
        return [f"DOSIF EXP {id_exp} {4-c} {valores} {p['spr']}"]
    if accion == "probar_dosis":
        c = entero(d, "canal", 0, 2)
        if d.get("confirmar") is not True:
            raise AccionInvalida("Confirma el ensayo del perfil guardado.")
        return [f"DOSIF DOSE {4-c}"]
    if accion == "aplicar_perfil":
        c = entero(d, "canal", 0, 2)
        if d.get("confirmar") is not True:
            raise AccionInvalida("Confirma la revisión del perfil automático.")
        return [f"CFG APPLY {4-c}"]
    if accion in ("agitador", "tornillo"):
        c = entero(d, "canal", 0, 2)
        sentido = entero(d, "sentido", -1, 1)
        if sentido == 0:
            raise AccionInvalida("Elige un sentido de giro.")
        if accion == "agitador":
            pwm = entero(d, "pwm", 1, 255)
            ms = entero(d, "ms", 100, 10000)
            orden = f"DOSIF TESTDC {4-c} {pwm} {sentido} {ms} 200"
        else:
            pasos = entero(d, "pasos", 1, 100000)
            pps = entero(d, "pps", 1, 1000)
            spr = entero(d, "spr", 1, 10000)
            if pasos > 30 * pps:
                raise AccionInvalida("Limita cada prueba de tornillo a 30 segundos.")
            orden = f"DOSIF TESTSTEP {4-c} {sentido} {pasos} {pps} {spr}"
        return [orden]
    raise AccionInvalida("Acción no permitida.")


# Concentrar valores, marcas de tiempo y eventos recibidos por serie.
class Telemetria:
    def __init__(self, reloj=monotonic):
        self.reloj = reloj
        self.datos = {"ir": None, "seguridad": None, "masa": None, "estado": None, "act": None, "peso": None}
        self.datos.update(config=None, tramo=None, exp_cap=None, **{f"motor{i}": None for i in range(3)},
                          **{f"perfil{i}": None for i in range(3)},
                          **{f"dosis{i}": None for i in range(3)})
        self.tiempos = {}
        self.eventos = deque(maxlen=30)
        self.ready = False

    def evento(self, linea):
        self.eventos.append(str(linea)[:200])

    # Registrar tanto una muestra como el instante de su recepción.
    def guardar(self, grupo, valor):
        self.datos[grupo] = valor
        self.tiempos[grupo] = self.reloj()

    def recibir(self, linea):
        """Decodifica solo registros completos; descarta entradas no válidas."""
        try:
            if linea == "READY " + VERSION:
                self.ready = True
                # Un reinicio nunca muestra preferencias anteriores como confirmadas.
                for k in self.datos:
                    self.datos[k] = None
                self.tiempos.clear()
                self.evento(linea)
                return "ready"
            if linea == "EXP CAP 1":
                self.guardar("exp_cap", True)
            elif linea.startswith("EXP "):
                pass  # el registro separado procesa las muestras del banco
            elif linea.startswith("CONFIG:"):
                f, p, inv = linea.split(":")[1].split(",")
                factor, pwm, invertir = float(f), int(p), int(inv)
                if (isfinite(factor) and (factor == 0 or .01 <= abs(factor) <= 1000000)
                        and 1 <= pwm <= 255 and invertir in (0, 1)):
                    self.guardar("config", dict(factor=factor, pwm=pwm, invertir=invertir))
            elif linea.startswith("TRAVELCFG:"):
                segundos, valido = map(int, linea.split(":")[1].split(","))
                if TIEMPO_TRAMO_MIN <= segundos <= TIEMPO_TRAMO_MAX and valido in (0, 1):
                    self.guardar("tramo", dict(limite_s=segundos, valido=bool(valido)))
            elif linea.startswith("MOTORCFG:"):
                v = [int(x) for x in linea.split(":")[1].split(",")]
                if len(v) == 1 + len(CAMPOS) and v[0] in range(3):
                    self.guardar(f"motor{v[0]}", validar_motor(dict(zip(CAMPOS, v[1:]))))
            elif linea.startswith("DOSECFG:"):
                valores = linea.split(":", 1)[1].split(",")
                c = int(valores[0])
                if c in range(3) and len(valores) == 1 + len(PERFIL_CAMPOS):
                    p = {k: float(v) if k.endswith("_g") else int(v)
                         for k, v in zip(PERFIL_CAMPOS, valores[1:])}
                    self.guardar(f"dosis{c}", validar_perfil(p))
            elif linea.startswith("PROFILE "):
                partes = linea.split()
                if len(partes) == 4:
                    est, modo, objetivo = int(partes[1]), int(partes[2]), float(partes[3])
                    if est in (2, 3, 4) and modo in (0, 1, 2) and isfinite(objetivo):
                        self.guardar(f"perfil{4-est}", modo)
            elif linea.startswith(("SENS:", "SAFE:", "ACT:", "WEIGHT:")):
                tipo, resto = linea.split(":", 1)
                v = [int(x) for x in resto.split(",")]
                if tipo == "SENS" and len(v) == 5 and all(x in (0, 1) for x in v):
                    self.guardar("ir", v)
                elif tipo == "SAFE" and len(v) == 2 and all(x in (0, 1) for x in v):
                    self.guardar("seguridad", dict(zip(("vaso", "hx"), v)))
                elif tipo == "WEIGHT" and len(v) == 4 and all(v[i] in (0, 1) for i in (0, 2, 3)) and -8388608 <= v[1] <= 8388607:
                    self.guardar("peso", dict(zip(("raw_valido", "raw", "calibrado", "tarando"), v)))
                elif tipo == "ACT" and len(v) == len(ACT):
                    limites = [(0, 1), (0, 1), (0, 255), (-1, 1), (-1, 2), (0, 255), (-1, 1), (-1, 2),
                               (0, 1), (-1, 1), (0, 1000000), (0, 1000000), (1, 10000), (0, 1000)]
                    if all(a <= x <= b for x, (a, b) in zip(v, limites)):
                        self.guardar("act", dict(zip(ACT, v)))
            elif linea.startswith("STATE " + VERSION + " "):
                v = [int(x) for x in linea.split()[2:]]
                if len(v) == 5 and 0 <= v[0] <= 10 and all(x in (0, 1) for x in v[1:]):
                    self.guardar("estado", dict(zip(("etapa", "armado", "banco", "dosis", "tara"), v)))
            elif linea.startswith("DOSIF MASS "):
                v = [float(x) for x in linea.split()[3:5]]
                if len(v) == 2 and all(isfinite(x) for x in v):
                    self.guardar("masa", {"instantanea": v[0], "promedio": v[1]})
            elif not linea.startswith(("PROFILE ", "DOSIF XCOUNT ", "PONG")):
                self.evento(linea)
        except (ValueError, OverflowError):
            pass

    def estado(self):
        ahora = self.reloj()
        d = {k: deepcopy(v) if ahora - self.tiempos.get(k, -float("inf")) < 2 else None
             for k, v in self.datos.items()}
        if not d["seguridad"] or not d["seguridad"]["hx"]:
            d["masa"] = None
        d["conectado"] = self.ready and all(d[k] is not None for k in ("ir", "seguridad", "estado", "act", "peso"))
        config = d.pop("config")
        motores = [d.pop(f"motor{i}") for i in range(3)]
        perfiles = [d.pop(f"perfil{i}") for i in range(3)]
        d["perfiles_dosis"] = [d.pop(f"dosis{i}") for i in range(3)]
        d["configuracion"] = (dict(config, motores=motores, perfiles=perfiles)
                              if config and all(m is not None for m in motores) else None)
        d["eventos"] = list(self.eventos)
        return d


# Adaptador del puerto serie real y árbitro de las pruebas de mantenimiento.
class MegaAdmin:
    def __init__(self, puerto, reloj=monotonic, serial_factory=None, config_path=None):
        if serial_factory is None:
            from serial import Serial
            serial_factory = Serial
        self.reloj = reloj
        self.serial = serial_factory(puerto, 115200, timeout=0, write_timeout=.2)
        self.t = Telemetria(reloj)
        self.buffer = b""
        self.ultimo = self.reloj()
        self.ping = -float("inf")
        self.fallo = False
        self.online = False
        self.reset = False
        self.autorizado = self.arm_pendiente = False
        self.guardado = None
        self._espera_guardado = None
        self.prueba_agitacion = None
        self._espera_ensayo_ag = None
        self.config_path = config_path
        self._snapshot = None
        self._snapshot_error = False
        self._snapshot_proximo = 0
        self.orden_seq = 0
        self.experimentos = Experimentos(reloj, "mega")

    def _guardar_snapshot(self):
        # EEPROM es la autoridad. Este JSON es una copia de lectura y nunca se
        # carga automáticamente en el Mega. Escribir únicamente en reposo.
        if (self.config_path is None or self.arm_pendiente or self.autorizado or
                self._espera_guardado or self.reloj() < self._snapshot_proximo):
            return
        d = self.t.estado()
        c, e, w, tramo = d["configuracion"], d["estado"], d["peso"], d["tramo"]
        perfiles = d["perfiles_dosis"]
        if not (d["conectado"] and c and e and w and tramo and tramo["valido"] and
                all(p is not None for p in perfiles) and d["act"]["verificado"]):
            return
        if e["armado"] or e["etapa"] != 0 or e["dosis"] or e["banco"] or w["tarando"]:
            return
        datos = dict(origen="mega_confirmado", factor=c["factor"], pwm=c["pwm"],
                     invertir=c["invertir"], tiempo_tramo_s=tramo["limite_s"],
                     motores=c["motores"], perfiles_dosis=perfiles)
        if datos == self._snapshot:
            return
        self._snapshot_proximo = self.reloj() + 2
        try:
            guardar_json(self.config_path, datos)
        except AccionInvalida as exc:
            if not self._snapshot_error:
                self.t.evento("Copia JSON no guardada: " + str(exc))
            self._snapshot_error = True
        else:
            self._snapshot = deepcopy(datos)
            self._snapshot_error = False

    def _resultado_agitacion(self, estado, mensaje):
        if self.prueba_agitacion:
            self.prueba_agitacion = dict(self.prueba_agitacion, estado=estado, mensaje=mensaje)
            self._espera_ensayo_ag = None

    def _recibir_agitacion(self, linea):
        # Confirmación del firmware, no una estimación de movimiento físico.
        if not self.prueba_agitacion or self.prueba_agitacion["estado"] not in ("enviada", "aceptada"):
            return
        if linea == "DOSIF BUSY" and self.prueba_agitacion["estado"] == "enviada":
            self._resultado_agitacion("aceptada", "Mega aceptó la prueba. Comprueba PWM y sentido de salida.")
        elif linea == "DOSIF DONE":
            self._resultado_agitacion("finalizada", "Mega confirmó el fin de la prueba.")
        elif linea.startswith("ERROR:"):
            self._resultado_agitacion("error", "Mega: " + linea)
        elif linea == "READY " + VERSION:
            self._resultado_agitacion("error", "El Mega se reinició durante la prueba.")

    def _fin_guardado(self, estado, mensaje):
        if self._espera_guardado:
            self.guardado = dict(self.guardado or {}, estado=estado, mensaje=mensaje)
            self._espera_guardado = None

    def _confirmacion_guardado(self, linea):
        if not self._espera_guardado:
            return
        esperado, _ = self._espera_guardado
        if linea == esperado or (esperado == "DOSIF CAL " and linea.startswith(esperado)):
            self._fin_guardado("ok", "Mega confirmó el guardado en EEPROM: " + linea)
        elif linea.startswith("ERROR:"):
            self._fin_guardado("error", "Guardado rechazado: " + linea)
        elif linea == "READY " + VERSION:
            self._fin_guardado("error", "El Mega se reinició; comprueba los valores reportados.")

    # Enviar comandos al dispositivo y tratar los errores del enlace.
    def enviar(self, comando):
        if self.fallo:
            raise AccionInvalida("Conexión serial perdida. Reinicia el servidor después de revisar el Mega.")
        try:
            self.serial.write((comando + "\n").encode("ascii"))
        except (OSError, ValueError) as e:
            self.fallo = True
            self.t.ready = False
            self.t.evento("Error serial: " + str(e))
            raise AccionInvalida("No se pudo escribir al Mega.") from e

    def tick(self, sesion):
        if self.fallo:
            return
        try:
            self.buffer += self.serial.read(min(self.serial.in_waiting, 8192))
            lineas = self.buffer.split(b"\n")
            self.buffer = lineas.pop()[-512:]
            for b in lineas:
                if len(b) > 512:
                    continue
                linea = b.decode("ascii", "replace").strip()
                self._confirmacion_guardado(linea)
                self._recibir_agitacion(linea)
                exp_pendiente = self.experimentos.activo and self.experimentos.actual["estado"] == "enviada"
                self.experimentos.recibir(linea)
                if exp_pendiente and linea.startswith("ERROR:"):
                    self.autorizado = self.arm_pendiente = False
                    self.enviar("STOP")
                if linea == "ARM OK" and self.arm_pendiente and sesion:
                    self.autorizado = True
                    self.arm_pendiente = False
                elif linea.startswith("ERROR:") and self.arm_pendiente:
                    self.arm_pendiente = False
                if self.t.recibir(linea) == "ready":
                    self.experimentos.terminar("error", "El Mega se reinició durante el ensayo.")
                    # Reinicio/handshake: jamás restaura la autorización anterior.
                    self.autorizado = self.arm_pendiente = False
                    self.enviar("STOP")
                    self.reset = self.online
            ahora = self.reloj()
            if self._espera_guardado and ahora >= self._espera_guardado[1]:
                self._fin_guardado("error", "No llegó la confirmación del Mega; revisa los valores y eventos.")
            if self._espera_ensayo_ag is not None and ahora >= self._espera_ensayo_ag:
                self._resultado_agitacion("error", "No llegó DOSIF BUSY; se solicitó STOP. Revisa el firmware y el enlace.")
                self.autorizado = self.arm_pendiente = False
                self.enviar("STOP")
            if self.experimentos.activo:
                limite = 2.5 if self.experimentos.actual["estado"] == "enviada" else 310
                if ahora - self.experimentos.desde >= limite:
                    self.experimentos.terminar("error", "Sin confirmación de la prueba; STOP solicitado.")
                    self.autorizado = self.arm_pendiente = False
                    self.enviar("STOP")
            vivo = self.t.estado()["conectado"]
            if self.online and not vivo:
                self.experimentos.terminar("error", "Telemetría perdida; STOP solicitado.")
                self._fin_guardado("error", "Conexión perdida durante el guardado; comprueba los valores al reconectar.")
                if self.prueba_agitacion and self.prueba_agitacion["estado"] in ("enviada", "aceptada"):
                    self._resultado_agitacion("error", "Conexión perdida durante la prueba del agitador.")
                self.autorizado = self.arm_pendiente = False
                self.enviar("STOP")
                self.reset = True
            self.online = vivo
            espera = .7 if self.t.ready else 3.0
            if ahora - self.ultimo >= espera:
                if self.t.ready:
                    self.enviar("STATUS")
                else:
                    self.enviar("STOP")
                    self.enviar("HELLO")
                self.ultimo = ahora
            if sesion and vivo and self.t.estado()["act"]["verificado"] and self.autorizado and not self.reset and ahora - self.ping >= .5:
                self.enviar("PING")
                self.ping = ahora
            self._guardar_snapshot()
        except (OSError, ValueError, AccionInvalida) as e:
            self.experimentos.terminar("error", "Error de conexión durante el ensayo.")
            self._fin_guardado("error", "Error de conexión durante el guardado.")
            if self.prueba_agitacion and self.prueba_agitacion["estado"] in ("enviada", "aceptada"):
                self._resultado_agitacion("error", "Error de conexión durante la prueba del agitador.")
            self.fallo = True
            self.t.ready = False
            self.t.evento("Error serial: " + str(e))

    def estado(self):
        d = self.t.estado()
        if self.fallo:
            d.update({k: None for k in self.t.datos}, conectado=False, configuracion=None,
                     perfiles_dosis=[None, None, None])
        verificado = d["conectado"] and bool(d["act"]["verificado"])
        return dict(d, modo="mega", autorizado=self.autorizado,
                    pruebas_habilitadas=verificado, guardado=self.guardado,
                    prueba_agitacion=self.prueba_agitacion, **self.experimentos.estado())

    def accion(self, accion, datos):
        ordenes = comandos(accion, datos, self.orden_seq + 1)
        if accion == "stop":
            self.experimentos.terminar("cancelado", "STOP solicitado; comprueba las salidas.")
            self.autorizado = self.arm_pendiente = False
            if self.prueba_agitacion and self.prueba_agitacion["estado"] in ("enviada", "aceptada"):
                self._resultado_agitacion("detenida", "STOP solicitado; comprueba las salidas.")
        if accion != "stop":
            if self.experimentos.activo:
                raise AccionInvalida("Hay un ensayo experimental en curso. Usa PARAR TODO.")
            if self._espera_ensayo_ag is not None:
                raise AccionInvalida("Espera la respuesta del Mega a la prueba del agitador.")
            if self._espera_guardado:
                raise AccionInvalida("Espera la confirmación del guardado del Mega.")
            d = self.estado()
            if not d["conectado"]:
                raise AccionInvalida("Telemetría incompleta o antigua; revisa el firmware y la conexión.")
            if accion in (*CONFIGURAR, "calibrar", *PATRONES):
                if accion == "guardar_tramo":
                    if not d["tramo"]:
                        raise AccionInvalida("Actualiza el firmware Mega para ajustar el tiempo entre sensores.")
                elif accion == "guardar_perfil":
                    if not d["configuracion"] or d["perfiles_dosis"][datos["canal"]] is None:
                        raise AccionInvalida("Actualiza el firmware Mega para leer y configurar el perfil de dosis.")
                    editar_perfil(d["perfiles_dosis"][datos["canal"]], datos,
                                  d["configuracion"]["motores"][datos["canal"]])
                elif not d["configuracion"]:
                    raise AccionInvalida("Actualiza el firmware Mega para configurar motores y patrones.")
                e, w = d["estado"], d["peso"]
                if e["etapa"] != 0 or e["banco"] or e["dosis"] or w["tarando"]:
                    raise AccionInvalida("Hay una operación en curso. Usa PARAR TODO.")
                if accion in (*CONFIGURAR, "calibrar") and (e["armado"] or self.arm_pendiente):
                    raise AccionInvalida("Usa PARAR TODO antes de guardar o invertir motores.")
                if accion == "aplicar_perfil" and not d["configuracion"]["perfiles"][datos["canal"]]:
                    raise AccionInvalida("Primero calibra el perfil de dosificación de ese sabor.")
            if accion not in ("tara", "calibrar", "cero", "velocidad", *CONFIGURAR):
                if not d["pruebas_habilitadas"]:
                    raise AccionInvalida("Pruebas físicas bloqueadas: pinout o protecciones fijas pendientes de validación.")
                if sum(d["ir"]) > 1:
                    raise AccionInvalida("Conflicto de sensores IR.")
                if accion != "armar" and not (d["estado"]["armado"] and self.autorizado):
                    raise AccionInvalida("Activa ARM explícitamente antes de una prueba.")
            if accion in ("tara", "calibrar") and (d["estado"]["armado"] or not d["peso"]["raw_valido"] or d["seguridad"]["vaso"] or d["peso"]["tarando"]):
                raise AccionInvalida("Desarma, revisa la celda de carga y retira el vaso.")
            if accion == "tara" and not d["peso"]["calibrado"]:
                raise AccionInvalida("Define primero el factor de calibración.")
            if accion in ("probar_dosis", "experimentar"):
                c = datos["canal"]
                p = d["perfiles_dosis"][c]
                if accion == "experimentar" and not d["exp_cap"]:
                    raise AccionInvalida("Actualiza el firmware Mega para el banco experimental.")
                if accion == "probar_dosis" and not (p and p["modo_dosis"]):
                    raise AccionInvalida("Primero configura el perfil del sabor.")
                e, w, s = d["estado"], d["peso"], d["seguridad"]
                if not (d["ir"][3-c] and s["vaso"] and s["hx"] and w["calibrado"]
                        and e["tara"] and e["etapa"] == 0 and not e["banco"]
                        and not e["dosis"] and not w["tarando"]):
                    raise AccionInvalida("Requiere estación del sabor, vaso, tara y reposo.")
            if accion == "bomba" and not (d["ir"][4] and d["seguridad"]["vaso"] and d["seguridad"]["hx"] and d["estado"]["tara"]):
                raise AccionInvalida("La bomba requiere estación 5, vaso y pesaje habilitado.")
        for cmd in ordenes:
            self.enviar(cmd)
        self.orden_seq += 1
        if accion == "experimentar":
            self.experimentos.iniciar(self.orden_seq, datos["canal"], validar_experimento(datos))
        if accion in (*CONFIGURAR, "calibrar"):
            esperado = {"calibrar": "DOSIF CAL ", "guardar_carro": "CFG CAR OK",
                        "guardar_tramo": "CFG TRAVEL OK"}.get(accion)
            if esperado is None:
                prefix = {"guardar_motor": "CFG MOTOR OK ", "guardar_perfil": "CFG DOSE OK ",
                          "aplicar_perfil": "CFG APPLY OK "}[accion]
                esperado = prefix + str(4 - datos["canal"])
            self._espera_guardado = (esperado, self.reloj() + 2.5)
            self.guardado = {"estado": "pendiente", "accion": accion, "id": self.orden_seq,
                             "mensaje": "Esperando confirmación del Mega…"}
        if accion == "armar":
            self.arm_pendiente = True
        if accion in ENSAYOS_AGITADOR:
            self.prueba_agitacion = dict(estado="enviada", canal=datos["canal"], accion=accion, id=self.orden_seq,
                                         mensaje="Esperando confirmación DOSIF BUSY del Mega…")
            self._espera_ensayo_ag = self.reloj() + 2.5
        self.t.evento("Enviado: " + " / ".join(ordenes))

    def cerrar(self):
        try:
            self.enviar("STOP")
        except AccionInvalida:
            pass
        finally:
            self.serial.close()


class VirtualAdmin:
    """Banco virtual separado del flujo de compra; valores claramente simulados."""
    def __init__(self, reloj=monotonic, config_path=None):
        self.reloj = reloj
        self.t = Telemetria(reloj)
        self.t.ready = True
        self.config_path = config_path
        self.guardado = None
        self.orden_seq = 0
        self.experimentos = Experimentos(reloj, "virtual")
        self.exp_virtual = None
        self.ir = [0, 0, 0, 0, 1]
        self.seg = dict(vaso=1, hx=1)
        self.e = dict(etapa=0, armado=0, banco=0, dosis=0, tara=1)
        self.a = dict(zip(ACT, (1, 0, 0, 0, -1, 0, 0, -1, 0, 0, 0, 0, 200, 0)))
        self.masa = 105.0
        self.factor = 224.0
        self.pwm = 135
        self.invertir = 1
        self.tiempo_tramo_s = TIEMPO_TRAMO_DEFAULT
        self.motores = [motor_default() for _ in range(3)]
        self.perfiles_dosis = [perfil_default() for _ in range(3)]
        self.dosis_virtual = None
        self.patron_activo = None
        self.prueba_agitacion = None
        if config_path is not None:
            try:
                cfg = cargar_virtual(config_path)
                self.factor, self.pwm, self.invertir = cfg["factor"], cfg["pwm"], cfg["invertir"]
                self.tiempo_tramo_s = cfg["tiempo_tramo_s"]
                self.motores = cfg["motores"]
                self.perfiles_dosis = cfg["perfiles_dosis"]
                self.e["tara"] = 0  # nunca restaurar una tara al reiniciar
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                self.t.evento("Configuración virtual inválida; se usan valores iniciales.")
        self.inicio = self.fin = 0
        self.destino = None
        self.tramo_inicio = 0
        self.ultima_estacion = None
        self.tramo_auto = False
        self.proxima_estacion = None
        self.proxima_deteccion = 0
        self.reset = False

    def configuracion(self):
        return dict(factor=self.factor, pwm=self.pwm, invertir=self.invertir,
                    tiempo_tramo_s=self.tiempo_tramo_s, motores=deepcopy(self.motores),
                    perfiles_dosis=deepcopy(self.perfiles_dosis))

    def guardar(self, **cambios):
        nuevo = dict(self.configuracion(), **cambios)
        if self.config_path is not None:
            guardar_virtual(self.config_path, nuevo)
        self.factor, self.pwm, self.invertir = nuevo["factor"], nuevo["pwm"], nuevo["invertir"]
        self.tiempo_tramo_s = nuevo["tiempo_tramo_s"]
        self.motores = nuevo["motores"]
        self.perfiles_dosis = nuevo["perfiles_dosis"]
        self.guardado = {"estado": "ok", "mensaje": (
            "Configuración virtual guardada en el equipo." if self.config_path is not None
            else "Configuración virtual aplicada en memoria.")}

    def detener(self, mensaje="STOP: salidas desactivadas", desarmar=True):
        self.a.update(bomba=0, carro_pwm=0, carro_dir=0, ag_canal=-1, ag_pwm=0, ag_dir=0, eje_activo=0, pps=0)
        self.e.update(etapa=0, banco=0, dosis=0)
        if desarmar:
            self.e["armado"] = 0
        self.fin = 0
        self.destino = None
        self.tramo_auto = False
        self.patron_activo = None
        self.dosis_virtual = None
        self.exp_virtual = None
        if self.experimentos.activo:
            self.experimentos.terminar("error" if mensaje.startswith("ERROR:") else "cancelado", mensaje)
        if self.prueba_agitacion and self.prueba_agitacion["estado"] == "aceptada":
            estado = ("finalizada" if not desarmar else "error" if mensaje.startswith("ERROR:") else "detenida")
            self.prueba_agitacion = dict(self.prueba_agitacion, estado=estado, mensaje=mensaje)
        self.t.evento(mensaje)

    def _tick_transporte(self, ahora):
        """Simula IR sucesivos; al manipular un IR, el operador controla las detecciones."""
        if ahora - self.tramo_inicio >= self.tiempo_tramo_s:
            self.detener("ERROR: CARRO_TIEMPO_TRAMO")
            self.e["etapa"] = 10
            return
        direccion = -1 if self.destino == 0 else 1
        if self.tramo_auto and ahora >= self.proxima_deteccion:
            # En demo, una estación cada 0,75 s; no saltar eventos si el sondeo se demora.
            self.ir = [int(i == self.proxima_estacion) for i in range(5)]
            self.proxima_estacion += direccion
            self.proxima_deteccion = ahora + .75
        estacion = next((i for i, activo in enumerate(self.ir) if activo), None)
        if estacion is None:
            return
        if estacion == self.destino:
            self.detener("Prueba virtual finalizada", False)
        elif (self.ultima_estacion is None or
              (estacion - self.ultima_estacion) * direccion > 0):
            self.ultima_estacion = estacion
            self.tramo_inicio = ahora

    def _tick_dosis_virtual(self, ahora):
        # Planta ilustrativa: supone una ganancia lineal por pulso, no calibra
        # ni predice la máquina física. Alimentación, corte, cola y asentamiento.
        c, p, base, t0 = self.dosis_virtual
        if not (self.ir[3-c] and self.seg["vaso"] and self.seg["hx"] and self.e["tara"]):
            self.detener("ERROR: vaso, HX711 o estación ausente")
            self.e["etapa"] = 10
            return
        elapsed = max(0, ahora - t0)
        pre = p["previos"] * p["intervalo_ms"] / 1000
        giw = p["modo_dosis"] == 1
        total = p["limite_pasos"] + (p["cola_pasos"] if giw and p["corte_g"] < p["objetivo_g"] else 0)
        # En la maqueta virtual se alcanza el corte en el límite de alimentación.
        # Con cola cero y corte inferior al objetivo, la dosis no es válida.
        corte_pasos = p["limite_pasos"]
        pasos = min(total, int(max(0, elapsed-pre) * p["velocidad_pps"]))
        if giw:
            ganancia = (p["corte_g"] * min(pasos, corte_pasos) / corte_pasos +
                        (p["objetivo_g"] - p["corte_g"]) * max(0, pasos-corte_pasos) /
                        max(1, p["cola_pasos"]))
        else:
            ganancia = p["objetivo_g"] * pasos / total
        self.masa = base + ganancia * self.factor / 224
        ag = sentido_agitador(p, int(elapsed*1000)) if pasos < corte_pasos else 0
        if pasos >= total:
            ag = 0
        self.a.update(ag_canal=c if ag else -1, ag_pwm=p["pwm"] if ag else 0, ag_dir=ag,
                      eje_canal=c, eje_activo=int(pre <= elapsed and pasos < total),
                      eje_dir=p["dir_tornillo"], pasos=pasos, objetivo=total,
                      spr=self.motores[c]["spr"], pps=p["velocidad_pps"])
        if elapsed >= pre + total/p["velocidad_pps"] + 2.5:
            ok = abs(ganancia-p["objetivo_g"]) <= p["tolerancia_g"]
            self.detener("Dosis virtual finalizada" if ok else "ERROR: MASA_FUERA_TOLERANCIA", not ok)
            if not ok:
                self.e["etapa"] = 10

    def _tick_exp_virtual(self, ahora):
        # Modelo deliberadamente simple: 0,04 g por pulso. No reproduce el
        # efecto del PWM, la fluidez ni la inercia de polvo de la máquina.
        c, p, base, t0 = self.exp_virtual
        if not (self.ir[3-c] and self.seg["vaso"] and self.seg["hx"] and self.e["tara"]):
            self.detener("ERROR: vaso, HX711 o estación ausente")
            self.e["etapa"] = 10
            return
        ms = int(round((ahora - t0)*1000))
        referencia_ms = 500
        pre = p["previos"] * p["intervalo_ms"]
        alimentacion_ms = referencia_ms + pre
        giw = p["modo_dosis"] == 1
        gpp = .04
        objetivo_pasos = ceil(p["objetivo_g"]/gpp)
        corte_pasos = ceil(p["corte_g"]/gpp) if giw else p["limite_pasos"]
        alcanza_corte = giw and corte_pasos <= p["limite_pasos"]
        total = (min(objetivo_pasos, corte_pasos+p["cola_pasos"]) if alcanza_corte
                 else p["limite_pasos"])
        pasos = min(total, int(max(0, ms-alimentacion_ms)*p["velocidad_pps"]/1000))
        ganancia = pasos*gpp
        corte_hecho = alcanza_corte and pasos >= corte_pasos
        if corte_hecho:
            self.experimentos.corte(corte_pasos*gpp, corte_pasos,
                                    alimentacion_ms + ceil(corte_pasos*1000/p["velocidad_pps"]))
        fase = (1 if ms < referencia_ms else 2 if ms < alimentacion_ms else
                5 if pasos >= total else 4 if corte_hecho else 3)
        ag = sentido_agitador(p, ms-referencia_ms) if fase in (2, 3) else 0
        self.masa = base + ganancia*self.factor/224
        self.a.update(ag_canal=c if ag else -1, ag_pwm=p["pwm"] if ag else 0, ag_dir=ag,
                      eje_canal=c, eje_activo=int(fase in (3,4)),
                      eje_dir=p["dir_tornillo"], pasos=pasos, objetivo=total,
                      spr=p["spr"], pps=p["velocidad_pps"] if fase in (3,4) else 0)
        self.experimentos.muestra(ms, fase, fase != 1, ganancia, ganancia, pasos,
                                 self.a["ag_pwm"], ag, self.a["eje_activo"])
        if ganancia > p["objetivo_g"] + p["tolerancia_g"] or (giw and not alcanza_corte and pasos >= total):
            self.detener("ERROR: SOBREDOSIS o LIMITE_ALIMENTACION")
            self.e["etapa"] = 10
        elif ms >= alimentacion_ms + ceil(total*1000/p["velocidad_pps"]) + 2500:
            ok = abs(ganancia-p["objetivo_g"]) <= p["tolerancia_g"]
            self.experimentos.terminar("ok" if ok else "fuera_tolerancia",
                                      "Masa simulada estable dentro de tolerancia." if ok else "Masa simulada estable fuera de tolerancia.",
                                      ganancia, pasos, ms)
            self.detener("Ensayo virtual finalizado" if ok else "ERROR: MASA_FUERA_TOLERANCIA", not ok)
            if not ok:
                self.e["etapa"] = 10

    def tick(self, sesion):
        ahora = self.reloj()
        if self.fin or self.destino is not None or self.dosis_virtual is not None or self.exp_virtual is not None:
            if not sesion or sum(self.ir)>1:
                self.detener("ERROR: protección de seguridad virtual")
            elif self.exp_virtual is not None:
                self._tick_exp_virtual(ahora)
            elif self.dosis_virtual is not None:
                self._tick_dosis_virtual(ahora)
            elif self.destino is not None:
                self._tick_transporte(ahora)
            elif self.a["bomba"] and not (self.seg["vaso"] and self.seg["hx"] and self.ir[4]):
                self.detener("ERROR: vaso, HX711 o estación ausente")
            else:
                if self.patron_activo:
                    motor, c, conjunto = self.patron_activo
                    tiempo = int(round((ahora - self.inicio) * 1000))
                    local = tiempo - (motor["retardo_ms"] if conjunto else 0)
                    dir_ag = (sentido_agitador(motor, local)
                              if 0 <= local < motor["intervalo_ms"] * motor["ciclos"] else 0)
                    self.a.update(ag_canal=c if dir_ag else -1,
                                  ag_pwm=motor["pwm"] if dir_ag else 0, ag_dir=dir_ag)
                if self.a["eje_activo"]:
                    self.a["pasos"] = min(self.a["objetivo"], int((ahora-self.inicio)*self.a["pps"]))
                if ahora >= self.fin:
                    self.detener("Prueba virtual finalizada", False)
        self.t.guardar("tramo", dict(limite_s=self.tiempo_tramo_s, valido=True))
        self.t.guardar("ir", self.ir)
        self.t.guardar("seguridad", dict(self.seg, hx=int(self.seg["hx"] and self.e["tara"]), vaso=int(self.seg["vaso"] and self.seg["hx"] and self.e["tara"])))
        self.t.guardar("estado", self.e)
        self.t.guardar("act", self.a)
        self.t.guardar("peso", {"raw_valido": self.seg["hx"], "raw": int(10000+224*self.masa), "calibrado": 1, "tarando": 0})
        self.t.guardar("masa", {"instantanea": self.masa*224/self.factor, "promedio": self.masa*224/self.factor})

    def estado(self):
        return dict(self.t.estado(), modo="virtual", simulacion=dict(self.seg),
                    autorizado=bool(self.e["armado"]), pruebas_habilitadas=True,
                    configuracion=dict(self.configuracion(), perfiles=[p["modo_dosis"] for p in self.perfiles_dosis]),
                    perfiles_dosis=deepcopy(self.perfiles_dosis), guardado=self.guardado,
                    prueba_agitacion=self.prueba_agitacion, exp_cap=True, **self.experimentos.estado())

    def accion(self, accion, d):
        if accion == "simular":
            sensor = d.get("sensor")
            valor = entero(d, "valor", 0, 1)
            if isinstance(sensor, str) and sensor in self.seg:
                self.seg[sensor] = valor
                if sensor == "vaso":
                    self.masa = 105.0 if valor else 0.0
            elif sensor in ("ir1", "ir2", "ir3", "ir4", "ir5"):
                if self.destino is not None:
                    self.tramo_auto = False
                self.ir[int(sensor[-1])-1] = valor
            else:
                raise AccionInvalida("Sensor inválido.")
            self.tick(True)
            return
        ordenes = comandos(accion, d, self.orden_seq + 1)
        if accion == "stop":
            self.detener()
            return
        if self.fin or self.destino is not None or self.dosis_virtual is not None or self.exp_virtual is not None:
            raise AccionInvalida("Hay una prueba en curso.")
        if accion == "armar":
            if sum(self.ir)>1:
                raise AccionInvalida("Elimina conflictos IR antes de ARM.")
            self.e.update(etapa=0, armado=1)
        elif accion == "velocidad":
            self.guardar(pwm=d["pwm"])
        elif accion in CONFIGURAR:
            if self.e["armado"] or self.e["etapa"] != 0:
                raise AccionInvalida("Usa PARAR TODO antes de guardar o invertir motores.")
            if accion == "guardar_carro":
                self.guardar(pwm=d["pwm"], invertir=d["invertir"])
            elif accion == "guardar_tramo":
                self.guardar(tiempo_tramo_s=d["tiempo_tramo_s"])
            elif accion == "guardar_motor":
                motores = deepcopy(self.motores)
                motores[d["canal"]] = validar_motor(d)
                self.guardar(motores=motores)
            elif accion in ("guardar_perfil", "aplicar_perfil"):
                c = d["canal"]
                perfiles = deepcopy(self.perfiles_dosis)
                if accion == "guardar_perfil":
                    perfiles[c] = editar_perfil(perfiles[c], d, self.motores[c])
                else:
                    if not perfiles[c]["modo_dosis"]:
                        raise AccionInvalida("Primero configura el perfil virtual.")
                    perfiles[c] = validar_perfil(copiar_motor_perfil(perfiles[c], self.motores[c]))
                self.guardar(perfiles_dosis=perfiles)
        elif accion == "calibrar":
            if self.e["armado"] or self.seg["vaso"] or not self.seg["hx"]:
                raise AccionInvalida("Desarma, retira el vaso y habilita HX711.")
            self.guardar(factor=d["factor"])
            self.e["tara"] = 0
        elif accion == "tara":
            if self.e["armado"] or self.seg["vaso"] or not self.seg["hx"]:
                raise AccionInvalida("Retira el vaso y habilita HX711.")
            self.e["tara"] = 1
            self.masa = 0
        elif accion == "cero":
            self.a.update(pasos=0, objetivo=0)
        else:
            if not self.e["armado"] or sum(self.ir)>1:
                raise AccionInvalida("Requiere ARM y condiciones seguras.")
            self.inicio = self.reloj()
            if accion == "bomba":
                if not (self.ir[4] and self.seg["vaso"] and self.seg["hx"] and self.e["tara"]):
                    raise AccionInvalida("La bomba requiere estación 5 y vaso detectado por HX711.")
                self.a["bomba"] = 1
                self.e["etapa"] = 8
                self.fin = self.inicio + 6.4
            elif accion in ("inicio", "avance", "retorno"):
                self.destino = 0 if accion == "avance" else 4
                if not self.ir[self.destino]:
                    self.ultima_estacion = next((i for i, activo in enumerate(self.ir) if activo), None)
                    direccion = -1 if self.destino == 0 else 1
                    self.tramo_inicio = self.inicio
                    self.tramo_auto = True
                    partida = self.ultima_estacion if self.ultima_estacion is not None else (4 if direccion < 0 else 0)
                    self.proxima_estacion = partida + direccion
                    self.proxima_deteccion = self.inicio + .75
                    self.ir = [0]*5
                    salida_dir = (-1 if self.destino == 0 else 1) * (1 if self.invertir else -1)
                    self.a.update(carro_pwm=self.pwm, carro_dir=salida_dir)
                    self.e["etapa"] = 7
                else:
                    self.destino = None
            elif accion == "experimentar":
                c, p = d["canal"], validar_experimento(d)
                if not (self.e["etapa"] == 0 and self.ir[3-c] and self.seg["vaso"]
                        and self.seg["hx"] and self.e["tara"]):
                    raise AccionInvalida("Requiere estación del sabor, vaso, tara y reposo.")
                self.experimentos.iniciar(self.orden_seq + 1, c, p)
                self.experimentos.aceptar()
                self.exp_virtual = (c, p, self.masa, self.inicio)
                self.e.update(etapa=9, dosis=1)
            elif accion == "probar_dosis":
                c = d["canal"]
                p = self.perfiles_dosis[c]
                if not (p["modo_dosis"] and self.ir[3-c] and self.seg["vaso"] and self.seg["hx"] and self.e["tara"]):
                    raise AccionInvalida("Requiere perfil guardado, estación del sabor, vaso y tara.")
                self.dosis_virtual = (c, p, self.masa, self.inicio)
                self.e.update(etapa=9, dosis=1)
            elif accion in PATRONES:
                motor = validar_patron(d) if accion == "patron" else validar_motor(d)
                c = d["canal"]
                conjunto = accion == "conjunto"
                self.patron_activo = (motor, c, conjunto)
                self.e["banco"] = 1
                if conjunto:
                    self.a.update(eje_canal=c, eje_activo=1, eje_dir=motor["dir_tornillo"],
                                  pasos=0, objetivo=motor["pasos"], spr=motor["spr"], pps=motor["pps"])
                    self.fin = self.inicio + motor["pasos"] / motor["pps"]
                else:
                    self.fin = self.inicio + motor["intervalo_ms"] * motor["ciclos"] / 1000
            elif accion == "agitador":
                self.a.update(ag_canal=d["canal"], ag_pwm=d["pwm"], ag_dir=d["sentido"])
                self.e["banco"] = 1
                self.fin = self.inicio + d["ms"]/1000
            elif accion == "tornillo":
                self.a.update(eje_canal=d["canal"], eje_activo=1, eje_dir=d["sentido"],
                              pasos=0, objetivo=d["pasos"], spr=d["spr"], pps=d["pps"])
                self.e["banco"] = 1
                self.fin = self.inicio + d["pasos"]/d["pps"]
        self.orden_seq += 1
        if accion in (*CONFIGURAR, "calibrar") and self.guardado:
            self.guardado.update(accion=accion, id=self.orden_seq)
        if accion in ENSAYOS_AGITADOR:
            self.prueba_agitacion = dict(estado="aceptada", canal=d["canal"], accion=accion, id=self.orden_seq,
                                         mensaje="Prueba aceptada por el simulador.")
        self.t.evento("Virtual: " + " / ".join(ordenes))
        self.tick(True)

    def cerrar(self):
        self.detener()


class SesionAdmin:
    """Una única sesión de operador con caducidad por ausencia de sondeo."""
    def __init__(self, dispositivo, pin, reloj=monotonic):
        self.dispositivo = dispositivo
        self.pin = pin
        self.reloj = reloj
        self.token = None
        self.ultima = self.bloqueo = 0
        self.fallos = 0

    # Verificar el PIN y crear una sesión exclusiva.
    def login(self, pin):
        if self.token:
            raise AccionInvalida("Ya hay un operador conectado.")
        if self.reloj() < self.bloqueo:
            raise AccionInvalida("Demasiados intentos; espera 30 segundos.")
        if not isinstance(pin, str) or not compare_digest(pin.encode(), self.pin.encode()):
            self.fallos += 1
            if self.fallos >= 5:
                self.bloqueo = self.reloj() + 30
                self.fallos = 0
            raise AccionInvalida("PIN incorrecto.")
        self.fallos = 0
        self.token = token_urlsafe(32)
        self.ultima = self.reloj()
        return self.token

    # Comprobar el token y la vigencia de la sesión.
    def autenticar(self, token):
        if not self.token or not isinstance(token, str) or not compare_digest(token.encode(), self.token.encode()):
            return False
        if self.reloj()-self.ultima >= 3:
            self.salir()
            return False
        self.ultima = self.reloj()
        return True

    # Desactivar la sesión y detener las pruebas de mantenimiento.
    def salir(self):
        self.token = None
        try:
            self.dispositivo.accion("stop", {})
        except AccionInvalida:
            pass

    def tick(self):
        if self.token and self.reloj()-self.ultima >= 3:
            self.salir()
        self.dispositivo.tick(bool(self.token))
        if self.dispositivo.reset or (self.token and getattr(self.dispositivo, "fallo", False)):
            self.salir()
            self.dispositivo.reset = False
