from Temperature_Measure import _layout
from Temperature_Measure import _theme


def create_measure_window(dpg):
    pos, size = _layout.compute_main_layout()["measure_window"]
    with dpg.window(label="Обработка измерений",
                    width=size[0], height=size[1], pos=pos,
                    tag='measure_window'):
        _theme.section("Карточка файла")
        # file_inf_gr - родитель для метки "Архив", тег не менять.
        with dpg.group(tag='file_inf_gr'):
            with dpg.group(horizontal=True):
                _theme.field("Установка", "machine_name", 140, readonly=True)
                _theme.field("Тип", "machine_type", 170, readonly=True)
                _theme.field("Файл", "file_name", 280, readonly=True)
                _theme.field("Поверка, дн.", "poverka_actual_dif", 130,
                             readonly=True)
        _theme.hint(
            'ПКМ по позиции, спецификации, номерам, МСК и ID круга - дополнительные '
            'действия. "ПУСК" обрабатывает строку, ПКМ по нему - все строки.'
        )
        dpg.add_separator()
        dpg.add_text(
            "Файл не выбран. Слева выберите установку и откройте файл - "
            "здесь появится список программ.",
            tag="measure_empty_hint",
            color=_theme.MUTED_RGB,
            wrap=size[0] - 40,
        )
    _theme.bind("measure_window")
    for tag in ("machine_name", "machine_type", "file_name",
                "poverka_actual_dif"):
        _theme.bind_display(tag)
