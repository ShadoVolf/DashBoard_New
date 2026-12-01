# Интеграция модуля «Комплектация Спектр» в DashBoard_New (ветка Spc_Select_Test)

## Состав изменений в архиве

1. `Spektr_Komplekt/` — новый независимый пакет в корне проекта `DashBoard_New`:
   - `constants.py` — константы приоритетов (`PRIORITY_LIST`), схема 43 позиций блоков `БР-1..БР-4`, поля и пороги отбраковки.
   - `models.py` — `PsiNumbers` (сериализация номеров с разделителем `\t`), `SpektrBorders`, `MskAddLookupResult`.
   - `db.py` — параметризованный слой SQLAlchemy для MySQL (`Options.get_connection_string()`) и MS SQL Server (`Options.get_MSSQL_connection_string()`), контекст текущего пользователя `Authorization.Login.LoginUser`.
   - `rq_service.py` — полный перенос серверной логики из `Main/src/java` (команды `Blocks`, `GETNominalCode`, `getCount_100`, `WriteMSKBlocks`, `WriteBlocksCancel`, `TestMSKRQ`, `isClose`, `CloseCancel`, `getCloseMskByDate`, `Log`).
   - `repository.py` — порт `Opr.Spektr.Data`, `Opr.Spektr.Options`, `MSK.PSI.Data` и `MSKRecord` (классификатор групп `I–IV` и `А/Б`, 14-уровневый алгоритм подбора пар `get_join_blocks`, редактирование `psidata.Filtr_Freq`, управление `Spektr_MSK` и `Spektr_Komplekt`).
   - `komplekt.py` — порт `Opr.Spektr.Komplekt` (сборка блоков БР-1..БР-4, подбор ёмкостей `Cn`, сохранение/загрузка/удаление, отмена и восстановление RQ).
   - `excel_export.py` — 4-листовой экспорт ведомости комплекта в `.xlsx` (`openpyxl`) и выгрузка таблицы ПСИ в `.csv`.
   - `windows.py` — интерфейс на DearPyGui для всех 8 форм с регистрацией в `window_manager.py`.
   - `tests/test_spektr_komplekt.py` — модульные тесты ключевых алгоритмов.
2. `Main_Menu.py` — добавлен пункт меню **Измерения → Комплектация Спектр** с защищённым импортом `Spektr_Komplekt.create_spektr_komplekt_window`.

## Установка в DashBoard_New

1. Распакуйте архив в корень репозитория `DashBoard_New` (ветка `Spc_Select_Test`), подтвердив замену `Main_Menu.py`.
2. Убедитесь, что в окружении установлены зависимости `DashBoard_New` (`dearpygui`, `sqlalchemy`, `mysql-connector-python`, `pyodbc`, `openpyxl`).
3. Проверьте строки подключения в `Options.py` (`get_connection_string()` и `get_MSSQL_connection_string()`).
4. Запустите тесты: `python -m unittest Spektr_Komplekt/tests/test_spektr_komplekt.py`.
5. Запустите `python main.py` и откройте **Измерения → Комплектация Спектр**.
