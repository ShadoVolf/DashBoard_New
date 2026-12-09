# -*- coding: utf-8 -*-
"""Тест лаунчера ассистента: launch_module('stats') без аргумента dpg_.

Раньше Statistik.DashBoard.create_main_windows(dpg_) требовал dpg_
позиционно, и Assistant.launcher.launch_module('stats'), вызывающий
фабрику без аргументов, падал с TypeError — окна статистики не
открывались при запуске через ассистента с основного окна.

NOTE: is_module_running() внутри launch_module вызывает
dpg.does_item_exist(), который в headless-песочнице (без
dpg.create_context()) сегфолтит — это ограничение окружения, не
бага проекта. Поэтому в тесте он подменён, а модуль
Statistik.DashBoard заменён заглушкой: проверяется только сигнатура
вызова фабрики.

Запуск: python Statistik/tests/test_launcher_stats.py
"""
import sys
import types

sys.path.insert(0, '.')

_stub = types.ModuleType('Statistik.DashBoard')
_called = {}


def _fake_create_main_windows(dpg_=None):
    _called['dpg_'] = dpg_
    return None


_stub.create_main_windows = _fake_create_main_windows
sys.modules['Statistik.DashBoard'] = _stub


def test_launch_module_stats_without_dpg():
    import Assistant.launcher as L
    # сбрасываем кэш «уже запущен» и подменяем проверку dearpygui-тегов
    L._LAUNCHED.pop('stats', None)
    L.is_module_running = lambda key: False
    res = L.launch_module('stats')
    assert res.get('status') == 'launched', res
    # фабрика вызвана БЕЗ аргументов (dpg_ принял значение None)
    assert _called.get('dpg_') is None, _called
    print('OK: launch_module("stats") вызывает фабрику без аргументов')


def test_create_main_windows_optional_dpg():
    """Сигнатура настоящей create_main_windows допускает вызов без dpg_."""
    import ast
    src = open('Statistik/DashBoard.py', encoding='utf-8').read()
    tree = ast.parse(src)
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef)
              and n.name == 'create_main_windows')
    args = fn.args
    num_no_default = len(args.args) - len(args.defaults)
    assert num_no_default == 0, (
        f'create_main_windows требует {num_no_default} позиционных '
        f'аргументов, а должен допускать вызов без аргументов')
    assert args.args[-1].arg == 'dpg_'
    # дефолт — None
    assert isinstance(args.defaults[-1], ast.Constant), (
        'дефолт dpg_ должен быть литералом None')
    assert args.defaults[-1].value is None
    print('OK: create_main_windows(dpg_=None) — вызов без аргументов валиден')


if __name__ == '__main__':
    test_launch_module_stats_without_dpg()
    test_create_main_windows_optional_dpg()
    print('ALL TESTS PASSED')
