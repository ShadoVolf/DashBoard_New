# Интеграция модуля Комплектация Спектр в DashBoard_New (ветка Spc_Select_Test)

## Состав изменений в архиве

1. `Spektr_Komplekt/` - независимый пакет в корне проекта `DashBoard_New`:
   - `constants.py` - константы приоритетов (`PRIORITY_LIST`), схема 43 позиций блоков `БР-1..БР-4`, поля и цветовая схема индикации.
   - `models.py` - `PsiNumbers`, `SpektrBorders`, `MskAddLookupResult`.
   - `db.py` - слой SQLAlchemy Core с поддержкой `expanding` IN-параметров, чанкинга и атомарных транзакций (`mysql_tx` / `mssql_tx`) для MySQL и MS SQL Server.
   - `rq_service.py` - перенос серверных команд из `Main/src/java` (`Blocks`, `GETNominalCode`, `getCount_100` через `TOP 1`, `WriteMSKBlocks`, `WriteBlocksCancel`, `TestMSKRQ`, `isClose`, `CloseCancel`, `getCloseMskByDate`, `Log`) с пакетным `execute_batch` и векторизованным `CASE UPDATE` в MSSQL.
   - `repository.py` - порт `Opr.Spektr.Data` с векторизованной SQL-фильтрацией и `CASE`-классификацией (`GroupF`/`GroupTCH`) на стороне БД, bulk `CASE`-обновлениями (`update_msk_numbers_batch`, `update_psi_filtr_freq`) и сессионной бронью резонаторов.
   - `komplekt.py` - порт `Opr.Spektr.Komplekt` (сборка `БР-1..БР-4`, расчёт сводки, подбор `Cn`, пакетное сохранение через единый `bulk CASE UPDATE` и блокировка резонаторов).
   - `excel_export.py` - 4-листовой экспорт ведомости в `.xlsx` (`openpyxl`), цветная печать в альбомный A4 PDF (`reportlab`) и выгрузка ПСИ в `.csv`.
   - `windows.py` - адаптивный полноэкранный интерфейс на DearPyGui (таблица МСК с контекстным меню ПКМ, встроенная цветная индикация комплекта, компактный структурированный лог, авто-сброс блокировки при закрытии).
   - `tests/test_spektr_komplekt.py` - модульные тесты ключевых алгоритмов, векторизованных SQL-пакетов, блокировки и архива.
2. `Main_Menu.py` - пункт меню **Измерения -> Комплектация Спектр** с защищённым импортом `Spektr_Komplekt.create_spektr_komplekt_window`.

## Установка в DashBoard_New

1. Распакуйте архив в корень репозитория `DashBoard_New` (ветка `Spc_Select_Test`), подтвердив замену `Main_Menu.py` и файлов `Spektr_Komplekt/`.
2. Убедитесь, что установлены зависимости: `dearpygui`, `sqlalchemy`, `mysql-connector-python`, `pyodbc`, `openpyxl`, `reportlab`.
3. Проверьте строки подключения в `Options.py` (`get_connection_string()` и `get_MSSQL_connection_string()`).
4. Запустите тесты: `python -m unittest Spektr_Komplekt/tests/test_spektr_komplekt.py`.
5. Запустите `python main.py` и откройте **Измерения -> Комплектация Спектр**.
