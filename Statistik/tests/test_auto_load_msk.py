# -*- coding: utf-8 -*-
"""Тест автозагрузки МСК по имени в get_stat (сценарий «26-6538»).

Раньше get_stat(field='Tmin', measure_type='ПСИ', msk='26-6538')
при пустом msk_list отвечал «МСК/спецификация не найдена», хотя МСК
есть в БД (архив находит по имени два измерения). Теперь перед
отказом вызывается _auto_load_msk(): МСК ищется в marker /
psidata / final_plating (в т.ч. по маске '26-6530****') и
загружается через load_data.

БД в песочнице нет, поэтому запросы к БД мокаются.
Запуск: python Statistik/tests/test_auto_load_msk.py
"""
import sys
import types

import pandas as pd

sys.path.insert(0, '.')

import Statistik.Data as D                      # noqa: E402
import Statistik.Operations as Ops              # noqa: E402
import Statistik.dashboard_llm as DLLM         # noqa: E402


def _reset():
    D.Data.data_full = {}
    D.Data.msk_list = {}
    D.Data.spc_value = ''
    D.Data.measure_type_list = pd.DataFrame({
        'Name': ['До настройки', 'После настройки', 'ПСИ',
                 'После отжига', 'Настройка'],
        'ID': [1, 2, 6, 4, 5],
    })
    D.Data.active_data_list = pd.DataFrame({
        'Name': [1, 2, 3],
        'Value': [1, 2, 6],
        'Use': [False, False, True],
        'Count': [0, 0, 0],
        'Mes_ID': [0, 0, 0],
    })


def test_auto_load_msk_loads_from_db(monkey_sql=None):
    """МСК найдена в psidata (маска '26-6538****') и загружена."""
    _reset()

    calls = {'load_data': [], 'sqls': []}

    # 1) мокаем БД: pd.read_sql_query перехватываем на нужных SELECT
    real_read = pd.read_sql_query

    def fake_read_sql(sql, engine, params=None):
        calls['sqls'].append(sql)
        if 'from `marker`' in sql:
            return pd.DataFrame({'MSK': []})
        if 'Select `MSK` from `psidata`' in sql and 'LIMIT 1' in sql:
            return pd.DataFrame({'MSK': ['26-6538****']})
        if 'Select `MSK` from `final_plating`' in sql:
            return pd.DataFrame({'MSK': []})
        if 'Select distinct `MSK` from `psidata`' in sql:
            return pd.DataFrame({'MSK': ['26-6538****',
                                         '26-6130****']})
        # это сам SELECT данных load_data -> psidata/псевдо-замер
        if 'from `psidata`' in sql and 'Measure_ID' in sql:
            n = 5
            return pd.DataFrame({
                'N': [f'2601{i:03d}' for i in range(n)],
                'MSK': ['26-6538****'] * n,
                'F': [1.0, 2.0, 3.0, 4.0, 5.0],
                'R': [50.0] * n,
                'C0': [4.0] * n,
                'Cq': [2.0] * n,
                'L': [1.0] * n,
                'Q': [80.0] * n,
                'Tmax': [35.0, 36.0, 34.0, 37.0, 33.0],
                'Tmin': [-25.0, -24.0, -26.0, -23.0, -27.0],
                'Date': ['2026-12-01'] * n,
                'Status': ['stable'] * n,
                'Nominal': [10.0] * n,
                'Measure_ID': [101] * n,
            })
        return pd.DataFrame()

    pd.read_sql_query = fake_read_sql

    # 2) мокаем load_data, чтобы не трогать real engine: считаем вызовы,
    #    но вместо него дергаем НАСТОЯЩИЙ load_data (его SQL уже замокан)
    real_load_data = Ops.load_data
    try:
        res = DLLM._auto_load_msk('26-6538', slot=3)
        assert res['status'] == 'loaded', res
        assert '26-6538' in D.Data.get_msk_list(), (
            'МСК должна попасть в msk_list после автозагрузки')

        # 3) теперь статистика по Tmin через get_pdf с фильтром msk
        pdf, x, stat = Ops.get_pdf(3, 'Tmin', clear_data=True,
                                   msk='26-6538')
        assert stat['Count'] > 0, f'Tmin: Count=0 {stat}'
        assert stat['Mean'] != 0
        assert stat['Max'] > stat['Min']
        print('OK: auto-load МСК по имени + статистика Tmin '
              f'(Count={stat["Count"]}, Mean={stat["Mean"]:.2f})')

        # 4) и Tmax
        pdf2, x2, stat2 = Ops.get_pdf(3, 'Tmax', clear_data=True,
                                      msk='26-6538')
        assert stat2['Count'] > 0, stat2
        print(f'OK: Tmax статистика Count={stat2["Count"]}, '
              f'Mean={stat2["Mean"]:.2f}')
    finally:
        pd.read_sql_query = real_read


def test_auto_load_msk_not_found():
    """МСК нет нигде -> not_found, ошибка прежнего вида."""
    _reset()
    real_read = pd.read_sql_query

    def fake_read_sql(sql, engine, params=None):
        return pd.DataFrame()

    pd.read_sql_query = fake_read_sql
    try:
        res = DLLM._auto_load_msk('99-9999', slot=3)
        assert res['status'] == 'not_found', res
        assert res['loaded'] is False
        print('OK: несуществующая МСК -> not_found (не падает)')
    finally:
        pd.read_sql_query = real_read


def test_auto_load_msk_already_loaded():
    """МСК уже в msk_list -> status='already', без повторной загрузки."""
    _reset()
    D.Data.add_msk_to_list('26-6538', D.Data.get_active_data().copy())
    real_read = pd.read_sql_query

    def fake_read_sql(sql, engine, params=None):
        # marker вернёт запись — МСК существует
        if 'from `marker`' in sql:
            return pd.DataFrame({'MSK': ['26-6538']})
        return pd.DataFrame()

    pd.read_sql_query = fake_read_sql
    try:
        res = DLLM._auto_load_msk('26-6538', slot=3)
        assert res['status'] == 'already', res
        assert res['loaded'] is True
        print('OK: уже загруженная МСК -> already')
    finally:
        pd.read_sql_query = real_read


def test_get_stat_block_uses_auto_load_msk():
    """Интеграционный прогон блока get_stat: после патча авто-МСК
    загрузилась и статистика посчиталась, а не «не найдена»."""
    _reset()

    real_read = pd.read_sql_query

    def fake_read_sql(sql, engine, params=None):
        if 'from `marker`' in sql:
            return pd.DataFrame({'MSK': []})
        if 'Select `MSK` from `psidata`' in sql and 'LIMIT 1' in sql:
            return pd.DataFrame({'MSK': ['26-6538****']})
        if 'Select distinct `MSK` from `psidata`' in sql:
            return pd.DataFrame({'MSK': ['26-6538****']})
        if 'from `psidata`' in sql and 'Measure_ID' in sql:
            n = 6
            return pd.DataFrame({
                'N': [f'2601{i:03d}' for i in range(n)],
                'MSK': ['26-6538****'] * n,
                'F': [1.0] * n,
                'R': [50.0] * n,
                'C0': [4.0] * n,
                'Cq': [2.0] * n,
                'L': [1.0] * n,
                'Q': [80.0] * n,
                'Tmax': [35.0, 36.0, 34.0, 37.0, 33.0, 35.5],
                'Tmin': [-25.0, -24.0, -26.0, -23.0, -27.0, -25.5],
                'Date': ['2026-12-01'] * n,
                'Status': ['stable'] * n,
                'Nominal': [10.0] * n,
                'Measure_ID': [101] * n,
            })
        return pd.DataFrame()

    pd.read_sql_query = fake_read_sql
    try:
        # Прогоняем первый (основной) executor get_stat как LLM это делает.
        # msk_names = [] — как в run_nl_query при пустом наборе МСК
        # (реальный сценарий из баг-репорта: «Загруженные МСК: ПУСТО»).
        executor = DLLM._make_tool_executor('Tmin', True, [], context={
            'plots': [], 'items': [], 'field': 'Tmin', 'clear': True,
            'analyzed_msks': set(), 'loaded_specs': [],
        })
        out = executor('get_stat', {
            'field': 'Tmin', 'measure_type': 'ПСИ', 'msk': '26-6538'})
        # раньше здесь был {"error": "МСК/спецификация '26-6538' не найдена"}
        assert not (isinstance(out, dict) and out.get('error', '').startswith(
            'МСК/спецификация')), out
        assert '26-6538' in D.Data.get_msk_list()
        stat = out.get('stat') or out
        count = int(stat.get('Count', 0) or 0)
        assert count > 0, f'Count должен быть > 0: {out}'
        print(f'OK: get_stat через executor: автозагрузка 26-6538, '
              f'Count={count}, Mean={float(stat.get("Mean", 0)):.2f}')
    finally:
        pd.read_sql_query = real_read


if __name__ == '__main__':
    test_auto_load_msk_loads_from_db()
    test_auto_load_msk_not_found()
    test_auto_load_msk_already_loaded()
    test_get_stat_block_uses_auto_load_msk()
    print('ALL TESTS PASSED')
