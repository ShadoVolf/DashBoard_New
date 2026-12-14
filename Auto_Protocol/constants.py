"""Константы модуля «Автообработка протоколов (отложенный запуск)»."""

# --------------------------------------------------------------------------
# Теги окон и виджетов DearPyGui
# --------------------------------------------------------------------------
MAIN_WINDOW_TAG = 'auto_protocol_window'
NEW_JOB_GROUP_TAG = 'ap_new_job_group'
MACHINE_COMBO_TAG = 'ap_machine_select'
FILE_NAME_TAG = 'ap_file_name_input'
SPC_FILTER_TAG = 'ap_spc_filter_input'
SPC_COMBO_TAG = 'ap_spc_combo_select'
SPC_REFRESH_BUTTON_TAG = 'ap_spc_refresh_button'
NUMBERS_TAG = 'ap_numbers_input'
NUMBERS_BUTTON_TAG = 'ap_numbers_button'
CONTROL_SLOTS_TAG = 'ap_control_slots_input'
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

# --- таблица позиций задания (МСК/партии) в форме нового задания ---
ITEMS_TABLE_TAG = 'ap_items_table'
ITEMS_CONTAINER_TAG = 'ap_items_container'
ADD_ITEM_BUTTON_TAG = 'ap_add_item_button'
ITEMS_INFO_TEXT_TAG = 'ap_items_info_text'

# --- окно выбора спецификаций позиции задания ---
SPEC_WINDOW_TAG = 'ap_spec_window'
SPEC_FILTER_TAG = 'ap_spec_filter_input2'
SPEC_COMBO_TAG = 'ap_spec_combo_select2'
SPEC_REFRESH_BUTTON_TAG = 'ap_spec_refresh_button2'
SPEC_ADD_BUTTON_TAG = 'ap_spec_add_button'
SPEC_CLEAR_BUTTON_TAG = 'ap_spec_clear_button'
SPEC_CLOSE_BUTTON_TAG = 'ap_spec_close_button'
SPEC_INFO_TEXT_TAG = 'ap_spec_info_text'

# --- вкладка «Архив» ---
ARCHIVE_TABLE_TAG = 'ap_archive_table'
ARCHIVE_CONTAINER_TAG = 'ap_archive_container'

# --- отдельная форма задания номеров (тип круга / круг / позиции) ---
NUMBERS_WINDOW_TAG = 'ap_numbers_window'
NUM_TYPE_COMBO_TAG = 'ap_num_type_select'
NUM_CIRCLE_COMBO_TAG = 'ap_num_circle_select'
NUM_CAP_CHECK_TAG = 'ap_num_hide_cap_check'
NUM_START_COMBO_TAG = 'ap_num_start_select'
NUM_END_COMBO_TAG = 'ap_num_end_select'
NUM_FIRST_INPUT_TAG = 'ap_num_first_input'
NUM_FILL_BUTTON_TAG = 'ap_num_fill_button'
NUM_CLEAR_BUTTON_TAG = 'ap_num_clear_button'
NUM_SAVE_BUTTON_TAG = 'ap_num_save_button'
NUM_TABLE_TAG = 'ap_num_table'
NUM_CONTAINER_TAG = 'ap_num_container'
NUM_STATUS_TAG = 'ap_num_status'
NUM_INFO_TEXT_TAG = 'ap_num_info_text'

# Значение пустого выбора спецификации в combo (означает авто-подбор)
SPC_AUTO_ITEM = 'Авто-подбор'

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
PROGRAM_TYPE = 'AutoProtocol ver 1.3'   # метка модуля для записей в логе
MAX_LOG_ROWS = 500          # сколько строк журнала показывать в UI
MAX_JOB_ROWS = 200          # сколько заданий показывать в каждой вкладке
MAX_SPC_ITEMS = 200         # максимум спецификаций в списке фильтра
MAX_ITEM_SPECS = 20         # максимум спецификаций на одну позицию задания
MAX_ITEM_SLOTS = 40         # максимум позиций (слотов) в одном задании

# Разделитель списков (спецификации, номера позиций) в БД и интерфейсе
LIST_SEPARATOR = '; '

# Метка контрольного образца (как в Temperature_Measure: МСК == 'K.O.')
CONTROL_MSK = 'K.O.'

# Колонки таблицы результатов, передаваемые в prepare_print_func
# (порядок соответствует распаковке кортежа в Measure_windows)
# data, data_status, spc_map, stat_df, spc, slot, protokol_type,
# result_df, data_temp, dpg, slot_m
