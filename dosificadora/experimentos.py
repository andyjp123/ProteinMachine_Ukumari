"""Validación y registro sin dependencias de interfaz ni puertos."""
from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation
from datetime import datetime, timezone
from pathlib import Path
import csv
import json
import math
import time


# Valida un parámetro entero dentro de los límites de ensayo.
def integer(value, lo, hi, name):
    try:
        v = int(str(value))
        if not lo <= v <= hi:
            raise ValueError
        return v
    except ValueError:
        raise ValueError(f'{name}: entero entre {lo} y {hi}.')


# Convierte y valida una duración en milisegundos.
def ms(value, lo=0, hi=3600000):
    try:
        v = Decimal(str(value).replace(',', '.')) * 1000
        if not v.is_finite() or not lo <= v <= hi:
            raise ValueError
        return int(v)
    except (ValueError, InvalidOperation):
        raise ValueError(f'Tiempo: entre {lo / 1000:g} y {hi / 1000:g} segundos.')


# Convierte la cantidad de vueltas o pasos solicitados a pulsos STEP.
def pulses(quantity, steps, mode='Vueltas'):
    steps = integer(steps, 1, 10000, 'Pasos por vuelta')
    if mode == 'Continuo':
        return 1
    try:
        n = Decimal(str(quantity).replace(',', '.'))
        if mode == 'Vueltas':
            n *= steps
        if not n.is_finite() or not 1 <= n <= 1000000 or n != n.to_integral_value():
            raise ValueError
        return int(n)
    except (ValueError, InvalidOperation):
        raise ValueError('La cantidad debe equivaler a 1–1000000 pasos enteros.')


# Configuración reproducible de un ensayo de tornillo y agitador.
@dataclass
class Pattern:
    name: str = 'Tornillo 5 vueltas · agitación cada 3 s'
    steps: int = 200
    turns: str = '5'
    speed: int = 100
    x_dir: int = 1
    pwm: int = 150
    dc_dir: int = 1
    on_ms: int = 1000
    interval_ms: int = 3000
    delay_ms: int = 0
    agitator: bool = True
    settle_ms: int = 2000
    dc_mode: int = 0
    reverse_pause_ms: int = 500

    def command(self):
        n = pulses(self.turns, self.steps)
        speed = integer(self.speed, 1, 1000, 'Velocidad')
        pwm = integer(self.pwm, 0, 255, 'PWM')
        for d in (self.x_dir, self.dc_dir):
            if d not in (-1, 1):
                raise ValueError('Dirección inválida.')
        on = integer(self.on_ms, 100, 3600000, 'Activación (ms)')
        interval = integer(self.interval_ms, 100, 3600000, 'Intervalo (ms)')
        delay = integer(self.delay_ms, 0, 3600000, 'Retardo (ms)')
        integer(self.settle_ms, 500, 30000, 'Asentamiento (ms)')
        if on > interval:
            raise ValueError('La duración de agitación no puede superar el intervalo entre inicios.')
        mode = integer(self.dc_mode, 0, 2, 'Modo agitador')
        pause = integer(self.reverse_pause_ms, 200, 30000, 'Pausa de inversión (ms)')
        minimum = on + pause if mode == 1 else 2*on + 2*pause if mode == 2 else on
        if self.agitator and interval < minimum:
            raise ValueError(f'El intervalo debe ser al menos {minimum / 1000:g} s para incluir activación y pausa(s).')
        return f'PAT {n} {speed} {self.x_dir} {pwm} {self.dc_dir} {on} {interval} {delay} {int(self.agitator)} {mode} {pause} {self.steps}'

    @classmethod
    def from_dict(cls, data):
        p = cls(**data)
        p.command()
        return p


# Registro de una ejecución: metadatos, muestras temporales y resultado final.
class Trial:
    columns = ['utc', 'elapsed_s', 'arduino_ms', 'mass_instant_g', 'mass_g', 'gain_g',
               'dc_state', 'x_state', 'event', 'quality', 'step_pulses', 'step_turns']

    def __init__(self, directory, pattern, baseline, calibration, no_mass=False):
        self.started = time.monotonic()
        self.baseline = baseline
        self.pattern = pattern
        self.closed = False
        self.points = []
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        ident = datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        self.base = self.directory / f'ensayo_{ident}'
        self.file = self.base.with_suffix('.csv').open('w', newline='', encoding='utf-8-sig')
        self.writer = csv.writer(self.file)
        self.writer.writerow(self.columns)
        self.meta = {'id': ident, 'pattern': asdict(pattern), 'baseline_g': baseline,
                     'calibration': calibration, 'without_mass': no_mass,
                     'status': 'pending', 'utc_start': datetime.now(timezone.utc).isoformat(),
                     'method': 'gain_in_weight', 'formula': 'gain_g = mass_g - baseline_g', 'final_mass_g': None,
                     'dispensed_g': None}
        self.save_meta()
        if baseline is not None:
            # Tara del experimento: conservar la referencia bruta para detectar el vaso.
            self.meta.update(experiment_tare_g=baseline, experiment_tare_method='software_net')
            self.row(mass=baseline, event='EXPERIMENT_TARE', quality='tare')
            self.save_meta()

    def save_meta(self):
        path = self.base.with_suffix('.json')
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.meta, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(path)

    # Añade una muestra o evento al registro experimental.
    def row(self, mass=None, arduino_ms=None, dc='', x='', event='', quality='valid', instant_mass=None,
        step_pulses=None, step_turns=None):
        if self.closed:
            return
        elapsed = time.monotonic() - self.started
        gain = mass - self.baseline if mass is not None and self.baseline is not None else None
        self.writer.writerow([datetime.now(timezone.utc).isoformat(), round(elapsed, 4),
                              '' if arduino_ms is None else arduino_ms,
                              '' if instant_mass is None else instant_mass,
                              '' if mass is None else mass, '' if gain is None else gain,
                              dc, x, event, quality, '' if step_pulses is None else step_pulses,
                              '' if step_turns is None else step_turns])
        self.file.flush()
        if mass is not None:
            self.points.append((elapsed, mass, gain))

    # Registra el estado final del ensayo y la masa obtenida.
    def finish(self, status, final_mass=None, final_samples=0):
        self.meta.update(status=status, final_mass_g=final_mass, final_samples=final_samples,
                         dispensed_g=final_mass - self.baseline if self.baseline is not None and final_mass is not None else None,
                         elapsed_s=time.monotonic() - self.started,
                         utc_end=datetime.now(timezone.utc).isoformat())
        self.row(event=status, quality='summary')
        self.file.close()
        self.closed = True
        self.save_meta()


# Parámetros de calidad, estabilidad y adquisición de la balanza.
@dataclass
class ScaleSettings:
    # La masa nominal documenta el recipiente; NO se resta en vez de medirlo.
    vessel_mass_g: float = 102.4
    presence_threshold_g: float = 100.0
    stability_range_g: float = 1.0

    def validate(self):
        for key, value in asdict(self).items():
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f'{key}: debe ser un número positivo y finito.')
        if self.vessel_mass_g <= self.presence_threshold_g:
            raise ValueError('La masa nominal del vaso debe superar el umbral de presencia.')
        if self.vessel_mass_g > 10000 or self.stability_range_g > 100:
            raise ValueError('Revisa la masa nominal (máx. 10000 g) y estabilidad (máx. 100 g).')
        return self


# Determina una referencia de masa a partir de muestras recientes y estables.
def stable_baseline(samples, now, settings):
    """Ventana de 1 s con >=8 muestras, cobertura >=0.8 s y sin huecos >0.3 s."""
    settings.validate()
    data = [(t, m) for t, m in samples if 0 <= now - t <= 1.1]
    if len(data) < 8 or data[-1][0] - data[0][0] < 0.8:
        raise ValueError('Espera una lectura estable del vaso durante al menos un segundo.')
    if now - data[-1][0] > 0.3 or any(b[0] - a[0] > 0.3 for a, b in zip(data, data[1:])):
        raise ValueError('Las lecturas no son continuas; espera a que se estabilicen.')
    masses = [m for _, m in data]
    if any(not math.isfinite(m) or m <= settings.presence_threshold_g for m in masses):
        raise ValueError(f'Coloca el vaso: la masa debe superar {settings.presence_threshold_g:g} g.')
    if max(masses) - min(masses) > settings.stability_range_g:
        raise ValueError('La masa aún fluctúa: espera a que el vaso y el carro estén quietos.')
    return sum(masses) / len(masses)


# Parámetros de alimentación activa y descarga residual de un ensayo gravimétrico.
@dataclass
class FeedTailPlan:
    target_g: str = '25'
    feed_g_per_turn: str = '1.90885'  # Escala del sensor, ensayo 1.
    residual_g: str = '4.4146'       # Escala del sensor, ensayo 2.
    drain_turns: str = '9'           # Máximo observado: 8.67, redondeado hacia arriba.
    cut_margin_g: str = '0'
    tolerance_g: str = '0.5'
    steps: int = 200
    speed: int = 100
    screw_dir: int = 1
    pre_agitation_cycles: int = 1
    agitator_pwm: int = 150
    agitator_on_ms: int = 5000
    agitator_pause_ms: int = 500
    settle_ms: int = 2500
    feed_limit_multiplier: str = '2'

    def values(self):
        numbers = {}
        for key in ('target_g', 'feed_g_per_turn', 'residual_g', 'drain_turns', 'cut_margin_g',
            'tolerance_g', 'feed_limit_multiplier'):
            try:
                value = float(str(getattr(self, key)).replace(',', '.'))
                if not math.isfinite(value) or not 0 <= value <= 10000:
                    raise ValueError
                numbers[key] = value
            except ValueError:
                raise ValueError(f'{key}: número finito entre 0 y 10000.')
        for key in ('target_g', 'feed_g_per_turn', 'residual_g', 'drain_turns', 'tolerance_g'):
            if numbers[key] <= 0:
                raise ValueError(f'{key}: debe ser positivo.')
        if not 1 <= numbers['feed_limit_multiplier'] <= 5:
            raise ValueError('El multiplicador límite de alimentación debe estar entre 1 y 5.')
        cut = numbers['target_g'] - numbers['residual_g'] - numbers['cut_margin_g']
        if cut <= 0:
            raise ValueError('Objetivo demasiado pequeño para el residual calibrado. Se requiere otra calibración para estas dosis.')
        spr = integer(self.steps, 1, 10000, 'Pasos/vuelta')
        speed = integer(self.speed, 1, 1000, 'Velocidad')
        screw_dir = integer(self.screw_dir, -1, 1, 'Sentido tornillo')
        if screw_dir not in (-1, 1):
            raise ValueError('Sentido tornillo: 1 horario o -1 antihorario.')
        pwm = integer(self.agitator_pwm, 1, 255, 'PWM agitador')
        on = integer(self.agitator_on_ms, 100, 60000, 'Tiempo por sentido agitador (ms)')
        ag_pause = integer(self.agitator_pause_ms, 200, 30000, 'Pausa agitador (ms)')
        settle = integer(self.settle_ms, 1500, 30000, 'Asentamiento (ms)')
        pre_cycles = integer(self.pre_agitation_cycles, 0, 10, 'Ciclos previos de agitación')
        pre_ms = pre_cycles*2*(on + ag_pause)
        feed_turns = cut / numbers['feed_g_per_turn']
        feed_limit = math.ceil((feed_turns*numbers['feed_limit_multiplier'] + 2)*spr)
        tail_steps = math.ceil(numbers['drain_turns']*spr)
        if feed_limit + tail_steps > 1000000:
            raise ValueError('La dosis supera el límite de 1000000 pulsos.')
        estimated_steps = math.ceil(feed_turns*spr)
        return dict(**numbers, cutoff_g=cut, feed_turns_estimate=feed_turns,
                    feed_time_s_estimate=estimated_steps / speed,
                    pre_agitation_cycles=pre_cycles, pre_agitation_ms=pre_ms,
                    total_cutoff_time_s_estimate=pre_ms / 1000 + estimated_steps / speed,
                    feed_limit_steps=feed_limit, tail_steps=tail_steps, steps=spr, speed=speed,
                    screw_dir=screw_dir, agitator_pwm=pwm, agitator_on_ms=on,
                    agitator_pause_ms=ag_pause, settle_ms=settle)

    def command(self):
        v = self.values()
        return 'GDOSE ' + ' '.join(str(v[k]) for k in ('feed_limit_steps', 'tail_steps',
            'speed', 'steps', 'screw_dir', 'agitator_pwm', 'agitator_on_ms', 'agitator_pause_ms', 'pre_agitation_cycles'))


# Carga una referencia experimental para configurar el banco anterior.
def perfil_dosificacion(nombre='ultimo'):
    """Configuración del controlador; independiente del modelo de la planta virtual."""
    if nombre == 'inicial':
        return FeedTailPlan()
    if nombre == 'ultimo':
        return FeedTailPlan(residual_g='11', speed=200, screw_dir=-1, agitator_pwm=255)
    raise ValueError('Perfil de dosificación desconocido.')


# Devuelve la configuración de ensayo de referencia.
def patron_experimental():
    return Pattern(name='Ensayo 20 vueltas · Agitador 5 s + 5 s', steps=200,
                   turns='20', speed=100, pwm=150, on_ms=5000, interval_ms=11000,
                   dc_mode=2, reverse_pause_ms=500, settle_ms=2500)
