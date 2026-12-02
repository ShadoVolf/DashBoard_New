"""Константы модуля Комплектация Спектр (паритет с Opr.Spektr)."""

from __future__ import annotations

# Теги окон DearPyGui для window_manager
WINDOW_MAIN_TAG = "SpektrKomplekt_MainWindow"
WINDOW_KOMPLEKT_TAG = "SpektrKomplekt_ViewWindow"
WINDOW_VIEW_DATA_TAG = "SpektrKomplekt_ViewDataWindow"
WINDOW_FREQ_TAG = "SpektrKomplekt_FreqWindow"
WINDOW_ADD_MSK_TAG = "SpektrKomplekt_AddMskWindow"
WINDOW_LOAD_TAG = "SpektrKomplekt_LoadWindow"
WINDOW_ARCHIVE_TAG = "SpektrKomplekt_ArchiveWindow"
WINDOW_OPTIONS_TAG = "SpektrKomplekt_OptionsWindow"

# Параметры отбора пар резонаторов (Data.java: isF, isR, getBlokMaxR/MinF/MinR)
DELTA_F_LIMIT_HZ = 250.0
R_MAX_OHM = 130.0
FILTR_FREQ_SENTINEL = 1e30
FILTR_FREQ_VISIBLE_THRESHOLD = 1e25

# Порядок приоритетов групп точности (F) и ТЧХ (А/Б) из PrioritetList (Data.java)
# Формат кортежа: (priority, begin_f, begin_tch, end_f, end_tch)
PRIORITY_LIST: tuple[tuple[int, str, str, str, str], ...] = (
    (1, "I", "А", "II", "А"),
    (2, "IV", "А", "III", "А"),
    (3, "II", "А", "III", "А"),
    (4, "II", "А", "II", "А"),
    (5, "III", "А", "II", "А"),
    (6, "III", "А", "III", "А"),
    (7, "I", "А", "II", "Б"),
    (8, "IV", "А", "III", "Б"),
    (9, "I", "Б", "II", "А"),
    (10, "IV", "Б", "III", "А"),
    (11, "II", "Б", "III", "А"),
    (12, "II", "Б", "II", "А"),
    (13, "III", "Б", "II", "А"),
    (14, "III", "Б", "III", "А"),
)


# Схема блоков БР-1..БР-4 (Komplekt.CreateBR: 10 + 11 + 11 + 11 = 43 позиции)
# Позиции от -21 до +21; для отрицательных блоков порядок обратный (от -12 к -21, от -1 к -11)
def build_br_positions() -> dict[str, list[str]]:
    br: dict[str, list[str]] = {}
    count_all = 0
    for i in range(4):
        block_name = str(i + 1)
        count = 10 if i == 0 else 11
        positions: list[int] = []
        for _ in range(count):
            positions.append(-21 + count_all)
            count_all += 1
        if positions and positions[0] < 0:
            positions.reverse()
        br[block_name] = [str(p) for p in positions]
    return br


BR_POSITIONS: dict[str, list[str]] = build_br_positions()

# Поля таблиц MySQL (Data.java)
PSI_FIELDS = (
    "Measure_ID",
    "MSK",
    "N",
    "Fmax",
    "Fmin",
    "Filtr_Freq",
    "R",
    "RR1",
)

MSK_FIELDS = (
    "MSK",
    "MSK_ID",
    "Nominal",
    "Count",
    "Numbers",
    "Measure_ID",
)

SPEKTR_ID_FIELDS = (
    "ID",
    "Type",
    "DateTime",
    "Serial_N",
)

SPEKTR_KOMPLEKT_FIELDS = (
    "Komplekt_ID",
    "Position",
    "Serial_N",
    "Type",
    "N1",
    "MSK1",
    "Measure_ID1",
    "Cn1",
    "N2",
    "MSK2",
    "Measure_ID2",
    "Cn2",
)

SPEKTR_OPTIONS_FIELDS = (
    "Login_ID",
    "GroupA_Fmin_min",
    "GroupA_Fmin_max",
    "GroupA_Fmax_min",
    "GroupA_Fmax_max",
    "GroupB_Fmin_min",
    "GroupB_Fmin_max",
    "GroupB_Fmax_min",
    "GroupB_Fmax_max",
    "GroupF_1_Min",
    "GroupF_1_Max",
    "GroupF_2_Min",
    "GroupF_2_Max",
    "GroupF_3_Min",
    "GroupF_3_Max",
    "GroupF_4_Min",
    "GroupF_4_Max",
)

DEFAULT_BORDERS: dict[str, float] = {
    "Login_ID": 0,
    "GroupA_Fmin_min": -30.0,
    "GroupA_Fmin_max": 0.0,
    "GroupA_Fmax_min": 0.0,
    "GroupA_Fmax_max": 30.0,
    "GroupB_Fmin_min": -50.0,
    "GroupB_Fmin_max": -30.0,
    "GroupB_Fmax_min": 30.0,
    "GroupB_Fmax_max": 50.0,
    "GroupF_1_Min": -500.0,
    "GroupF_1_Max": -150.0,
    "GroupF_2_Min": -150.0,
    "GroupF_2_Max": 0.0,
    "GroupF_3_Min": 0.0,
    "GroupF_3_Max": 150.0,
    "GroupF_4_Min": 150.0,
    "GroupF_4_Max": 500.0,
}

# Цвета строк и индикаторов в DearPyGui таблицах (RGBA)
COLOR_PAIR_OK = (22, 163, 74, 65)
COLOR_PAIR_WARN = (217, 119, 6, 75)
COLOR_PAIR_MISSING = (220, 38, 38, 68)
COLOR_SLOT_UNUSED = (100, 116, 139, 38)

COLOR_TEXT_OK = (74, 222, 128)
COLOR_TEXT_WARN = (251, 191, 36)
COLOR_TEXT_ERR = (248, 113, 113)
COLOR_TEXT_MUTED = (148, 163, 184)
COLOR_TEXT_INFO = (125, 211, 252)
