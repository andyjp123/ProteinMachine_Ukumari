"""Emulación del firmware BANCO_V9_GIW con el protocolo encapsulado DOSIF.

La planta es una aproximación reproducible, no un modelo calibrado de la máquina.
El controlador decide el corte por MASS; Arduino conserva el límite de pulsos.
"""
from collections import deque
from math import sin, pi

# Referencias independientes de los parámetros configurados en GDOSE.
# Inicial: 7 ensayos de alimentación, 5 de descarga.
# Ensayo posterior: ganancia al pedir el corte / vueltas al confirmar (aprox.),
# y descarga completa registrada el 26/11, 12:49:20.
PLANTAS = {
    'INICIAL': (1.90885, 4.4146, 8.028),
    'ENSAYO': (13.371209 / 8.99, 10.845027, 9.0),
}
MASA_VASO_G = 102.4
WATCHDOG_MS = 3000


# Planta virtual del banco antiguo: emula tornillo, agitador, HX711 y registros DOSIF.
class DosificacionVirtual:
    def __init__(self, emitir, ahora):
        self.emitir = emitir
        self.activado = False
        self.ahora = ahora
        self.ultimo_ping = ahora
        self.ultimo_hx = ahora
        self.ultimo_count = ahora
        self.tara_hasta = None
        self.tarado = False
        self.muestras = deque(maxlen=10)
        self.vaso = False
        self.polvo = 0.0
        self.hx_fallo = 'NORMAL'
        self.sin_flujo = False
        self.planta = 'ENSAYO'
        self.contador = 0
        self.spr = 200
        self.objetivo = 0
        self.x_dir = 1
        self.velocidad = 0
        self.x_activo = False
        self.pulsos_frac = 0
        self.dc_motor = None  # (inicio, duración, pausa, PWM, dirección, ciclo)
        self.dc_fase = 0
        self.dc_pwm = 0
        self.dc_dir = 0
        self.patron = None
        self.dosis = None
        self.tiene_residual = False
        self.residual_restante = 0.0
        self.drenadas = 0.0
        self.ensayo = 0
        self.ultimo_fallo = ahora

    @property
    def ocupado(self):
        return self.x_activo or self.dc_motor is not None or self.patron is not None or self.dosis is not None or self.tara_hasta is not None

    def _motores_activos(self):
        return self.x_activo or self.dc_motor is not None or self.patron is not None or self.dosis is not None

    # Convierte la calibración virtual en los mensajes esperados por el panel del banco.
    def _calibracion(self):
        self.emitir('CAL 224.000000')
        self.emitir('TARE START' if self.tara_hasta is not None else 'TARE DONE' if self.tarado else 'TARE REQUIRED')

    # Reporta el progreso del tornillo mediante pulsos emitidos y pasos por vuelta.
    def _count(self):
        self.emitir(f'XCOUNT {self.ahora} {self.contador} {self.spr} {self.objetivo}')
        self.ultimo_count = self.ahora

    def _status(self):
        # Durante las pausas, el ciclo sigue reservado aunque PWM sea cero.
        dc_activo = self.dc_motor is not None or bool(self.dc_pwm)
        if self.dosis and self.dosis['fase'] != 'drain':
            dc_activo = True
        self.emitir(f'STATE BANCO_V9_GIW {int(dc_activo)} {int(self.x_activo)} {int(self.patron is not None)}')

    # Simula el establecimiento de la referencia de masa de la plataforma.
    def _tara(self):
        if self._motores_activos():
            self.emitir('TARE BUSY')
        elif self.vaso or self.hx_fallo != 'NORMAL':
            self.emitir('TARE FAILED')
            self.tarado = False
            self.muestras.clear()
        else:
            self.tarado = False
            self.muestras.clear()
            self.tara_hasta = self.ahora + 1000
            self.emitir('TARE START')

    # Actualiza la salida PWM y el sentido lógico del agitador.
    def _dc(self, pwm=0, direccion=0):
        self.dc_pwm = pwm
        self.dc_dir = direccion if pwm else 0

    # Configura la prueba del tornillo y emite los eventos de inicio.
    def _x_start(self, pasos, velocidad, spr, direccion, continuo=False):
        self.contador = 0
        self.objetivo = 0 if continuo else pasos
        self.velocidad = velocidad
        self.spr = spr
        self.x_dir = direccion
        self.x_activo = True
        self.pulsos_frac = 0
        self.ultimo_ping = self.ahora

    # Finaliza los pulsos del eje y publica el evento de parada.
    def _x_stop(self, evento='X_STOPPED'):
        if self.dosis or self.patron:
            self._dc()
        self.x_activo = False
        self.dosis = self.patron = None
        self._count()
        self.emitir(evento)

    # Desactiva la planta simulada y cancela las fases pendientes.
    def detener(self, fallo=None):
        if not self.activado:
            return
        patron = self.patron is not None
        self.dc_motor = None
        self._dc()
        self.x_activo = False
        self.dosis = self.patron = None
        self._count()
        if patron:
            self.emitir(f'{"P_TIMEOUT" if fallo else "P_ABORT"} {self.ahora}')
        else:
            self.emitir('ERR TIMEOUT_STOPPED' if fallo else 'STOPPED')
            self.emitir('X_ERR TIMEOUT_STOPPED' if fallo else 'X_STOPPED')

    # Corta la alimentación por agitación y limita los pulsos residuales del tornillo.
    def _feedoff(self, tail):
        if self.dosis is None:
            self.emitir('ERR NO_GRAVIMETRIC_DOSE')
        elif self.dosis['fase'] == 'prime':
            self.emitir('ERR PRIMING_ACTIVE')
        else:
            if self.dosis['fase'] == 'feed':
                self.dosis['fase'] = 'drain'
                self.dosis['corte'] = (self.ahora, self.contador)
                self._dc()
                self.objetivo = min(self.objetivo, self.contador + tail)
                self.drenadas = 0
                self.tiene_residual = True
                self.residual_restante = PLANTAS[self.planta][1] * self._variacion()
            tick, count = self.dosis['corte']
            self.emitir(f'D_FEED_OFF {tick} {count}')
            self._count()

    def _variacion(self):
        return (1.0, 0.93, 1.07, 0.97, 1.04)[max(0, self.ensayo - 1) % 5]

    @staticmethod
    def _args(parts, limites):
        if len(parts) != len(limites):
            raise ValueError
        nums = [int(p) for p in parts]
        for n, limites_i in zip(nums, limites):
            if len(limites_i) == 2:
                if not limites_i[0] <= n <= limites_i[1]:
                    raise ValueError
            elif n not in limites_i:
                raise ValueError
        return nums

    # Valida los argumentos del protocolo del banco antes de modificar el estado virtual.
    def comando(self, texto, ahora, banda_ocupada=False):
        self.ahora = ahora
        partes = texto.split()
        if not partes:
            return
        cmd, args = partes[0], partes[1:]
        if cmd == 'HELLO' and not args:
            primera = not self.activado
            self.activado = True
            self.ultimo_ping = ahora
            self.emitir('READY BANCO_V9_GIW')
            if primera:
                self._tara()
                self.emitir('CAL 224.000000')
            else:
                self._calibracion()
            self._count()
            self.emitir('CAP STATE')
            self._status()
            return
        if not self.activado:
            self.emitir('ERR HELLO_REQUIRED')
            return
        if cmd == 'PING' and not args:
            self.ultimo_ping = ahora
            self.emitir('PONG')
            return
        if cmd == 'STATUS' and not args:
            self._status()
            return
        if cmd == 'STOP' and not args:
            self.detener()
            return
        if cmd == 'SIM_CUP' and args in (['0'], ['1']):
            if args == ['1'] and self.tara_hasta is not None:
                self.emitir('ERR TARE_ACTIVE')
                return
            if banda_ocupada:
                self.emitir('SIM BUSY')
                return
            nuevo = args == ['1']
            if self.vaso != nuevo:
                self.polvo = 0.0
            self.vaso = nuevo
            self.emitir(f'SIM CUP {int(self.vaso)}')
            return
        if cmd == 'SIM_HX' and len(args) == 1 and args[0] in ('NORMAL', 'TIMEOUT', 'SATURATED'):
            self.hx_fallo = args[0]
            self.muestras.clear()
            if self.hx_fallo != 'NORMAL':
                if self.tara_hasta is not None:
                    self.tara_hasta = None
                    self.emitir('TARE FAILED')
                if self.hx_fallo == 'SATURATED':
                    self.tarado = False
                self.emitir('HX ' + self.hx_fallo)
            self.emitir('SIM HX ' + self.hx_fallo)
            return
        if cmd == 'SIM_FLOW' and args in (['0'], ['1']):
            self.sin_flujo = args == ['0']
            self.emitir('SIM FLOW ' + args[0])
            return
        if cmd == 'SIM_PLANT' and len(args) == 1 and args[0] in PLANTAS:
            if not self.ocupado and not banda_ocupada:
                self.planta = args[0]
                self.tiene_residual = False
                self.residual_restante = 0
                self.emitir('SIM PLANT ' + self.planta)
            else:
                self.emitir('SIM BUSY')
            return
        if banda_ocupada:
            self.emitir('ERR BAND_ACTIVE')
            return
        if cmd == 'TARE' and not args:
            if self.tara_hasta is not None:
                self.emitir('TARE START')
            else:
                self._tara()
            return
        if self.tara_hasta is not None:
            self.emitir('ERR TARE_ACTIVE')
            return
        try:
            if cmd == 'FEEDOFF':
                tail, = self._args(args, [(1, 1000000)])
                self._feedoff(tail)
            elif cmd == 'XSTOP' and not args:
                if self.patron:
                    self.detener()
                else:
                    self._x_stop()
            elif self.patron or self.dosis:
                self.emitir('ERR DOSE_ACTIVE' if self.dosis else 'ERR PATTERN_ACTIVE')
            elif cmd == 'DCSTOP' and not args:
                self.dc_motor = None
                self._dc()
                self.emitir('STOPPED')
            elif cmd == 'XZERO' and not args:
                if self.x_activo:
                    self.emitir('X_ERR BUSY')
                else:
                    self.contador = self.objetivo = 0
                    self._count()
            elif cmd in ('RUN', 'CYCLE'):
                pwm, dr, dur, pausa = self._args(args, [(0, 255), (-1, 1), (100, 3600000), (200, 30000)])
                if dr == 0:
                    raise ValueError
                if self.dc_motor is not None:
                    self.emitir('ERR BUSY')
                    return
                self.dc_motor = (ahora, dur, pausa, pwm, dr, cmd == 'CYCLE')
                self.dc_fase = 0
                self.ultimo_ping = ahora
                self.emitir('WAIT_START')
            elif cmd == 'XRUN':
                cont, dr, pasos, vel, spr = self._args(args, [(0, 1), (-1, 1), (1, 1000000),
                    (1, 1000), (1, 10000)])
                if dr == 0:
                    raise ValueError
                if self.x_activo:
                    self.emitir('X_ERR BUSY')
                    return
                self._x_start(pasos, vel, spr, dr, bool(cont))
                self.ensayo += 1
                self._count()
                self.emitir('X_BUSY')
            elif cmd == 'GDOSE':
                feed, tail, vel, spr, dr, pwm, on, pausa, previos = self._args(args, [
                    (1, 1000000), (1, 1000000), (1, 1000), (1, 10000), (-1, 1), (1, 255), (100,
                        60000), (200, 30000), (0, 10)])
                if not dr or feed + tail > 1000000:
                    raise ValueError
                if self._motores_activos():
                    self.emitir('X_ERR BUSY')
                    return
                if not self.tarado:
                    self.emitir('X_ERR TARE_REQUIRED')
                    return
                self.ensayo += 1
                self._x_start(feed + tail, vel, spr, dr)
                self.dosis = dict(fase='prime', inicio=ahora, prime=previos*2*(on + pausa),
                                 feed=feed, pwm=pwm, on=on, pausa=pausa)
                self.tiene_residual = False
                self.residual_restante = 0
                self.emitir(f'D_START {ahora}')
                self._count()
            elif cmd == 'PAT':
                pasos, vel, dr, pwm, dcdir, on, intervalo, delay, enabled, modo, pausa, spr = self._args(args, [
                    (1, 1000000), (1, 1000), (-1, 1), (0, 255), (-1, 1), (100, 3600000),
                    (100, 3600000), (0, 3600000), (0, 1), (0, 2), (200, 30000), (1, 10000)])
                minimo = on + pausa if modo == 1 else 2*(on + pausa) if modo == 2 else on
                if not dr or not dcdir or on > intervalo or enabled and intervalo < minimo:
                    raise ValueError
                if self._motores_activos():
                    self.emitir('ERR BUSY')
                    return
                self.ensayo += 1
                self._x_start(pasos, vel, spr, dr)
                self.patron = dict(inicio=ahora, pwm=pwm, dir=dcdir, on=on, intervalo=intervalo, delay=delay,
                                   enabled=enabled, modo=modo, pausa=pausa, ultimo=0)
                self.emitir(f'P_START {ahora}')
                self._count()
            else:
                self.emitir('ERR COMMAND')
        except ValueError:
            self.emitir('X_ERR RANGE' if cmd in ('GDOSE', 'XRUN') else 'ERR RANGE')

    # Selecciona el sentido y la pausa del agitador a partir del reloj simulado.
    def _agitar(self):
        if self.dosis:
            d = self.dosis
            if d['fase'] == 'drain':
                self._dc()
                return
            fase = (self.ahora - d['inicio']) % (2*(d['on'] + d['pausa']))
            if fase < d['on']:
                self._dc(d['pwm'], 1)
            elif d['on'] + d['pausa'] <= fase < 2*d['on'] + d['pausa']:
                self._dc(d['pwm'], -1)
            else:
                self._dc()
            if d['fase'] == 'prime' and self.ahora - d['inicio'] >= d['prime']:
                d['fase'] = 'feed'
                self.emitir(f'D_SCREW_START {self.ahora}')
            return
        if self.patron:
            p = self.patron
            t = self.ahora - p['inicio'] - p['delay']
            dir = 0
            if p['enabled'] and t >= 0:
                ciclo, fase = divmod(t, p['intervalo'])
                if fase < p['on']:
                    dir = -p['dir'] if p['modo'] == 1 and ciclo % 2 else p['dir']
                elif p['modo'] == 2 and p['on'] + p['pausa'] <= fase < 2*p['on'] + p['pausa']:
                    dir = -p['dir']
            if dir != p['ultimo']:
                if p['ultimo']:
                    self.emitir('P_DC_OFF')
                if dir:
                    self.emitir(f'P_DC_ON {dir}')
                p['ultimo'] = dir
            self._dc(p['pwm'] if dir else 0, dir)
            return
        if self.dc_motor:
            inicio, dur, pausa, pwm, dir, ciclo = self.dc_motor
            t = self.ahora - inicio
            nuevo = 0
            if pausa <= t < pausa + dur:
                nuevo = dir
            elif ciclo and 2*pausa + dur <= t < 2*(pausa + dur):
                nuevo = -dir
            elif t >= (2*(pausa + dur) if ciclo else pausa + dur):
                self.dc_motor = None
                self._dc()
                self.emitir('DONE')
                return
            if nuevo != self.dc_fase:
                self.emitir('BUSY' if nuevo == dir else 'RETURN' if nuevo else 'PAUSE')
                self.dc_fase = nuevo
            self._dc(pwm if nuevo else 0, nuevo)

    # Estima la masa dispensada por los pulsos, usando la planta virtual y sus condiciones.
    def _masa_por_pulsos(self, pulsos):
        if not pulsos or self.sin_flujo:
            return
        vueltas = pulsos / self.spr
        feed, residual, tail_turns = PLANTAS[self.planta]
        if (self.dosis and self.dosis['fase'] == 'feed' or self.dc_pwm
                or self.patron and self.patron['enabled'] and self.patron['pwm']
                and self.ahora - self.patron['inicio'] >= self.patron['delay']):
            # Incluye pausas de inversión como parte del régimen promedio del ensayo.
            ganancia = feed*vueltas*self._variacion()
            self.tiene_residual = True
            self.residual_restante = residual*self._variacion()
            self.drenadas = 0.0
        elif self.tiene_residual:
            # Simplificación: descarga decreciente hasta agotar inventario de polvo.
            ganancia = min(self.residual_restante, residual*self._variacion()*vueltas / tail_turns)
            self.residual_restante -= ganancia
            self.drenadas += vueltas
        else:
            ganancia = 0.0
        if self.vaso:
            self.polvo += ganancia

    # Avanza la máquina de estados y genera los eventos de prueba y dosificación.
    def _paso(self):
        self._agitar()
        if not self.x_activo or self.dosis and self.dosis['fase'] == 'prime':
            return
        self.pulsos_frac += self.velocidad
        nuevos, self.pulsos_frac = divmod(self.pulsos_frac, 1000)
        if not nuevos:
            return
        limite = self.objetivo or None
        if self.dosis and self.dosis['fase'] == 'feed':
            limite = self.dosis['feed']
        if limite is not None:
            nuevos = min(nuevos, max(0, limite - self.contador))
        self.contador += nuevos
        self._masa_por_pulsos(nuevos)
        if limite is not None and self.contador >= limite:
            if self.dosis and self.dosis['fase'] == 'feed':
                self.emitir('D_FEED_LIMIT')
                self._x_stop()
            elif self.patron:
                self._x_stop(f'P_DONE {self.ahora}')
            else:
                self._x_stop('X_DONE')

    # Actualiza el tiempo de simulación, las lecturas de masa y los actuadores.
    def avanzar(self, ahora):
        if not self.activado:
            self.ahora = ahora
            return
        while self.ahora < ahora:
            # Saltar directamente hasta el próximo muestreo cuando está quieto.
            if not self._motores_activos():
                futuro = min(ahora, self.ultimo_hx + 100)
                if self.tara_hasta is not None:
                    futuro = min(futuro, self.tara_hasta)
                self.ahora = max(self.ahora + 1, futuro)
            else:
                self.ahora += 1
            if self._motores_activos() and self.ahora - self.ultimo_ping > WATCHDOG_MS:
                self.detener(fallo=True)
            if self.tara_hasta is not None and self.ahora >= self.tara_hasta:
                self.tara_hasta = None
                self.tarado = True
                self.emitir('TARE DONE')
                self.muestras.clear()
            if self._motores_activos():
                self._paso()
            if self.x_activo and self.ahora - self.ultimo_count >= 200:
                self._count()
            if self.ahora - self.ultimo_hx >= 100:
                self.ultimo_hx = self.ahora
                if self.hx_fallo != 'NORMAL':
                    if self.ahora - self.ultimo_fallo >= 2000:
                        self.emitir('HX ' + self.hx_fallo)
                        self.ultimo_fallo = self.ahora
                    continue
                if not self.tarado or self.tara_hasta is not None:
                    continue
                masa = MASA_VASO_G + self.polvo if self.vaso else 0
                # Ondulación reproducible; no hay un valor de masa impuesto por el objetivo.
                ruido = (0.12 if self.dc_pwm or self.x_activo else 0.025)*sin(2*pi*self.ahora / 730)
                masa += ruido
                self.muestras.append(masa)
                if len(self.muestras) == 10:
                    real_x = self.x_activo and not (self.dosis and self.dosis['fase'] == 'prime')
                    self.emitir(f'MASS {self.ahora} {masa:.4f} {sum(self.muestras)/10:.4f} {self.dc_pwm} {int(real_x)}')
