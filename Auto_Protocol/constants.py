"""Константы модуля «Автообработка протоколов (отложенный запуск)»."""

# --------------------------------------------------------------------------
# Теги окон и виджетов DearPyGui
# --------------------------------------------------------------------------
MAIN_WINDOW_TAG = 'auto_protocol_window'
NEW_JOB_GROUP_TAG = 'ap_new_job_group'
MACHINE_COMBO_TAG = 'ap_machine_select'
FILE_NAME_TAG = 'ap_file_name_input'
SPC_NAME_TAG = 'ap_spc_name_input'
NUMBERS_TAG = 'ap_numbers_input'
OUTPUT_COMBO_TAG = 'ap_output_mode_select'
PSI_TYPE_COMBO_TAG = 'ap_psi_type_select'
CREATE_JOB_BUTTON_TAG = 'ap_create_job_button'
AP_STATUS_TEXT_TAG = 'ap_status_text'
TAB_BAR_TAG = 'ap_tabs'
ACTIVE_TABLE_TAG = 'ap_active_table'
ACTIVE_CONTAINER_TAG = 'ap_active_container'
DONE_TABLE_TAG = 'ap_done_table'
DONE_CONTAINER_TAG = 'ap_done_container'
LOG_TABLE_TAG = 'ap_log_table'
LOG_CONTAINER_TAG = 'ap_log_container'
LOG_FILTER_TAG = 'ap_log_filter_input'

# --------------------------------------------------------------------------
# Статусы заданий (значения колонки Status в auto_protocol_jobs)
# --------------------------------------------------------------------------
ST_WAITING = 'waiting'        # задание создано, ждёт появления файла в БД
ST_PROCESSING = 'processing'  # файл найден, идёт обработка
ST_DONE = 'done'              # обработка и вывод протокола выполнены
ST_ERROR = 'error'            # ошибка обработки
ST_CANCELLED = 'cancelled'    # задание отменено оператором

ACTIVE_STATUSES = (ST_WAITING, ST_PROCESSING, ST_ERROR)
FINISHED_STATUSES = (ST_DONE, ST_CANCELLED)

# Человекочитаемые названия статусов для UI
STATUS_LABELS = {
    ST_WAITING: 'Ожидание файла',
    ST_PROCESSING: 'Обработка',
    ST_DONE: 'Выполнено',
    ST_ERROR: 'Ошибка',
    ST_CANCELLED: 'Отменено',
}

# --------------------------------------------------------------------------
# Способ вывода протокола (колонка Output_Mode в auto_protocol_jobs)
# --------------------------------------------------------------------------
OUT_FILE = 'file'      # только сохранить PDF в каталог протоколов
OUT_PRINT = 'print'    # открыть/отправить на печать (os.startfile)
OUT_BOTH = 'both'      # сохранить и напечатать

OUTPUT_MODES_UI = {
    'Файл': OUT_FILE,
    'Принтер': OUT_PRINT,
    'Файл + Принтер': OUT_BOTH,
}

# --------------------------------------------------------------------------
# Прочее
# --------------------------------------------------------------------------
POLL_INTERVAL_SEC = 30      # период опроса БД на появление файлов, сек
PROGRAM_TYPE = 'AutoProtocol ver 1.0'   # метка модуля для записей в логе
MAX_LOG_ROWS = 500          # сколько строк журнала показывать в UI
MAX_JOB_ROWS = 200          # сколько заданий показывать в каждой вкладке

# Колонки таблицы результатов, передаваемые в prepare_print_func
# (порядок соответствует распаковке кортежа в Measure_windows)
# data, data_status, spc_map, stat_df, spc, slot, protokol_type,
# result_df, data_temp, dpg, slot_m
