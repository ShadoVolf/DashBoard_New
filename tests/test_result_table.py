"""
Тесты таблицы результатов окна "Результаты обработки измерений"
(Temperature_Measure.Measure_windows.update_result_table).

Проверяется:
  * повторное построение таблицы результатов (после "ПУСК" по каждой
    строке и при "Обработать все") больше не падает с
    "Alias already exists": popup-окна dearpygui — корневые окна,
    удаление таблицы/контейнера/кнопок их НЕ удаляет, и теги остаются
    занятыми. Теперь теги popup'ов и их содержимого регистрируются
    в _RES_DYNAMIC_TAGS (через _track_res_tag) и явно удаляются при
    пересборке таблицы;
  * пересоздание окна результатов при существующем окне (меню
    "Окна -> Результаты") не падает;
  * таблица строится политикой mvTable_SizingStretchProp со
    scrollX=False: колонки — stretch с весами (_RESULT_BASE_COLS,
    init_width_or_weight = пропорции), ширина таблицы жёстко привязана
    к клиентской области окна — фикс "кнопка Печать уходит за
    пределы видимости в тёмной/светлой теме (нужна прокрутка)"
    (FixedFit раздувал колонки под содержимое при метриках тем:
    шрифт 15 px, CellPadding 8x5 — сумма ширин доходила до ~1533 px);
  * высота таблицы оставляет место шапке окна (_result_table_height:
    высота окна минус резерв _RESULT_TABLE_V_RESERVE), пустая таблица
    строится с авто-высотой (height=0).

Тяжёлые зависимости (sqlalchemy, serial, mysql.connector, Report с
Windows-шрифтами reportlab и т.п.) подменяются стабами — тестируемая
логика их не использует. Рендеринг не требуется: проверяются теги
элементов, политика таблицы и арифметика высоты.
"""
import importlib.util
import locale
import os
import sys
import types
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ----------------------------------------------------------------------------
# Стабы отсутствующих/тяжёлых зависимостей
# ----------------------------------------------------------------------------
def _install_stub_module(name, **attrs):
    mod = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(mod, k, v)
    sys.modules[name] = mod
    return mod


def _ensure_module(name, **attrs):
    """Стаб модуля: заменить чужой неполный стаб, если нужных имён нет
    (другие тесты в этом же процессе могли поставить свои заглушки)."""
    mod = sys.modules.get(name)
    if mod is None or not all(hasattr(mod, k) for k in attrs):
        mod = _install_stub_module(name, **attrs)
    return mod


def _ensure_stub_deps():
    if 'sqlalchemy' not in sys.modules or not hasattr(
            sys.modules['sqlalchemy'], 'create_engine'):
        sa = _install_stub_module('sqlalchemy')
        sa.text = lambda sql, *a, **k: sql
        for n in ('create_engine', 'func', 'update', 'MetaData', 'Table'):
            setattr(sa, n, lambda *a, **k: None)
        sa.orm = types.SimpleNamespace(sessionmaker=lambda *a, **k: None)
        sys.modules['sqlalchemy.orm'] = sa.orm
    if 'serial' not in sys.modules:
        _install_stub_module('serial')
    if 'mysql.connector' not in sys.modules:
        mysql = _install_stub_module('mysql')
        conn = _install_stub_module('mysql.connector')
        for n in ('Error', 'ConnectError'):
            setattr(conn, n, type(n, (Exception,), {}))
        conn.connect = lambda *a, **k: None
        mysql.connector = conn

    # корневые пакеты, от которых зависит модуль
    if 'Authorization' not in sys.modules:
        auth = _install_stub_module('Authorization')
        auth.__path__ = []
    _ensure_module('Authorization.Login',
                   LoginUser=lambda *a, **k: None)
    _ensure_module(
        'Options',
        get_current_date=lambda: '01.01.2026',
        get_current_datetime=lambda: '01.01.2026 00:00:00',
        get_current_time=lambda: '00:00:00')
    if 'Statistik' not in sys.modules:
        statistik = _install_stub_module('Statistik')
        statistik.__path__ = []
    _ensure_module('Statistik.Operations',
                   get_msk=lambda *a, **k: None)

    # пакет Temperature_Measure (реальная папка для _layout/_theme/
    # measure_data_class) + стабы тяжёлых подмодулей
    pkg = sys.modules.get('Temperature_Measure')
    if pkg is None or not hasattr(pkg, '__path__'):
        pkg = _install_stub_module('Temperature_Measure')
        pkg.__path__ = [os.path.join(REPO_ROOT, 'Temperature_Measure')]
        pkg.__package__ = 'Temperature_Measure'

    def stub(name, **attrs):
        full = f'Temperature_Measure.{name}'
        # проверяем ПОЛНОЕ имя: короткое могло занять чужой стаб
        # (например, top-level Analyze_Data из test_spec_selection)
        if full not in sys.modules:
            mod = _install_stub_module(full, **attrs)
            head, _, tail = full.rpartition('.')
            parent = sys.modules.get(head)
            if parent is not None and tail:
                setattr(parent, tail, mod)
            return mod

    # Report: Windows-шрифты reportlab при импорте
    stub('Report',
         create_protocol=lambda *a, **k: 'protocol.pdf',
         open_pdf=lambda *a, **k: None,
         generate_filename=lambda *a, **k: 'file.pdf',
         generate_pdf=lambda *a, **k: 'file.pdf',
         create_accuracy_correction_protocol=lambda *a, **k: None,
         create_calibration_protocol=lambda *a, **k: None)
    stub('Analyze_Data',
         load_measure_file_data=lambda *a, **k: None,
         get_file_inf_KH7700=lambda *a, **k: None,
         get_file_inf_TTS100=lambda *a, **k: None,
         get_file_inf_W2200=lambda *a, **k: None,
         get_file_inf_TCH2200=lambda *a, **k: None,
         test_temp_interval_points=lambda *a, **k: None,
         get_multy_spec=lambda *a, **k: None,
         build_ranked_spc_combo_list=lambda *a, **k: [],
         build_spc_combo_list=lambda *a, **k: [])
    stub('Control_RK', load_control_rk=lambda *a, **k: None)
    stub('File_Select',
         get_machine_types_list=lambda *a, **k: [],
         get_files_types_list=lambda *a, **k: [])
    stub('Load_Data',
         load_numbers_list=lambda *a, **k: None,
         fill_numbers=lambda *a, **k: None,
         test_numbers_dataframe=lambda *a, **k: '',
         generate_msk_name=lambda *a, **k: None,
         get_resonator_spc_psi_data=lambda *a, **k: None,
         clean_MSK=lambda *a, **k: None,
         get_msk_pmi_status=lambda *a, **k: None)
    stub('Make_Measure',
         process_measure=lambda *a, **k: None,
         analyze_quality_control=lambda status: {
             'total': 100, 'passed': 98, 'failed': 2,
             'error_codes': 'E1'},
         prepare_print=lambda *a, **k: (None, None))
    stub('Save_To_mySql',
         save_psidata=lambda *a, **k: None,
         insert_msk_value=lambda *a, **k: None)
    stub('Windows_units', Measure_Number_Window=types.SimpleNamespace())
    stub('Windows_units.Measure_MSK_WIndow',
         create_set_msk_windows=lambda *a, **k: None)
    stub('Windows_units.Measure_Wheel_Window',
         create_set_wheel_windows=lambda *a, **k: None)
    stub('Windows_units.Measure_Spc_Window',
         create_set_specification_windows=lambda *a, **k: None,
         add_local_spc_to_list=lambda *a, **k: None)
    stub('Windows_units.Measure_Spur_Add',
         create_add_spur_window=lambda *a, **k: None)
    stub('Windows_units.Measure_Table_Window',
         create_measure_table_window=lambda *a, **k: None)
    stub('Windows_units.Measure_Window',
         create_measure_window=lambda *a, **k: None)
    stub('Protokol_join',
         create_join_data_windows=lambda *a, **k: None)
    stub('Protokol_join.Measure_join_data_Window',
         create_join_data_windows=lambda *a, **k: None)
    stub('unite_protokol')
    stub('unite_protokol.sort_gui',
         SortResultWindow=types.SimpleNamespace())
    stub('Spektr_OLD', AgingWindow=types.SimpleNamespace())


_orig_setlocale = locale.setlocale


def _safe_setlocale(category, value=None):
    """ru_RU.UTF-8 есть не везде (Linux/CI) — не роняем импорт модуля."""
    try:
        return _orig_setlocale(category, value)
    except locale.Error:
        return 'C'


def _load_real_submodule(pkg, name, rel_path, **deps):
    """Загрузить реальный файл Temperature_Measure/<rel_path> под именем
    <name>, заменив возможные чужие стабы из sys.modules (тесты,
    импортированные раньше в этом же процессе, могли оставить неполные
    стабы - например, test_spec_selection ставит пакет с пустым
    __path__ и заглушку measure_data_class)."""
    for dep_name, dep_mod in deps.items():
        sys.modules[dep_name] = dep_mod
    path = os.path.join(REPO_ROOT, 'Temperature_Measure', rel_path)
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    setattr(pkg, name.rpartition('.')[2], mod)
    return mod


def _load_measure_windows():
    """Загрузить реальный Measure_windows.py со стабами зависимостей."""
    _ensure_stub_deps()
    sys.path.insert(0, REPO_ROOT)
    locale.setlocale = _safe_setlocale
    try:
        pkg = sys.modules['Temperature_Measure']
        # чужие стабы могли оставить пакет без рабочего __path__
        if not getattr(pkg, '__path__', None):
            pkg.__path__ = [os.path.join(REPO_ROOT, 'Temperature_Measure')]
        # лёгкие реальные модули, которые нужны Measure_windows:
        # раскладка, тема и синглтон данных
        _load_real_submodule(
            pkg, 'Temperature_Measure._layout', '_layout.py')
        _load_real_submodule(
            pkg, 'Temperature_Measure._theme', '_theme.py')
        _load_real_submodule(
            pkg, 'Temperature_Measure.measure_data_class',
            'measure_data_class.py',
            **{'Authorization.Login': sys.modules['Authorization.Login'],
               'Temperature_Measure.Save_To_mySql':
                   sys.modules['Temperature_Measure.Save_To_mySql']})

        path = os.path.join(REPO_ROOT,
                            'Temperature_Measure/Measure_windows.py')
        spec = importlib.util.spec_from_file_location(
            'Temperature_Measure.Measure_windows', path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules['Temperature_Measure.Measure_windows'] = mod
        spec.loader.exec_module(mod)
        return mod
    finally:
        locale.setlocale = _orig_setlocale


# ----------------------------------------------------------------------------
# Тестовые данные
# ----------------------------------------------------------------------------
def make_fake_value(slot):
    """Строка measure_data: ПСИ + ОТК, статусы 'не сохранено' (строятся
    кнопки Сохранить/Печать и popup'ы — место падения)."""
    return {
        'Slot': slot,
        'File_Slot': f'F{slot}',
        'Spc': {'Name': f'СПЕЦ.000{slot}-01'},
        'Psi_Data': 'psi_df',
        'Psi_Data_Status': 'psi_status',
        'Spc_Map': 'psi_map',
        'Psi_Stat': 'psi_stat',
        'Result': 'result_df',
        'Data_Temp': 'data_temp',
        'OTK_Data': ['otk'],
        'OTK_Data_Status': 'otk_status',
        'OTK_Stat': 'otk_stat',
        'Spc_Map_OTK': 'otk_map',
    }


POPUP_TAGS = [
    'Save_bd_PSI_result_{s}_popup', 'Print_bd_PSI_result_{s}_popup',
    'Save_bd_OTK_result_{s}_popup', 'Print_bd_OTK_result_{s}_popup',
]
INNER_TAGS = [
    'save_set_PSI_{s}_select', 'print_set_PSI_{s}_select',
    'print_set_psi_ch_table_{s}_chose', 'print_set_psi_ch_temp_{s}_chose',
    'print_set_psi_corr_ch_{s}_chose', 'save_set_OTK_{s}_select',
    'print_set_OTK_{s}_select', 'print_set_otk_ch_table_{s}_chose',
    'print_set_otk_ch_temp_{s}_chose', 'print_set_corr_ch_{s}_chose',
]


# ----------------------------------------------------------------------------
# Тесты
# ----------------------------------------------------------------------------
class ResultTableTestCase(unittest.TestCase):
    """Таблица результатов: пересборка без ошибок алиасов."""

    @classmethod
    def setUpClass(cls):
        import dearpygui.dearpygui as dpg
        cls.dpg = dpg
        # снапшот sys.modules: после класса вернуть как было, чтобы не
        # влиять на тесты, которые идут дальше в этом же процессе
        cls._modules_snapshot = dict(sys.modules)
        cls.mod = _load_measure_windows()
        cls.measure_data = cls.mod.MEASURE_DATA

    @classmethod
    def tearDownClass(cls):
        for name, mod in cls._modules_snapshot.items():
            sys.modules[name] = mod
        for name in list(sys.modules):
            if name not in cls._modules_snapshot:
                del sys.modules[name]

    def setUp(self):
        self.dpg.create_context()
        self.mod.create_stat_result_window(self.dpg)

    def tearDown(self):
        self.dpg.destroy_context()

    def _fill_measure_data(self):
        self.measure_data.measure_data = {
            '1': make_fake_value(1), '2': make_fake_value(2)}
        self.measure_data.slot_count = 2
        self.measure_data.msk = {'F1': '01.01.2026', 'F2': '02.01.2026'}

    def test_rebuild_no_alias_error(self):
        """Повторные update_result_table (ПУСК/"Обработать все") без
        SystemError 'Alias already exists'."""
        self._fill_measure_data()
        for _ in range(5):
            self.mod.update_result_table(self.dpg)  # не должно бросать
        for pattern in POPUP_TAGS:
            self.assertTrue(
                self.dpg.does_item_exist(pattern.format(s=1)),
                f'popup {pattern} не создан')
        for pattern in INNER_TAGS:
            self.assertTrue(
                self.dpg.does_item_exist(pattern.format(s=1)),
                f'элемент {pattern} не создан')
        self.assertGreater(len(self.mod._RES_DYNAMIC_TAGS), 0)

    def test_recreate_window(self):
        """Пересоздание окна результатов при существующем окне (меню
        'Окна -> Результаты') не падает и не оставляет popup'ы."""
        self._fill_measure_data()
        self.mod.update_result_table(self.dpg)
        self.mod.create_stat_result_window(self.dpg)  # не должно бросать
        self._fill_measure_data()
        self.mod.update_result_table(self.dpg)
        self.assertTrue(self.dpg.does_item_exist('result_view_table'))

    def test_popups_removed_after_clear(self):
        """После очистки данных popup'ы и их элементы удаляются,
        а не копятся невидимыми корневыми окнами."""
        self._fill_measure_data()
        self.mod.update_result_table(self.dpg)
        self.assertTrue(
            self.dpg.does_item_exist('Save_bd_PSI_result_1_popup'))
        self.measure_data.measure_data = {}
        self.mod.update_result_table(self.dpg)
        for pattern in POPUP_TAGS + INNER_TAGS:
            self.assertFalse(
                self.dpg.does_item_exist(pattern.format(s=1)),
                f'{pattern} должен быть удалён при пересборке')

    def test_table_stretch_policy_no_hscroll(self):
        """Таблица строится stretch-политикой без горизонтальной
        прокрутки — размер привязан к окну (фикс «кнопка Печать
        уходит за пределы видимости в тёмной/светлой теме»).

        Внимание: get_item_configuration в dearpygui 2.3.1 всегда
        отдаёт policy=mvTable_SizingFixedFit (баг readback — политика
        применяется при рендере), поэтому политика проверяется по
        исходнику update_result_table, а не по конфигу; поведение
        политики (ширина колонок следует за окном) покрыто
        интеграционными тестами с рендером под xvfb.
        """
        import inspect
        self._fill_measure_data()
        self.mod.update_result_table(self.dpg)
        cfg = self.dpg.get_item_configuration('result_view_table')
        self.assertIn(
            'mvTable_SizingStretchProp',
            inspect.getsource(self.mod.update_result_table),
            'таблица должна строиться политикой StretchProp')
        self.assertFalse(
            cfg['scrollX'],
            'горизонтальная прокрутка таблицы должна быть выключена')
        self.assertTrue(cfg['scrollY'])
        # все 12 колонок — stretch с весами _RESULT_BASE_COLS
        cols = self.dpg.get_item_children('result_view_table')[0]
        self.assertEqual(len(cols), len(self.mod._RESULT_BASE_COLS))
        for col, (_label, weight, _mn) in zip(cols,
                                              self.mod._RESULT_BASE_COLS):
            ccfg = self.dpg.get_item_configuration(col)
            self.assertTrue(
                ccfg.get('width_stretch'),
                'колонки должны быть stretch (не фиксированными)')
            self.assertFalse(
                ccfg.get('width_fixed'),
                'колонки не должны быть width_fixed (иначе FixedFit '
                'раздует их под содержимое и кнопка Печать уйдёт '
                'за границу окна в тёмной/светлой теме)')
            self.assertEqual(
                ccfg.get('init_width_or_weight'), float(weight),
                'вес колонки должен совпадать с _RESULT_BASE_COLS')

    def test_result_table_height_reserve(self):
        """Высота таблицы = высота окна минус резерв: таблица не
        уезжает за нижнюю границу (нет вертикальной прокрутки окна
        ни в одной теме — резерв подобран под самую «толстую»)."""
        self._fill_measure_data()
        for win_h in (360, 400, 520):
            with self.subTest(window_height=win_h):
                self.dpg.configure_item('stat_result_window', height=win_h)
                table_h = self.mod._result_table_height(self.dpg)
                self.assertEqual(
                    table_h, max(140, win_h - self.mod._RESULT_TABLE_V_RESERVE))
                self.assertLessEqual(
                    table_h + self.mod._RESULT_TABLE_V_RESERVE, win_h)

    def test_empty_table_auto_height(self):
        """Пустая таблица (до измерений) строится с авто-высотой
        (height=0): подсказка «Пока пусто…» не переполняет окно
        в тёмной/светлой теме."""
        self.measure_data.measure_data = {}
        self.mod.update_result_table(self.dpg)
        cfg = self.dpg.get_item_configuration('result_view_table')
        self.assertEqual(cfg['height'], 0,
                         'пустая таблица должна быть авто-высоты')

    def test_filled_table_fixed_height(self):
        """Таблица с данными занимает рассчитанную высоту (не
        авто): строки не растягивают окно."""
        self._fill_measure_data()
        self.dpg.configure_item('stat_result_window', height=520)
        self.mod.update_result_table(self.dpg)
        cfg = self.dpg.get_item_configuration('result_view_table')
        self.assertEqual(cfg['height'],
                         self.mod._result_table_height(self.dpg))
        self.assertGreater(cfg['height'], 0)

    def test_table_height_reserve_legacy_check(self):
        """Высота таблицы оставляет место шапке окна и не уезжает
        за нижнюю границу."""
        self._fill_measure_data()
        self.mod.update_result_table(self.dpg)
        table_h = self.dpg.get_item_height('result_view_table')
        win_h = self.dpg.get_item_height('stat_result_window')
        self.assertLessEqual(table_h + self.mod._RESULT_TABLE_V_RESERVE,
                             win_h)


if __name__ == '__main__':
    unittest.main()
