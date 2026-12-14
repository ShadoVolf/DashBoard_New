"""
Интеграционные тесты (на стабах) обработчика Auto_Protocol.processor.

Проверяется маршрутизация parтий файла по позициям задания:
  * _job_items — разбор позиций из БД и legacy-режим без позиций;
  * run_job    — обрабатываются только партии из позиций задания
                 (в legacy-режиме — все), контрольные партии (K.O.)
                 идут в _process_control_slot, обычные — в _process_slot;
  * _process_slot — несколько спецификаций позиции, МСК задан/авто;
  * _apply_numbers — точная карта номеров «позиция: номер».

DearPyGui / БД / Temperature_Measure подменяются лёгкими стабами
(подход как в tests/test_spec_selection.py), реальные модули не нужны.
"""
import sys
import types
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# Стабы тяжёлых зависимостей (до импорта Auto_Protocol)
# ---------------------------------------------------------------------------
def _mod(name, **attrs):
    module = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(module, key, value)
    sys.modules[name] = module
    return module


class _LoginUser:
    login = ['u', 'p', 'r', 'Фамилия', 'i', 'Имя', 'role', 'full']


# sqlalchemy / Options (для Auto_Protocol.db и загружаемых позже модулей).
# Установка «если модуля нет — создать, иначе дополнить недостающими
# именами»: при совместном запуске с tests/test_spec_selection.py их
# стаб Options (с протоколом _fast) остаётся тем же объектом, и их
# тесты, переключающие режим поиска спецификаций, продолжают работать.
def _ensure_mod(name, **attrs):
    module = sys.modules.get(name)
    if module is None:
        module = types.ModuleType(name)
        sys.modules[name] = module
    for key, value in attrs.items():
        if not hasattr(module, key):
            setattr(module, key, value)
    return module


_ensure_mod('sqlalchemy', create_engine=lambda *a, **k: None,
            text=lambda s: s)

_ensure_mod('Options',
            get_connection_string=lambda: 'sqlite:///:memory:',
            get_shared_engine=lambda *a, **k: None,
            get_current_date=lambda: '2026-12-13',
            get_current_datetime=lambda: '2026-12-13 00:00:00',
            get_current_time=lambda: '00:00:00',
            get_measure_protokol_path=lambda: '',
            get_app_directory=lambda: str(ROOT),
            get_app_settings_path=lambda: str(ROOT / 'app_settings.json'),
            load_app_settings=lambda force=False: {},
            is_ai_spec_enabled=lambda: False)
_opt = sys.modules['Options']
if not hasattr(_opt, '_fast'):
    _opt._fast = True
if not hasattr(_opt, 'is_fast_spec_search_enabled'):
    _opt.is_fast_spec_search_enabled = \
        lambda: bool(getattr(sys.modules['Options'], '_fast', True))
if not hasattr(_opt, 'set_fast_spec_search'):
    _opt.set_fast_spec_search = \
        lambda v: setattr(sys.modules['Options'], '_fast', bool(v)) or True


class _UiThemeStub:
    @staticmethod
    def color_for(role):
        return (255, 255, 255, 255)

    @staticmethod
    def bind_primary(tag):
        pass

    @staticmethod
    def bind_danger(tag):
        pass

    @staticmethod
    def bind(tag):
        pass

    @staticmethod
    def register_text(tag, role='text'):
        pass


# dearpygui (для Auto_Protocol.ui через __init__)
_dpg_mod = _mod('dearpygui')
_mod('dearpygui.dearpygui', does_item_exist=lambda t: False)
_mod('theme_settings', ui_theme=_UiThemeStub)


# Authorization / Temperature_Measure (для processor и ui)
_auth = _mod('Authorization')
_mod('Authorization.Login', LoginUser=_LoginUser)


class _MeasureData:
    measure_file = {}
    spc_select_data = pd.DataFrame()
    numbers_select_dict = {}
    msk = {}
    etalon_type = {}
    etalon = {}
    measure_id = {}
    measure_id_otk = {}
    measure_save = {}
    measure_save_otk = {}
    measure_print = {}
    measure_print_otk = {}
    measure_data = {}
    slot_count = 0
    active_slot_number = None


_tm = _mod('Temperature_Measure')
_mod('Temperature_Measure.measure_data_class', MEASURE_DATA=_MeasureData)
_mod('Temperature_Measure.Analyze_Data',
     load_measure_file_data=lambda inf: None,
     get_file_inf_KH7700=lambda fid, arch: None,
     get_file_inf_TTS100=lambda fid, arch: None,
     get_file_inf_W2200=lambda fid, arch: None,
     get_file_inf_TCH2200=lambda fid, arch: None,
     build_spc_combo_list=lambda row: ['АВТО-СПЦ'])
_mod('Temperature_Measure.Load_Data',
     fill_numbers=lambda *a, **k: None,
     load_numbers_list=lambda slot: pd.DataFrame(),
     test_numbers_dataframe=lambda slot: None,
     generate_msk_name=lambda: '010101_0001',
     get_resonator_spc_psi_data=lambda name: None)
_mod('Temperature_Measure.Control_RK',
     load_control_rk=lambda *a: None,
     load_control_rk_numbers=lambda slot=None: ([], pd.DataFrame()),
     is_numbers_in_db=lambda slot: None,
     find_control_spec=lambda nom: [])
_mod('Temperature_Measure.Make_Measure',
     process_measure=lambda slot: None)
_mod('Temperature_Measure.Report',
     create_protocol=lambda *a, **k: None,
     generate_pdf=lambda *a, **k: None,
     open_pdf=lambda path: None,
     generate_filename=lambda mid, **k: str(mid))
_mod('Temperature_Measure.File_Select',
     get_machine_types_list=lambda: ['ТЧХ2200-1', 'ТЧХ2200-2'])

from Auto_Protocol import constants as C  # noqa: E402
from Auto_Protocol import processor  # noqa: E402
from Auto_Protocol import db as ap_db  # noqa: E402


# ---------------------------------------------------------------------------
# Фикстуры: записи лога и БД-стабы
# ---------------------------------------------------------------------------
LOG = []


def _fake_log(message, job_id=None, operator=None, level='INFO'):
    LOG.append((level, str(message)))


def _items_df(rows):
    return pd.DataFrame(rows, columns=[
        'ID', 'Job_ID', 'Slot_Num', 'Is_Control', 'Msk_Name', 'Spc_List',
        'Numbers_Str', 'Numbers_Map', 'Circle_Name', 'Hide_Load_Cap',
        'Start_Pos', 'End_Pos'])


class BaseProcessorTest(unittest.TestCase):
    def setUp(self):
        LOG.clear()
        self._old = {name: getattr(ap_db, name) for name in
                     ('log_message', 'list_job_items', 'update_job')}
        ap_db.log_message = _fake_log
        ap_db.update_job = lambda job_id, **fields: None
        # аккуратно подменяем db внутри processor (тот же объект модуля)
        self._old_proc = {
            'load_measure_file_data': processor.load_measure_file_data,
            '_save_and_print': processor._save_and_print,
        }

    def tearDown(self):
        for name, value in self._old.items():
            setattr(ap_db, name, value)
        for name, value in self._old_proc.items():
            setattr(processor, name, value)

    # --- подготовка окружения run_job ------------------------------------
    @staticmethod
    def _prepare_run(slots_count=3):
        processor.MEASURE_DATA.measure_file = {
            'Machine_Type': 'KH7700', 'Archive': 0, 'Configuration': None,
        }
        processor.MEASURE_DATA.measure_data = {}
        processor.MEASURE_DATA.slot_count = 0

        def _load(inf):
            processor.MEASURE_DATA.measure_file = {
                'Machine_Type': 'KH7700', 'Archive': 0,
            }
            return None

        processor.load_measure_file_data = _load
        file_data = pd.DataFrame(
            [{'Номинал': 22e6, 'Position_str': 'A1..A24'}] * slots_count)
        processor._GET_FILE_INF['KH7700'] = lambda fid, arch: file_data

    def _run(self, job, slots_count=3, processed=None, controls=None):
        """run_job с подменённой обработкой партий (запись вызовов)."""
        processed = processed if processed is not None else []
        controls = controls if controls is not None else []

        self._prepare_run(slots_count)

        def _slot(job, slot, row, psi_type, machine_type, item=None):
            processed.append((slot, item))

        def _control(job, slot, row, psi_type, machine_type):
            controls.append(slot)

        def _save(job, psi_type, output_mode):
            return ['p1.pdf'], ['t1.pdf']

        old_slot = processor._process_slot
        old_control = processor._process_control_slot
        old_save = processor._save_and_print
        processor._process_slot = _slot
        processor._process_control_slot = _control
        processor._save_and_print = _save
        try:
            processor.run_job(job, {'File_ID': '77', 'FileName': 'F.DAT',
                                    'Date': '2026-12-13'})
        finally:
            processor._process_slot = old_slot
            processor._process_control_slot = old_control
            processor._save_and_print = old_save
        return processed, controls


# ---------------------------------------------------------------------------
# _job_items: разбор позиций и legacy-режим
# ---------------------------------------------------------------------------
class JobItemsParsingTests(BaseProcessorTest):
    def test_legacy_job_without_items(self):
        ap_db.list_job_items = lambda job_id: pd.DataFrame()
        job = {'ID': 1, 'Spc_Name': 'СПЦ-1', 'Numbers_Str': 'T0001',
               'Circle_Name': None, 'Hide_Load_Cap': None,
               'Start_Pos': None, 'End_Pos': None}
        items, explicit = processor._job_items(job)
        self.assertFalse(explicit)
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]['legacy'])
        self.assertEqual(items[0]['spc_list'], ['СПЦ-1'])

    def test_items_parsed_from_db(self):
        ap_db.list_job_items = lambda job_id: _items_df([
            (1, 10, 2, 1, None, None, None, None, None, None, None, None),
            (2, 10, 1, 0, '24-2501', 'СПЦ-1; СПЦ-2', 'T0001',
             'A1:T0001,A2:T0002', 'A', None, None, None),
        ])
        items, explicit = processor._job_items({'ID': 10})
        self.assertTrue(explicit)
        self.assertEqual([it['slot'] for it in items], [1, 2])
        self.assertEqual(items[0]['spc_list'], ['СПЦ-1', 'СПЦ-2'])
        self.assertEqual(items[0]['numbers'], 'T0001')
        self.assertEqual(items[0]['numbers_map'],
                         {'A1': 'T0001', 'A2': 'T0002'})
        self.assertEqual(items[0]['msk'], '24-2501')
        self.assertTrue(items[1]['control'])
        self.assertFalse(items[0]['control'])

    def test_db_error_falls_back_to_legacy(self):
        def _boom(job_id):
            raise RuntimeError('no table')

        ap_db.list_job_items = _boom
        items, explicit = processor._job_items({'ID': 5, 'Spc_Name': None})
        self.assertFalse(explicit)
        self.assertEqual(items[0]['spc_list'], [])


# ---------------------------------------------------------------------------
# run_job: маршрутизация партий
# ---------------------------------------------------------------------------
class RunJobRoutingTests(BaseProcessorTest):
    def _base_job(self):
        return {'ID': 10, 'Operator': 'Иванов И', 'Psi_Type': 'ПСИ',
                'Output_Mode': 'file', 'Control_Slots': None}

    def test_explicit_items_skip_undeclared_slots(self):
        ap_db.list_job_items = lambda job_id: _items_df([
            (1, 10, 1, 0, None, 'СПЦ-1', None, None, None, None, None, None),
            (2, 10, 3, 0, None, 'СПЦ-2', None, None, None, None, None, None),
        ])
        processed, controls = self._run(self._base_job(), slots_count=3)
        self.assertEqual([p[0] for p in processed], ['1', '3'])
        self.assertEqual(controls, [])
        self.assertTrue(any('пропущена' in msg for _, msg in LOG))

    def test_control_item_routed_to_control(self):
        ap_db.list_job_items = lambda job_id: _items_df([
            (1, 10, 1, 0, None, 'СПЦ-1', None, None, None, None, None, None),
            (2, 10, 2, 1, None, None, None, None, None, None, None, None),
        ])
        processed, controls = self._run(self._base_job(), slots_count=2)
        self.assertEqual([p[0] for p in processed], ['1'])
        self.assertEqual(controls, ['2'])

    def test_legacy_job_processes_all_slots(self):
        ap_db.list_job_items = lambda job_id: pd.DataFrame()
        job = self._base_job()
        job.update({'Spc_Name': 'СПЦ-9'})
        processed, controls = self._run(job, slots_count=3)
        self.assertEqual([p[0] for p in processed], ['1', '2', '3'])
        # всем слотам передаётся одна legacy-позиция с полями задания
        self.assertTrue(all(p[1]['legacy'] for p in processed))
        self.assertEqual(processed[0][1]['spc_list'], ['СПЦ-9'])

    def test_declared_slot_out_of_range_fails(self):
        ap_db.list_job_items = lambda job_id: _items_df([
            (1, 10, 9, 0, None, 'СПЦ-1', None, None, None, None, None, None),
        ])
        with self.assertRaises(ValueError):
            self._run(self._base_job(), slots_count=3)

    def test_done_writes_protocol_and_temp_files(self):
        ap_db.list_job_items = lambda job_id: _items_df([
            (1, 10, 1, 0, None, 'СПЦ-1', None, None, None, None, None, None),
        ])
        updates = {}
        ap_db.update_job = lambda job_id, **fields: updates.update(fields)
        self._run(self._base_job(), slots_count=1)
        self.assertEqual(updates.get('Status'), C.ST_DONE)
        self.assertEqual(updates.get('Protocol_File'), 'p1.pdf')
        self.assertEqual(updates.get('Temp_Print_File'), 't1.pdf')


# ---------------------------------------------------------------------------
# _process_slot: спецификации позиции и МСК
# ---------------------------------------------------------------------------
class ProcessSlotTests(BaseProcessorTest):
    def setUp(self):
        super().setUp()
        self._calls = {'spc': [], 'msk': [], 'process': []}
        self._old_ld = processor.load_numbers_list
        processor.MEASURE_DATA.add_spc_to_list = \
            lambda slot, spc: self._calls['spc'].append((slot, spc))
        processor.MEASURE_DATA.add_msk = \
            lambda slot, msk: self._calls['msk'].append((slot, msk))
        processor.process_measure = \
            lambda slot: self._calls['process'].append(slot)
        processor.load_numbers_list = \
            lambda slot: pd.DataFrame({'Positions': ['A1', 'A2']})
        processor.fill_numbers = lambda *a, **k: None
        processor.test_numbers_dataframe = lambda slot: None

    def tearDown(self):
        processor.load_numbers_list = self._old_ld
        super().tearDown()

    def _job(self):
        return {'ID': 1, 'Operator': 'Тестов Т'}

    def test_multiple_specs_each_added(self):
        processor.get_resonator_spc_psi_data = \
            lambda name: pd.DataFrame({'Name': [name]})
        item = {'slot': 1, 'control': False, 'msk': None,
                'spc_list': ['СПЦ-1', 'СПЦ-2'], 'numbers': 'T0001',
                'numbers_map': {}, 'circle': None, 'hide_cap': False,
                'start_pos': None, 'end_pos': None}
        processor._process_slot(self._job(), '1', {}, 'ПСИ', 'KH7700', item)
        self.assertEqual([c[1]['Name'].iloc[0] if hasattr(c[1], 'iloc')
                          else c[1] for c in self._calls['spc']],
                         ['СПЦ-1', 'СПЦ-2'])
        # МСК не задан — авто-генерация
        self.assertEqual(self._calls['msk'], [('1', '010101_0001')])
        self.assertEqual(self._calls['process'], ['1'])

    def test_msk_from_item(self):
        processor.get_resonator_spc_psi_data = \
            lambda name: pd.DataFrame({'Name': [name]})
        item = {'slot': 1, 'control': False, 'msk': '24-2501',
                'spc_list': ['СПЦ-1'], 'numbers': None,
                'numbers_map': {}, 'circle': None, 'hide_cap': False,
                'start_pos': None, 'end_pos': None}
        processor._process_slot(self._job(), '1', {}, 'ПСИ', 'KH7700', item)
        self.assertEqual(self._calls['msk'], [('1', '24-2501')])

    def test_auto_spec_when_list_empty(self):
        processor.get_resonator_spc_psi_data = \
            lambda name: pd.DataFrame({'Name': [name]})
        item = {'slot': 1, 'control': False, 'msk': None, 'spc_list': [],
                'numbers': None, 'numbers_map': {}, 'circle': None,
                'hide_cap': False, 'start_pos': None, 'end_pos': None}
        processor._process_slot(self._job(), '1', {}, 'ПСИ', 'KH7700', item)
        self.assertEqual(len(self._calls['spc']), 1)
        self.assertEqual(self._calls['spc'][0][1]['Name'].iloc[0],
                         'АВТО-СПЦ')

    def test_missing_spec_raises(self):
        processor.get_resonator_spc_psi_data = lambda name: None
        item = {'slot': 1, 'control': False, 'msk': None,
                'spc_list': ['НЕТУ'], 'numbers': None, 'numbers_map': {},
                'circle': None, 'hide_cap': False, 'start_pos': None,
                'end_pos': None}
        with self.assertRaises(ValueError):
            processor._process_slot(self._job(), '1', {}, 'ПСИ', 'KH7700',
                                    item)


# ---------------------------------------------------------------------------
# _apply_numbers: точная карта номеров
# ---------------------------------------------------------------------------
class ApplyNumbersTests(BaseProcessorTest):
    def setUp(self):
        super().setUp()
        self._set = {}
        self._old_ld = processor.load_numbers_list
        self._old_fill = processor.fill_numbers
        self._old_test = processor.test_numbers_dataframe
        processor.load_numbers_list = \
            lambda slot: pd.DataFrame({'Positions': ['A1', 'A2', 'A3']})
        processor.MEASURE_DATA.set_numbers_list = \
            lambda slot, df: self._set.update({slot: df.copy()})
        processor.fill_numbers = lambda *a, **k: self._set.update(
            {'fill': a})
        processor.test_numbers_dataframe = lambda slot: None

    def tearDown(self):
        processor.load_numbers_list = self._old_ld
        processor.fill_numbers = self._old_fill
        processor.test_numbers_dataframe = self._old_test
        super().tearDown()

    def test_numbers_map_applied_by_position(self):
        item = {'numbers_map': {'A1': 'T0001', 'A3': 'T0003'},
                'circle': None, 'numbers': 'X0001', 'hide_cap': False,
                'start_pos': None, 'end_pos': None}
        processor._apply_numbers(item, '2', 'KH7700')
        df = self._set['2']
        numbers = df['Numbers'].tolist()
        self.assertEqual(numbers[0], 'T0001')
        self.assertEqual(numbers[2], 'T0003')
        self.assertTrue(pd.isna(numbers[1]))  # незаданная позиция
        self.assertNotIn('fill', self._set)

    def test_no_map_falls_back_to_fill_numbers(self):
        item = {'numbers_map': {}, 'circle': None, 'numbers': 'T0005',
                'hide_cap': False, 'start_pos': None, 'end_pos': None}
        processor._apply_numbers(item, '1', 'KH7700')
        self.assertIn('fill', self._set)
        # fill_numbers(start, end, first, slot)
        self.assertEqual(self._set['fill'][2], 'T0005')


if __name__ == '__main__':
    unittest.main()
