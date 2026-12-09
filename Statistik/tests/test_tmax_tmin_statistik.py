# -*- coding: utf-8 -*-
"""Тесты статистики по Tmax/Tmin (температуры экстремумов ТЧХ).

Tmax/Tmin физически лежат только в таблице psidata (замер ПСИ,
Measure_Type=6). Тесты эмулируют DataFrame, который load_data()
собирает из psidata, и проверяют, что get_stat/get_pdf считают
по этим колонкам реальную статистику, а не нули.

Запуск: python -m pytest Statistik/tests/test_tmax_tmin_statistik.py
        (или python Statistik/tests/test_tmax_tmin_statistik.py)
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

import Statistik.Data as D                    # noqa: E402
from Statistik.Operations import get_stat, get_pdf, get_measure_parameters_for_slot  # noqa: E402


def _make_psi_frame(n=40, seed=42):
    """DataFrame, как он выходит из load_data() ПСИ-ветки:
    psidata SELECT + append_data ПСИ-переименования."""
    rng = np.random.default_rng(seed)
    df = pd.DataFrame({
        'N': [f'2601{i:04d}' for i in range(n)],
        'MSK': ['26-6130****'] * n,
        'F': rng.normal(0.0, 5.0, n),          # ppm
        'R': rng.normal(50.0, 2.0, n),
        'C0': rng.normal(4.0, 0.1, n),
        'Cq': rng.normal(2.0, 0.05, n),
        'L': rng.normal(1.0, 0.03, n),
        'Q': rng.normal(80.0, 3.0, n),
        'Tmax': rng.normal(35.0, 3.0, n),      # °C
        'Tmin': rng.normal(-25.0, 2.0, n),     # °C
        'Date': pd.Timestamp('2026-12-01'),
        'Status': ['stable'] * n,
        'Nominal': [10.0] * n,
        'Measure_ID': 101,
    })
    return df


def _reset_data_module():
    """Сброс singleton-состояния Statistik.Data между тестами."""
    D.Data.data_full = {}
    D.Data.active_data_list = pd.DataFrame()
    D.Data.msk_list = {}
    D.Data.spc_norm = {'Fr': {}, 'Fs': {}, 'FL': {}, 'R': {}, 'C0': {},
                      'C1': {}, 'L1': {}, 'Q': {}, 'Status': False,
                      'Tmax': {}, 'Tmin': {}}
    D.Data.axis_limits = {'X_Max': 0, 'X_Min': 0, 'Y_Max': 0, 'Y_Min': 0}


def test_get_stat_tmax_tmin_real_numbers():
    _reset_data_module()
    # Прямой путь: get_stat по DataFrame с колонками Tmax/Tmin
    df = _make_psi_frame()
    for field in ('Tmax', 'Tmin'):
        stat = get_stat(df, field, clear_data=True)
        assert stat['Count'] > 0, f'{field}: Count=0, статистика пуста'
        assert stat['Mean'] != 0, f'{field}: Mean=0'
        assert stat['StDev'] != 0, f'{field}: StDev=0'
        assert stat['Max'] > stat['Min'], f'{field}: Max<=Min'
        assert 20 < float(stat['Mean']) < 50 if field == 'Tmax' else True
        assert -35 < float(stat['Mean']) < -15 if field == 'Tmin' else True


def test_get_stat_empty_when_column_missing():
    _reset_data_module()
    # final_plating-подобный DataFrame без Tmax/Tmin
    df = pd.DataFrame({'Fr': [1.0, 2.0, 3.0, 4.0],
                      'Nominal': [1, 1, 1, 1]})
    stat = get_stat(df, 'Tmax', clear_data=True)
    # колонки нет → пустая заготовка (как было до фикса, но теперь
    # для ПСИ колонка реально загружается из psidata)
    assert stat['Count'] == 0


def test_get_pdf_tmax_tmin_through_data_module():
    _reset_data_module()
    df = _make_psi_frame(n=60)
    # как в append_data ПСИ-ветке: F->Fr, Cq->C1, L->L1, Fs/FL-алиасы
    df = df[df['F'].notna()].copy()
    df.rename(columns={'F': 'Fr', 'Cq': 'C1', 'L': 'L1'}, inplace=True)
    df['Fs'] = df['Fr']
    df['FL'] = df['Fr']
    for col in ('Tmax', 'Tmin'):
        df[col] = pd.to_numeric(df[col], errors='coerce')

    active = pd.DataFrame({'Name': [1, 2, 3],
                           'Value': [1, 2, 6],
                           'Use': [False, False, True],
                           'Count': [0, 0, len(df)],
                           'Mes_ID': [0, 0, 0]})
    D.Data.set_active_data(active)
    D.Data.set_data(3, df)

    for field in ('Tmax', 'Tmin'):
        pdf, x, stat = get_pdf(3, field, clear_data=True)
        assert stat['Count'] > 0, f'{field}: Count=0'
        assert stat['Mean'] != 0, f'{field}: Mean=0'
        assert stat['Max'] > stat['Min']
        # KDE по 60 точкам должен построиться
        if stat['Count'] > 5:
            assert len(x) > 0, f'{field}: KDE пустой'


def test_measure_parameters_for_slot_adds_psi_only():
    _reset_data_module()
    # Базовый список без Tmax/Tmin (эмуляция measure_parameters Type=1)
    base = ['Fr', 'Fs', 'FL', 'R', 'C0', 'C1', 'L1', 'Q']
    D.Data.measure_type_list = pd.DataFrame()

    import Statistik.Operations as Ops
    orig = Ops.get_measure_parameters

    def fake(type_s='1'):
        return list(base), [''] * len(base)

    Ops.get_measure_parameters = fake
    try:
        names_no_psi, _ = get_measure_parameters_for_slot('1', psi_slot=False)
        names_psi, _ = get_measure_parameters_for_slot('1', psi_slot=True)
        assert 'Tmax' not in names_no_psi
        assert 'Tmin' not in names_no_psi
        assert 'Tmax' in names_psi
        assert 'Tmin' in names_psi
        # порядок базовых параметров не меняется
        assert names_psi[:len(base)] == base
    finally:
        Ops.get_measure_parameters = orig


def test_get_stat_with_spc_norms_for_tmax():
    _reset_data_module()
    # Нормы Tmaxmax/Tmaxmin из specification поданы через add_spc_norm
    df = _make_psi_frame(n=50, seed=7)
    spec_df = pd.DataFrame([{
        'Name': 'РК507-98,415М-220',
        'Tmaxmax': 40.0, 'Tmaxmin': 30.0,
        'Tminmax': -20.0, 'Tminmin': -30.0,
    }])
    D.Data.add_spc_norm(spec_df)
    assert D.Data.get_spc_norm('Tmax')['Tmaxmax'] == 40.0
    assert D.Data.get_spc_norm('Tmin')['Tminmin'] == -30.0

    stat = get_stat(df, 'Tmax', clear_data=True)
    assert stat['Count'] > 0
    # Bad_Count считается по нормам
    assert 'Bad_Count' in stat and 'Out' in stat


if __name__ == '__main__':
    for fn in [test_get_stat_tmax_tmin_real_numbers,
               test_get_stat_empty_when_column_missing,
               test_get_pdf_tmax_tmin_through_data_module,
               test_measure_parameters_for_slot_adds_psi_only,
               test_get_stat_with_spc_norms_for_tmax]:
        fn()
        print(f'OK  {fn.__name__}')
    print('ALL TESTS PASSED')
