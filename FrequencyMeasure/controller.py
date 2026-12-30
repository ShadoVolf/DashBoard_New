import os
import time
import queue
import threading
import datetime

import numpy as np

from .driver import CH3_85_6
from .models import (get_engine, init_db,
                     Measurement, MeasurementPoint, Summary)
from .pdf_report import export_summary_pdf, export_graphs_pdf
from .config import _resolve_path
from .calculations import to_ppm, calc_monotonicity_ppm, calc_outliers
from . import specs


class MeasurementController:
    """Бизнес-логика без зависимостей от GUI.

    Взаимодействие с представлением - через:
      * hooks     (self.on_*)       - уведомления "сделай в UI то-то";
      * providers (self.*_provider) - запросы "дай мне текущее значение поля UI".
    """

    ST_ASK_MCU = 'ASK_MCU'
    ST_WAIT_SIGNAL_LOSS = 'WAIT_SIGNAL_LOSS'
    ST_WAIT_SIGNAL = 'WAIT_SIGNAL'
    ST_MEASURING = 'MEASURING'
    ST_DONE = 'DONE'

    # Цикл «точность настройки при 25°C»: измерение в нормальных
    # условиях, результат — отклонение от НОМИНАЛА (ppm), а не от
    # последней точки. В сводную таблицу и протокол попадает колонкой
    # «25°C, ppm».
    CYCLE_ACCURACY_25 = 'ACCURACY_25'

    # Циклы ТГК (термокомпенсированный кварц): от них берутся
    # макс/мин частота в интервале температур и монотонность.
    TGK_CYCLES = ('MAX_TO_NORMAL', 'MINUS60_TO_NORMAL')

    def __init__(self, cfg):
        self.cfg = cfg
        self.meas_cfg = cfg['measurement']
        self.dev_cfg = cfg['device']
        # Нормы разбраковки берутся из СПЕЦИФИКАЦИИ (см. specs.py),
        # из настроек они убраны. accept_cfg оставлен только как
        # резервное значение порога выбросов, пока спецификация
        # не выбрана.
        self.accept_cfg = cfg.get('acceptance') or {}

        self.state = self.ST_ASK_MCU
        self.current_mcu = None
        self.current_mcu_nominal_khz = None
        self.current_resonator = None
        self.current_cycle = None
        self.selected_resonator = None

        # Спецификация выбранной МСК (specs.SpecInfo или None)
        self.spec_info = None

        self.cur_t = []
        self.cur_f = []
        self.cur_start = None
        self.signal_stable_since = None

        self.measurements = []

        self.device = None
        self.device_lock = threading.Lock()
        self.data_queue = queue.Queue()
        self.worker_stop = threading.Event()
        self.worker_thread = None

        self.engine = None
        self.Session = None

        self.on_log = lambda msg: None
        self.on_state_changed = lambda st: None
        self.on_device_status = lambda text: None
        self.on_mcu_labels = lambda mcu, nominal_khz: None
        self.on_ask_mcu_dialog = lambda: None
        self.on_ask_resonator_dialog = lambda: None
        self.on_measurement_finished = lambda m: None
        self.on_summary_updated = lambda: None
        self.on_plot_refresh = lambda: None
        self.on_plot_live = lambda: None
        self.on_pdf_created = lambda path: None

        self.epsilon_provider = lambda: self.meas_cfg.get('epsilon', 2.0)

    # ----------------------------------------------------------- log
    def log(self, msg):
        ts = datetime.datetime.now().strftime('%H:%M:%S')
        line = f'[{ts}] {msg}'
        print(line, flush=True)
        self.on_log(line)

    # =========================================================== device
    def start_device(self):
        try:
            self.device = CH3_85_6(
                resource=self.dev_cfg.get('resource', 'auto'),
                baudrate=self.dev_cfg.get('baudrate', 9600),
                timeout=self.dev_cfg.get('timeout_ms', 5000),
                verbose=True,
            )
            try:
                idn = self.device.identify()
            except Exception:
                idn = ''
            self.on_device_status(f"OK: {idn}" if idn else "OK")
        except Exception as e:
            self.on_device_status(f"Ошибка: {e}")
            self.device = None

    def start_worker(self):
        self.worker_stop.clear()
        self.worker_thread = threading.Thread(
            target=self._worker_loop, daemon=True)
        self.worker_thread.start()

    def _worker_loop(self):
        gate = self.dev_cfg.get('gate_time', 0.1)
        poll = self.dev_cfg.get('poll_interval', 0.05)
        while not self.worker_stop.is_set():
            if self.device is None:
                time.sleep(0.5)
                continue
            try:
                with self.device_lock:
                    freq = self.device.measure_frequency(gate_time=gate)
                if freq is not None:
                    self.data_queue.put(('freq', time.time(), freq))
                else:
                    self.data_queue.put(('none', time.time(), None))
            except Exception as e:
                self.data_queue.put(('error', time.time(), str(e)))
                time.sleep(0.5)
            time.sleep(poll)

    # =========================================================== state
    def set_state(self, st):
        self.state = st
        self.on_state_changed(st)

    # =========================================================== MCU
    def ask_mcu(self):
        self.on_ask_mcu_dialog()

    def set_mcu(self, mcu, nominal_khz, spec_info=None):
        self.current_mcu = mcu
        self.current_mcu_nominal_khz = nominal_khz
        self.spec_info = spec_info
        self.on_mcu_labels(mcu, nominal_khz)

        self.measurements.clear()
        self.selected_resonator = None
        self.on_summary_updated()
        self.on_plot_refresh()

        self.load_measurements_for_mcu(mcu)

        self.set_state(self.ST_WAIT_SIGNAL)
        self.log(f'МСК: {mcu}, номинал {nominal_khz:.6f} кГц '
                 f'({nominal_khz*1e3:.3f} Гц)')
        if spec_info is not None:
            self.log(f'Спецификация: {spec_info.name} '
                     f'(тип {spec_info.type}); '
                     f'нормы, ppm: {self.norms_str(spec_info)}')

    # =========================================================== спецификация
    def set_spec(self, spec_info):
        """Смена спецификации (в т.ч. ВО ВРЕМЯ замера).

        Номинал берётся из спецификации; точность настройки 25°C
        и выбросы уже сохранённых измерений пересчитываются
        по новым нормам.
        """
        if spec_info is None:
            return
        self.spec_info = spec_info
        if spec_info.nominal_khz:
            self.current_mcu_nominal_khz = spec_info.nominal_khz
        self.recompute_after_spec_change()
        self.on_mcu_labels(self.current_mcu, self.current_mcu_nominal_khz)
        self.on_summary_updated()
        self.on_plot_refresh()
        self.log(f'Спецификация: {spec_info.name} '
                 f'(тип {spec_info.type}), номинал '
                 f'{self.current_mcu_nominal_khz:.6f} кГц; '
                 f'нормы, ppm: {self.norms_str(spec_info)}')

    def recompute_after_spec_change(self):
        """Пересчёт метрик, зависящих от спецификации."""
        nominal_hz = (self.current_mcu_nominal_khz or 0) * 1e3
        thr = self.outlier_threshold_ppm()
        for m in self.measurements:
            m['nominal_khz'] = self.current_mcu_nominal_khz
            if not m.get('f'):
                continue
            freqs = np.asarray(m['f'], dtype=float)
            ref = m.get('ref_hz') or (float(freqs[-1])
                                     if len(freqs) else 0.0)
            m['max_outlier_ppm'] = calc_outliers(
                freqs, ref, threshold_ppm=thr)
            if m.get('cycle') == self.CYCLE_ACCURACY_25 \
                    and nominal_hz > 0:
                w = int(self.meas_cfg.get('epsilon_window', 15))
                tail = freqs[-w:] if len(freqs) >= w else freqs
                m['accuracy_25_ppm'] = to_ppm(float(np.mean(tail)),
                                              nominal_hz)

    @staticmethod
    def norms_str(spec_info):
        """Человекочитаемые нормы разбраковки спецификации."""
        if spec_info is None or not spec_info.norms:
            return '—'
        parts = []
        labels = {'accuracy_25': 'точность 25°C',
                  'fmax': 'Fmax', 'fmin': 'Fmin',
                  'mono': 'монотонность'}
        for key, (lo, hi) in spec_info.norms.items():
            fmt = (lambda v: ('—' if abs(v) >= 1e11 else f'{v:g}'))
            parts.append(f"{labels.get(key, key)} {fmt(lo)}…{fmt(hi)}")
        return '; '.join(parts)

    def outlier_threshold_ppm(self):
        """Порог выбросов (скачков) — норма монотонности из
        спецификации; без спецификации — резервное значение."""
        if self.spec_info:
            mono = self.spec_info.norms.get('mono')
            if mono:
                return float(mono[1])
        return float(self.accept_cfg.get('outlier_threshold_ppm', 20.0))

    # ---------- БД: спецификации и МСК (обёртки для GUI) ----------
    def load_spec_types(self):
        try:
            return specs.list_resonator_types()
        except Exception as e:
            self.log(f'БД (типы резонаторов): {e}')
            return []

    def load_spec_names(self, resonator_type):
        try:
            return specs.list_spec_names(resonator_type)
        except Exception as e:
            self.log(f'БД (спецификации): {e}')
            return []

    def load_spec_info(self, spec_name):
        try:
            return specs.load_spec(spec_name)
        except Exception as e:
            self.log(f'БД (спецификация {spec_name}): {e}')
            return None

    def search_msk(self, partial):
        try:
            return specs.search_msk_by_partial(partial)
        except Exception as e:
            self.log(f'БД (поиск МСК): {e}')
            return []

    def resolve_barcode(self, code):
        """Штрих-код (ID) МСК → {'msk', 'spec_names'} или None."""
        try:
            rec = specs.find_msk_by_barcode(code)
            if rec is None:
                self.log(f'МСК со штрих-кодом {code} не найдена')
                return None
            spec_names = specs.suggest_specs_for_msk(
                rec['name'], barcode=rec['barcode'])
            return {'msk': rec['name'], 'spec_names': spec_names}
        except Exception as e:
            self.log(f'БД (штрих-код): {e}')
            return None

    def suggest_specs_for_msk(self, msk_name):
        """Автоподбор спецификаций по номеру МСК."""
        try:
            return specs.suggest_specs_for_msk(msk_name)
        except Exception as e:
            self.log(f'БД (подбор спецификации): {e}')
            return []

    # =========================================================== resonator
    def request_resonator(self):
        self.on_ask_resonator_dialog()

    def begin_measurement(self, resonator, cycle):
        self.current_resonator = resonator
        self.current_cycle = cycle
        self.cur_t = []
        self.cur_f = []
        self.cur_start = time.time()
        self.set_state(self.ST_MEASURING)
        self.on_plot_refresh()
        self.log(f'Старт: МСК={self.current_mcu}, '
                 f'рез={resonator}, цикл={cycle}')

    def finish_measurement(self, reason='epsilon'):
        if not self.cur_f:
            self.set_state(self.ST_WAIT_SIGNAL)
            return

        freqs = np.array(self.cur_f)
        times = np.array(self.cur_t)
        nominal_hz = self.current_mcu_nominal_khz * 1e3

        # Опорная частота - последняя точка измерения.
        ref_hz = float(freqs[-1])
        if ref_hz <= 0:
            ref_hz = nominal_hz

        max_f = float(np.max(freqs))
        min_f = float(np.min(freqs))
        max_ppm = to_ppm(max_f, ref_hz)
        min_ppm = to_ppm(min_f, ref_hz)

        mono_ppm = calc_monotonicity_ppm(freqs, ref_hz)
        max_outlier_ppm = calc_outliers(
            freqs, ref_hz,
            threshold_ppm=self.outlier_threshold_ppm())

        # Точность настройки при 25°C: отклонение стабильного значения
        # от НОМИНАЛА МСК. Усредняем хвост измерения (окно epsilon) —
        # измерение и так останавливается по критерию стабильности.
        accuracy_25_ppm = None
        if self.current_cycle == self.CYCLE_ACCURACY_25 \
                and nominal_hz > 0:
            w = int(self.meas_cfg.get('epsilon_window', 15))
            tail = freqs[-w:] if len(freqs) >= w else freqs
            f25 = float(np.mean(tail))
            accuracy_25_ppm = to_ppm(f25, nominal_hz)

        m = {
            'mcu': self.current_mcu,
            'resonator': self.current_resonator,
            'cycle': self.current_cycle,
            'nominal_khz': self.current_mcu_nominal_khz,
            'ref_hz': ref_hz,
            't': times.tolist(),
            'f': freqs.tolist(),
            'f_ppm': [to_ppm(v, ref_hz) for v in freqs],
            'max': max_f, 'min': min_f,
            'max_ppm': max_ppm, 'min_ppm': min_ppm,
            'mono_ppm': mono_ppm,
            'max_outlier_ppm': max_outlier_ppm,
            'accuracy_25_ppm': accuracy_25_ppm,
            'start': datetime.datetime.fromtimestamp(self.cur_start),
            'end': datetime.datetime.now(),
            'reason': reason,
        }
        self.measurements.append(m)
        self.on_summary_updated()

        self.selected_resonator = m['resonator']
        self.signal_stable_since = None
        self.set_state(self.ST_WAIT_SIGNAL_LOSS)
        self.on_plot_refresh()
        self.log(f'Измерение завершено ({reason}), опора: '
                 f'{ref_hz:.3f} Гц ({ref_hz / 1e3:.6f} кГц)')
        self.on_measurement_finished(m)

    # =========================================================== queue
    def process_queue(self):
        try:
            while True:
                kind, ts, val = self.data_queue.get_nowait()
                if kind in ('freq', 'none'):
                    self.handle_freq(ts, val)
                elif kind == 'error':
                    self.log(f'Ошибка драйвера: {val}')
        except queue.Empty:
            pass

    def handle_freq(self, ts, freq):
        min_f = self.meas_cfg['min_frequency']
        signal_present = freq is not None and freq >= min_f

        if self.state == self.ST_WAIT_SIGNAL_LOSS:
            if not signal_present:
                self.signal_stable_since = None
                self.set_state(self.ST_WAIT_SIGNAL)

        if self.state == self.ST_WAIT_SIGNAL:
            if signal_present:
                if self.signal_stable_since is None:
                    self.signal_stable_since = ts
                elif (ts - self.signal_stable_since) >= \
                        self.meas_cfg['signal_stable_time']:
                    self.signal_stable_since = None
                    self.request_resonator()
            else:
                self.signal_stable_since = None

        if self.state == self.ST_MEASURING:
            if not signal_present:
                self.finish_measurement('signal_lost')
                return
            if self.cur_start is None:
                self.cur_start = ts
            t = ts - self.cur_start
            self.cur_t.append(t)
            self.cur_f.append(freq)

            nominal_hz = self.current_mcu_nominal_khz * 1e3
            eps_ppm = self.epsilon_provider()
            eps_hz = abs(eps_ppm) * nominal_hz / 1e6

            w = self.meas_cfg['epsilon_window']
            min_dur = self.meas_cfg['min_duration']
            max_dur = self.meas_cfg['max_duration']
            if t >= max_dur:
                self.finish_measurement('max_duration')
                return
            if t >= min_dur and len(self.cur_f) >= w:
                recent = self.cur_f[-w:]
                if (max(recent) - min(recent)) < eps_hz:
                    self.finish_measurement('epsilon')
                    return

            self.on_plot_live()

    # =========================================================== summary
    def calc_status(self, row):
        """Разбраковка по нормам СПЕЦИФИКАЦИИ (ppm).

        Точность настройки при 25°C — по норме точности настройки;
        макс./мин. частота в интервале температур — по нормам
        Fmax/Fmin; монотонность и скачки (выбросы) — по норме
        монотонности. Без выбранной спецификации статус не
        определяется (нормы из настроек убраны).
        """
        spec = self.spec_info
        if spec is None or not spec.norms:
            return '—'
        ok = True

        n = spec.norms.get('accuracy_25')
        acc = row.get('accuracy_25_ppm')
        if n and acc is not None:
            ok = ok and (n[0] <= acc <= n[1])

        n = spec.norms.get('fmax')
        if n and row['max_ppm'] is not None:
            ok = ok and (n[0] <= row['max_ppm'] <= n[1])

        n = spec.norms.get('fmin')
        if n and row['min_ppm'] is not None:
            ok = ok and (n[0] <= row['min_ppm'] <= n[1])

        n = spec.norms.get('mono')
        if n:
            # Монотонность и СКАЧКИ — по норме монотонности
            mono = row['monotonicity_ppm']
            if mono is not None:
                ok = ok and (mono <= n[1])
                if n[0] > 0:
                    ok = ok and (mono >= n[0])
            mo = row.get('max_outlier_ppm', 0.0) or 0.0
            ok = ok and (mo <= n[1])

        return 'Годен' if ok else 'Брак'

    def build_summary_rows(self):
        groups = {}
        for m in self.measurements:
            key = (m['mcu'], m['resonator'])
            g = groups.setdefault(key, {
                'mcu': m['mcu'],
                'resonator': m['resonator'],
                'nominal_khz': m['nominal_khz'],
                'max_ppm': None,
                'min_ppm': None,
                'mono_ppm': [],
                'max_outlier_ppm': 0.0,
                'cycles_count': 0,
                'accuracy_25': [],
            })
            if m.get('cycle') == self.CYCLE_ACCURACY_25:
                # Цикл «точность настройки 25°C»: в макс/мин и
                # монотонность не идёт — только в отдельную колонку.
                if m.get('accuracy_25_ppm') is not None:
                    g['accuracy_25'].append(m['accuracy_25_ppm'])
                continue
            if g['max_ppm'] is None or (m['max_ppm'] or 0) > g['max_ppm']:
                g['max_ppm'] = m['max_ppm'] or 0.0
            if g['min_ppm'] is None or (m['min_ppm'] or 0) < g['min_ppm']:
                g['min_ppm'] = m['min_ppm'] or 0.0
            g['mono_ppm'].append(m['mono_ppm'] or 0.0)
            g['max_outlier_ppm'] = max(g['max_outlier_ppm'],
                                       m.get('max_outlier_ppm', 0.0) or 0.0)
            g['cycles_count'] += 1

        rows = []
        for g in groups.values():
            row = {
                'mcu': g['mcu'],
                'resonator': g['resonator'],
                'nominal_khz': g['nominal_khz'],
                'max_ppm': g['max_ppm'],
                'min_ppm': g['min_ppm'],
                'monotonicity_ppm': (float(np.mean(g['mono_ppm']))
                                     if g['mono_ppm'] else 0.0),
                'max_outlier_ppm': g['max_outlier_ppm'],
                'cycles_count': g['cycles_count'],
                'accuracy_25_ppm': (float(np.mean(g['accuracy_25']))
                                    if g['accuracy_25'] else None),
            }
            row['status'] = self.calc_status(row)
            rows.append(row)
        rows.sort(key=lambda r: r['resonator'])
        return rows

    def rename_resonator(self, old, new):
        if not new or new == old:
            return False
        for m in self.measurements:
            if m['mcu'] == self.current_mcu and m['resonator'] == old:
                m['resonator'] = new
        if self.selected_resonator == old:
            self.selected_resonator = new
        self.on_summary_updated()
        self.on_plot_refresh()
        return True

    def delete_resonator(self, resonator, delete_from_db=True):
        """Удаляет все измерения резонатора из памяти (и из БД).

        Во время активного измерения удаляемый резонатор удалить
        нельзя — сначала дождитесь завершения или пропустите его.
        """
        if not resonator:
            return False
        if self.state == self.ST_MEASURING \
                and resonator == self.current_resonator:
            self.log('Идёт измерение — удаление текущего резонатора '
                     'заблокировано')
            return False

        before = len(self.measurements)
        self.measurements = [
            m for m in self.measurements
            if not (m['mcu'] == self.current_mcu
                    and m['resonator'] == resonator)]
        deleted = before - len(self.measurements)

        db_deleted = 0
        if deleted and delete_from_db and self.current_mcu:
            try:
                session = self.ensure_db()
                try:
                    recs = (session.query(Measurement)
                            .filter_by(mcu_number=self.current_mcu,
                                       resonator_number=resonator).all())
                    db_deleted = len(recs)
                    for rec in recs:
                        session.delete(rec)   # точки удалятся каскадом
                    (session.query(Summary)
                     .filter_by(mcu_number=self.current_mcu,
                                resonator_number=resonator)
                     .delete(synchronize_session=False))
                    session.commit()
                finally:
                    session.close()
            except Exception as e:
                self.log(f'Ошибка удаления из БД: {e}')

        if self.selected_resonator == resonator:
            self.selected_resonator = None
        self.on_summary_updated()
        self.on_plot_refresh()
        self.log(f'Резонатор {resonator}: удалено измерений {deleted}'
                 + (f', записей в БД: {db_deleted}' if db_deleted else ''))
        return deleted > 0

    # =========================================================== DB
    def ensure_db(self):
        if self.engine is None:
            self.engine = get_engine(self.cfg['database'])
            self.Session = init_db(self.engine)
        return self.Session()

    def load_measurements_for_mcu(self, mcu):
        self.log(f'Загрузка из БД: МСК="{mcu}"')
        try:
            session = self.ensure_db()
        except Exception as e:
            self.log(f'БД недоступна: {e}')
            return
        try:
            try:
                recs = (session.query(Measurement)
                        .filter_by(mcu_number=mcu).all())
            except Exception as e:
                self.log(f'ОШИБКА query(Measurement): {e}')
                return

            self.log(f'Найдено записей Measurement: {len(recs)}')

            loaded = []
            for rec in recs:
                try:
                    pts = (session.query(MeasurementPoint)
                           .filter_by(measurement_id=rec.id)
                           .order_by(MeasurementPoint.t).all())
                except Exception as e:
                    self.log(f'ОШИБКА query(MeasurementPoint) '
                             f'для id={rec.id}: {e}')
                    continue

                nominal_khz = rec.nominal_khz
                if nominal_khz is None or nominal_khz <= 0:
                    nominal_khz = self.current_mcu_nominal_khz or 0
                nominal_hz = nominal_khz * 1e3

                t_list, f_list = [], []
                for p in pts:
                    if p.t is None:
                        continue
                    if p.ppm is not None and nominal_hz > 0:
                        f_hz = nominal_hz * (1.0 + float(p.ppm) / 1e6)
                    elif p.frequency is not None:
                        f_hz = float(p.frequency)
                    else:
                        continue
                    t_list.append(float(p.t))
                    f_list.append(f_hz)

                if f_list:
                    ref_hz = float(f_list[-1])
                else:
                    ref_hz = nominal_hz

                if f_list and ref_hz > 0:
                    freqs_np = np.array(f_list, dtype=float)
                    ppm_list = [to_ppm(v, ref_hz) for v in freqs_np]
                    max_ppm = to_ppm(float(np.max(freqs_np)), ref_hz)
                    min_ppm = to_ppm(float(np.min(freqs_np)), ref_hz)
                    mono_ppm = calc_monotonicity_ppm(freqs_np, ref_hz)
                    max_outlier_ppm = calc_outliers(
                        freqs_np, ref_hz,
                        threshold_ppm=self.outlier_threshold_ppm())
                    max_f = float(np.max(freqs_np))
                    min_f = float(np.min(freqs_np))
                else:
                    ppm_list = []
                    max_ppm = rec.max_ppm
                    min_ppm = rec.min_ppm
                    mono_ppm = rec.monotonicity_ppm or 0.0
                    max_outlier_ppm = (getattr(rec, 'max_outlier_ppm', 0.0)
                                       or 0.0)
                    max_f = rec.max_freq
                    min_f = rec.min_freq

                loaded.append({
                    'mcu': rec.mcu_number,
                    'resonator': rec.resonator_number,
                    'cycle': rec.cycle_type,
                    'nominal_khz': nominal_khz,
                    'ref_hz': ref_hz,
                    't': t_list,
                    'f': f_list,
                    'f_ppm': ppm_list,
                    'max': max_f,
                    'min': min_f,
                    'max_ppm': max_ppm,
                    'min_ppm': min_ppm,
                    'mono_ppm': mono_ppm,
                    'max_outlier_ppm': max_outlier_ppm,
                    'accuracy_25_ppm': (getattr(rec, 'accuracy_25_ppm', None)
                                        if rec.cycle_type ==
                                        self.CYCLE_ACCURACY_25 else None),
                    'start': rec.start_time,
                    'end': rec.end_time,
                    'reason': 'loaded_from_db',
                })

            self.measurements = loaded
            self.on_summary_updated()
            self.on_plot_refresh()
            self.log(f'Итого загружено: {len(loaded)} измерений для МСК {mcu} '
                     f'(Гц восстановлены из ppm, метрики - от последней точки)')
        except Exception as e:
            import traceback
            self.log(f'Ошибка загрузки из БД: {e}')
            traceback.print_exc()
        finally:
            session.close()

    def save_to_db(self, epsilon_value):
        if not self.measurements:
            self.log('Нет данных для сохранения')
            return
        if self.current_mcu is None:
            self.log('МСК не задан')
            return
        try:
            session = self.ensure_db()
            saved = 0
            updated = 0

            for m in self.measurements:
                ref_hz = m.get('ref_hz')
                if not ref_hz or ref_hz <= 0:
                    if m.get('f'):
                        ref_hz = float(m['f'][-1])
                    else:
                        ref_hz = (m.get('nominal_khz') or 0) * 1e3

                existing = (session.query(Measurement)
                            .filter_by(mcu_number=m['mcu'],
                                       resonator_number=m['resonator'],
                                       cycle_type=m['cycle']).first())

                if existing is None:
                    rec = Measurement(
                        mcu_number=m['mcu'],
                        resonator_number=m['resonator'],
                        cycle_type=m['cycle'],
                        nominal_khz=m['nominal_khz'],
                        start_time=m['start'],
                        end_time=m['end'],
                        max_freq=m['max'],
                        min_freq=m['min'],
                        max_ppm=m['max_ppm'],
                        min_ppm=m['min_ppm'],
                        monotonicity_ppm=m['mono_ppm'],
                        max_outlier_ppm=m.get('max_outlier_ppm', 0.0),
                        accuracy_25_ppm=m.get('accuracy_25_ppm'),
                        epsilon=epsilon_value,
                        points_count=len(m['t']),
                    )
                    session.add(rec)
                    session.flush()

                    pts = [MeasurementPoint(
                        measurement_id=rec.id,
                        t=t, frequency=f,
                        ppm=(to_ppm(f, ref_hz) if ref_hz > 0 else 0.0))
                        for t, f in zip(m['t'], m['f'])]
                    session.add_all(pts)
                    saved += 1
                else:
                    existing.nominal_khz = m['nominal_khz']
                    existing.max_freq = m['max']
                    existing.min_freq = m['min']
                    existing.max_ppm = m['max_ppm']
                    existing.min_ppm = m['min_ppm']
                    existing.monotonicity_ppm = m['mono_ppm']
                    existing.max_outlier_ppm = m.get('max_outlier_ppm', 0.0)
                    existing.accuracy_25_ppm = m.get('accuracy_25_ppm')
                    existing.points_count = len(m['t'])

                    (session.query(MeasurementPoint)
                     .filter_by(measurement_id=existing.id)
                     .delete(synchronize_session=False))
                    pts = [MeasurementPoint(
                        measurement_id=existing.id,
                        t=t, frequency=f,
                        ppm=(to_ppm(f, ref_hz) if ref_hz > 0 else 0.0))
                        for t, f in zip(m['t'], m['f'])]
                    session.add_all(pts)
                    updated += 1

            rows = self.build_summary_rows()
            for r in rows:
                s_rec = (session.query(Summary)
                         .filter_by(mcu_number=r['mcu'],
                                    resonator_number=r['resonator']).first())
                if s_rec is None:
                    s_rec = Summary(mcu_number=r['mcu'],
                                    resonator_number=r['resonator'])
                    session.add(s_rec)
                s_rec.nominal_khz = r['nominal_khz']
                s_rec.max_ppm = r['max_ppm']
                s_rec.min_ppm = r['min_ppm']
                s_rec.monotonicity_ppm = r['monotonicity_ppm']
                s_rec.cycles_count = r['cycles_count']
                s_rec.updated_at = datetime.datetime.utcnow()
                s_rec.max_outlier_ppm = r.get('max_outlier_ppm', 0.0)
                s_rec.accuracy_25_ppm = r.get('accuracy_25_ppm')

            session.commit()
            session.close()
            self.log(f'Сохранено в БД: {saved} новых, {updated} обновлено, '
                     f'сводных записей: {len(rows)} '
                     f'(ppm относительно последней точки)')
        except Exception as e:
            import traceback
            self.log(f'Ошибка БД: {e}')
            traceback.print_exc()

    # =========================================================== PDF
    def export_summary(self):
        out_dir = _resolve_path(self.cfg['pdf']['output_dir'])
        os.makedirs(out_dir, exist_ok=True)
        fname = (f"summary_{self.current_mcu or 'MCU'}_"
                 f"{datetime.datetime.now():%Y%m%d_%H%M%S}.pdf")
        path = os.path.join(out_dir, fname)
        rows = self.build_summary_rows()
        export_summary_pdf(path,
                           self.current_mcu or '-',
                           self.current_mcu_nominal_khz or 0.0,
                           rows,
                           self.cfg['pdf'].get('font_path', ''),
                           spec_info=self.spec_info)
        self.log(f'PDF сохранён: {path}')
        self.on_pdf_created(path)

    def export_graphs(self, data):
        out_dir = _resolve_path(self.cfg['pdf']['output_dir'])
        os.makedirs(out_dir, exist_ok=True)
        fname = (f"graphs_{self.current_mcu or 'MCU'}_"
                 f"{datetime.datetime.now():%Y%m%d_%H%M%S}.pdf")
        path = os.path.join(out_dir, fname)
        export_graphs_pdf(path, data,
                          self.cfg['pdf'].get('font_path', ''))
        self.log(f'PDF сохранён: {path} ({len(data)} графиков)')
        self.on_pdf_created(path)

    # =========================================================== shutdown
    def shutdown(self):
        self.worker_stop.set()
        if self.device:
            try:
                with self.device_lock:
                    self.device.close()
            except Exception:
                pass