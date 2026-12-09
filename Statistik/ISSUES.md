# Журнал дефектов Statistik (открыто → исправлено)

Формат: ID / статус / симптомы / причина / исправление / проверка.

---

## STAT-001 — статистика Tmax/Tmin всегда 0

* **Статус:** ИСПРАВЛЕНО (ветка `fix/tmin-tmax-statistik`).
* **Симптомы:** в таблице результатов по параметрам Tmax/Tmin одни
  нули; LLM-ассистент на запрос «статистика Tmin» получает пустую
  заготовку.
* **Причина:** `load_data()` SELECT из `psidata` не включал колонки
  `Tmax`/`Tmin` — их не было в DataFrame слота ПСИ, `get_stat`
  возвращал заготовку из нулей. Дополнительно: `get_spc_norms` не
  выбирал `Tmaxmax/Tmaxmin/Tminmax/Tminmin` из specification, поэтому
  нормы и «выход годных» по этим параметрам не считались вовсе.
* **Исправление:**
  + `Operations.load_data`: SELECT psidata + `Tmax`,`Tmin` (обе ветки
    — по Measure_ID и по списку из load_psi_data);
  + `Operations.get_spc_norms`: SELECT specification + нормы
    Tmaxmax/Tmaxmin/Tminmax/Tminmin;
  + `Data.append_data` (ПСИ): Tmax/Tmin → `to_numeric`;
  + `get_measure_parameters_for_slot`: Tmax/Tmin в комбо параметров
    только при наличии ПСИ-слота (Value=6);
  + `dashboard_slots.refresh_measure_select_items`: комбо
    «Выбор типа данных» перестраивается при смене типа слота;
  + `LLM.py` (enum get_stat/drop_anomalies, системный промпт) и
    `dashboard_llm.py` (алиасы tmax/tmin/extr_1/extr_2, списки
    available_fields) — Tmax/Tmin узнаваемы ассистентом.
* **Проверка:** `Statistik/tests/test_tmax_tmin_statistik.py` (5
  тестов, БД мокается).

---

## STAT-002 — TypeError при запуске статистики через ассистента

* **Статус:** ИСПРАВЛЕНО (ветка `fix/tmin-tmax-statistik`).
* **Симптомы:** запуск модуля статистики через ассистента с основного
  окна падает:
  `File ".../Assistant/launcher.py", line 58, in launch_module
  getattr(mod, fn_name)()
  TypeError: create_main_windows() missing 1 required positional
  argument: 'dpg_'`.
  Окна статистики не открываются; последующий NL-запрос отвечает
  «МСК не найдена», потому что модуль фактически не запущен и ни одна
  МСК не загружена.
* **Причина:** `Assistant.launcher.launch_module('stats')` вызывает
  фабрику без аргументов, а `Statistik.DashBoard.create_main_windows`
  требовал `dpg_` позиционно. Остальные фабрики
  (`create_archive_view_window(dpg_ctx=None)`,
  `create_graph_window()`) безаргументные — рассинхрон контракта.
* **Исправление:** `create_main_windows(dpg_=None)`: при `None`
  подставляется глобальный `dearpygui`. `Main_Menu.py` не менялся.
* **Проверка:** `Statistik/tests/test_launcher_stats.py`.

---

## STAT-003 — «МСК/спецификация '26-6538' не найдена» при пустом наборе МСК

* **Статус:** ИСПРАВЛЕНО (ветка `fix/tmin-tmax-statistik`).
* **Симптомы:** NL-запрос `{"tool": "get_stat", "args": {"field":
  "Tmin", "measure_type": "ПСИ", "msk": "26-6538"}}` при пустом
  наборе возвращает `{"error": "МСК/спецификация '26-6538' не
  найдена"}` — хотя МСК существует в системе (архив находит по этому
  имени два измерения). LLM после этого честно отвечает «сначала
  загрузите спецификацию».
* **Причина:** автозагрузка в get_stat-обработчиках умела только
  спецификации (`_find_spec` → `_auto_load_spec`). Имя МСК искалось
  только среди УЖЕ загруженных (`msk_set`); при пустом наборе —
  мгновенный отказ. Даже найдя МСК в `msk_set`, `get_pdf` падал бы
  KeyError: `msk_list[msk]` (конфиг слотов для МСК не создан).
* **Исправление:**
  + новая `Statistik/dashboard_llm._auto_load_msk(msk_name, slot)`:
    проверяет существование МСК в БД (marker — регистрационная запись;
    psidata/final_plating — данные по точному имени или маске
    `26-6530****` подстрокой) и грузит её через `load_data` (только
    запрошенный слот, если задан);
  + все 5 executor'ов get_stat: перед финальным «не найдена»
    вызывают `_auto_load_msk`; при успехе МСК попадает в `msk_set`,
    `msk_list` и статистика считается сразу.
* **Проверка:** `Statistik/tests/test_auto_load_msk.py` (4 теста,
  включая интеграционный прогон executor'а: автозагрузка
  26-6538 → Count=6).

---

## Открытые (не исправлено в этой ветке)

* **STAT-004:** `Assistant.launcher._MODULES['protocol']` ссылается
  на несуществующий модуль `Protocol_Manager.Protocol_Tab` (файла нет в
  репозитории) — `launch_module('protocol')` вернёт
  `ModuleNotFoundError`. Требуется фабрика в
  `Protocol_Manager/Protocol_Tab.py` (или актуальное имя модуля).
* **STAT-005:** `tests/test_spec_selection.py` падает на импорте
  `Analyze_Data.py` из корня репозитория (файл существует только в
  `Temperature_Measure/`). Не связано со Statistik; чинить владельцу
  теста.
* **STAT-006 (наблюдение):** в headless-окружении dearpygui
  сегфолтит на `dpg.does_item_exist()` без ранее созданного
  `dpg.create_context()` — в тестах ассистентских фич это нужно
  учитывать (мокать/обходить). На рабочих станциях с видеокартой
  проблемы нет.
