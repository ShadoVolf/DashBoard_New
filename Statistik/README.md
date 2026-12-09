# Модуль «Статистика (Statistik / DashBoard)»

Сводная статистика по измерениям резонаторов: KDE-графики, таблицы
результатов по слотам и по МСК, нормы спецификаций, NL-ассистент
(вопросы к данным на естественном языке), экспорт в Excel.

## Состав поставки

```
Statistik/
    DashBoard.py          — точка сборки главного интерфейса
                            (create_main_windows; dpg_ необязателен —
                            при None берётся глобальный dearpygui)
    Data.py               — singleton-состояние: msk_list, data_full,
                            spc_norm, алиасы колонок ПСИ (F→Fr/Fs/FL,
                            Tmax/Tmin→to_numeric)
    Operations.py         — SQL к final_plating / psidata / specification,
                            load_data, get_pdf/get_stat (KDE + IQR),
                            get_measure_parameters_for_slot (Tmax/Tmin
                            только при ПСИ-слоте), get_spc_norms
                            (+Tmaxmax/Tmaxmin/Tminmax/Tminmin)
    dashboard_llm.py      — NL-ассистент: 5 копий executor'а инструментов,
                            автозагрузка спецификаций (_auto_load_spec)
                            и ОДНОЙ МСК по имени (_auto_load_msk)
    dashboard_ui.py       — окна «Фильтр» и др.
    dashboard_slots.py    — слоты измерений; refresh_measure_select_items
                            (комбо параметров перестраивается при
                            появлении/исчезновении ПСИ-слота)
    dashboard_results.py  — таблицы результатов, экспорт в Excel
    dashboard_norms.py    — таблица норм, линии границ на графиках
    dashboard_msk.py      — список МСК, загрузка/удаление
    LLM.py                — провайдеры LLM, TOOLS-схемы (enum полей
                            включает Tmax/Tmin), системный промпт
    tests/
        test_tmax_tmin_statistik.py  — статистика Tmax/Tmin по psidata
        test_auto_load_msk.py        — автозагрузка МСК по имени
        test_launcher_stats.py       — запуск модуля через ассистент
    README.md             — этот файл
    ISSUES.md             — журнал найденных и исправленных дефектов
```

## Ключевые факты о данных

* **final_plating** — замеры «До/После настройки», «После отжига»,
  «Настройка». Колонки Fr/Fs/FL/R/C0/C1/L1/Q.
* **psidata** — замер **ПСИ** (Measure_Type=6). Колонка `F`
  алиасируется в Fr/Fs/FL при загрузке. **Tmax/Tmin (температуры
  экстремумов ТЧХ, °C) существуют ТОЛЬКО здесь** — в final_plating
  этих колонок нет. Нормы лежат в specification:
  `Tmaxmax/Tmaxmin/Tminmax/Tminmin`.
* В psidata поле MSK хранится маской вида `26-6530****` — точное
  сравнение с именем `26-6530` не срабатывает, используется
  подстрочный поиск (см. `load_psi_data`, `get_pdf`).

## Статистика по Tmax/Tmin (сценарий)

1. В окне «Фильтр» один из слотов должен иметь тип **ПСИ** — тогда в
   комбо «Выбор типа данных» появляются пункты Tmax и Tmin
   (`refresh_measure_select_items`).
2. Загрузите МСК (контекстное меню списка МСК или ассистент).
3. Выберите параметр Tmax/Tmin — таблица результатов и KDE считаются
   по колонкам psidata.Tmax/Tmin (уже с нормами Tmaxmax/Tmaxmin...).

NL-вариант: спросите у ассистента, например,
`статистика Tmin для МСК 26-6538` — если МСК не загружена, она
подхватится автоматически (`_auto_load_msk`).

## Запуск через ассистента с основного окна

`Assistant.launcher.launch_module('stats')` вызывает фабрику
`Statistik.DashBoard.create_main_windows()` **без аргументов**;
при `dpg_=None` берётся глобальный `dearpygui`.
`Main_Menu.py` продолжает передавать `dpg` явно.

## Тесты

```
python Statistik/tests/test_tmax_tmin_statistik.py
python Statistik/tests/test_auto_load_msk.py
python Statistik/tests/test_launcher_stats.py
```

Тесты не требуют БД: SQL-запросы мокаются через подмену
`pd.read_sql_query`. В headless-окружении dearpygui сегфолтит на
`does_item_exist` — это ограничение окружения, в тесте лаунчера
`is_module_running` подменяется (см. комментарий в файле теста).
