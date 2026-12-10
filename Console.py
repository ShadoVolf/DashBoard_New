import dearpygui.dearpygui as dpg
import sys
from io import StringIO

from theme_settings import ui_theme
from Temperature_Measure import _layout


class ConsoleManager:
    def __init__(self):
        self.console_window_tag = "##CONSOLE_WINDOW"
        self.console_widget_tag = "##CONSOLE_WIDGET"
        self.original_stdout = sys.stdout
        self.original_stderr = sys.stderr
        self.capture_buffer = StringIO()

        # Перенаправляем вывод
        sys.stdout = self
        sys.stderr = self

    def write(self, text):
        self.capture_buffer.write(text)
        self.original_stdout.write(text)

        if dpg.does_item_exist(self.console_widget_tag):
            current_text = dpg.get_value(self.console_widget_tag)
            new_text = f"{current_text}{text}"
            dpg.set_value(self.console_widget_tag, new_text)
            dpg.configure_item(self.console_widget_tag, tracked=True, track_offset=1.0)

    def flush(self):
        self.capture_buffer.flush()
        self.original_stdout.flush()

    def clear_console(self):
        self.capture_buffer = StringIO()
        if dpg.does_item_exist(self.console_widget_tag):
            dpg.set_value(self.console_widget_tag, "")

    def create_console(self):
        if not dpg.does_item_exist(self.console_window_tag):
            pos, size = _layout.dialog_rect(
                fraction_w=0.68, fraction_h=0.72,
                min_w=640, min_h=420, max_w=1300, max_h=900,
            )
            with dpg.window(
                    tag=self.console_window_tag,
                    label="Консоль",
                    width=size[0],
                    height=size[1],
                    pos=pos,
                    show=True,
                    on_close=self.close_console
            ):
                with dpg.group(horizontal=True):
                    ui_theme.text("Журнал вывода (stdout / stderr)", role="accent")
                    dpg.add_spacer(width=16)
                    dpg.add_button(label="Очистить", width=100, callback=self.clear_console)
                dpg.add_separator()
                dpg.add_input_text(
                    tag=self.console_widget_tag,
                    multiline=True,
                    readonly=True,
                    width=-1,
                    height=-1,
                    tracked=True,
                    track_offset=1.0
                )
            dpg.set_value(self.console_widget_tag, self.capture_buffer.getvalue())
            ui_theme.bind(self.console_window_tag)
            ui_theme.bind_display(self.console_widget_tag)

    def close_console(self):
        if dpg.does_item_exist(self.console_window_tag):
            dpg.delete_item(self.console_window_tag)

    def toggle_console(self):
        if dpg.does_item_exist(self.console_window_tag):
            self.close_console()
        else:
            self.create_console()
