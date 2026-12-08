"""Фоновый монитор модуля «Автообработка протоколов».

Работает по паттерну контроллеров проекта (см. main.py:
builtins.register_controller + process_queue в главном цикле):

  * поток-опросник (poll thread) раз в POLL_INTERVAL_SEC секунд
    проверяет в БД задания в статусе «waiting» и ищет появление
    ожидаемых файлов данных (saunders + machines + files);
  * найденный файл атомарно «захватывается» (claim_job) — при работе
    нескольких операторов задание берёт только один экземпляр;
  * обработка выполняется в отдельном потоке-обработчике;
  * все обновления UI передаются через очередь и разбираются
    методом process_queue() в главном потоке DearPyGui.
"""
import queue
import threading
import traceback

import pandas as pd

from Auto_Protocol import constants as C
from Auto_Protocol import db
from Auto_Protocol.processor import run_job


class AutoProtocolController:
    """Контроллер фонового режима автообработки.

    Регистрируется через builtins.register_controller(controller);
    main.py в главном цикле вызывает process_queue().
    """

    def __init__(self):
        self.ui_queue = queue.Queue()
        self._stop_event = threading.Event()
        self._poll_thread = None
        self._started = False
        self.on_event = lambda event, payload: None  # хук для UI

    # ---------------------------------------------------------------
    # Запуск / остановка
    # ---------------------------------------------------------------
    def start(self):
        """Запускает монитор (идемпотентно)."""
        if self._started:
            return
        self._started = True
        db.init_db()
        db.log_message("Монитор автообработки запущен "
                       f"(период опроса {C.POLL_INTERVAL_SEC} c)")
        self._poll_thread = threading.Thread(
            target=self._poll_loop, daemon=True, name='AP-Monitor')
        self._poll_thread.start()

    def stop(self):
        self._stop_event.set()

    # ---------------------------------------------------------------
    # Поток-опросник
    # ---------------------------------------------------------------
    def _poll_loop(self):
        while not self._stop_event.is_set():
            try:
                self._poll_once()
            except Exception as exc:
                print(f"[Auto_Protocol] poll error: {exc}")
                traceback.print_exc()
                db.log_message(f"Ошибка цикла опроса: {exc}", level='ERROR')
            self._stop_event.wait(C.POLL_INTERVAL_SEC)

    def _poll_once(self):
        jobs = db.list_jobs(statuses=(C.ST_WAITING,))
        if jobs.empty:
            return
        for _, job_row in jobs.iterrows():
            if self._stop_event.is_set():
                return
            # NaN -> None (пустые необязательные поля задания)
            job = {k: (None if pd.isna(v) else v)
                   for k, v in job_row.to_dict().items()}
            found = db.find_file_for_job(job)
            if found is None:
                continue
            file_id = str(found['File_ID'])
            # файл уже обрабатывался другим заданием — не дублируем
            used = db.file_id_used(file_id, exclude_job_id=job['ID'])
            if used is not None:
                db.set_job_status(
                    job['ID'], C.ST_CANCELLED,
                    error_text=(f"Файл уже обработан заданием №{used['ID']} "
                                f"(оператор {used['Operator']})"),
                    finish=True)
                db.log_message(
                    f"Задание №{job['ID']}: файл {found['FileName']} "
                    f"(File_ID={file_id}) уже обработан заданием "
                    f"№{used['ID']} — задание закрыто",
                    job['ID'], job['Operator'], level='WARN')
                self.ui_queue.put(('refresh', None))
                continue
            # атомарный захват задания
            if db.claim_job(job['ID'], file_id):
                db.log_message(
                    f"Задание №{job['ID']}: обнаружен файл "
                    f"'{found['FileName']}' (File_ID={file_id}, "
                    f"дата {found['Date']}) — запуск обработки",
                    job['ID'], job['Operator'])
                self._dispatch(job, found)
            self.ui_queue.put(('refresh', None))

    def _dispatch(self, job, found_file):
        """Запускает обработку задания в отдельном потоке."""
        worker = threading.Thread(
            target=self._run_job_wrapper, daemon=True,
            name=f"AP-Job{job['ID']}",
            args=(job, found_file))
        worker.start()

    def _run_job_wrapper(self, job, found_file):
        try:
            run_job(job, found_file)
        except Exception as exc:
            traceback.print_exc()
            try:
                db.set_job_status(job['ID'], C.ST_ERROR,
                                  error_text=str(exc), finish=True)
                db.log_message(f"Задание №{job['ID']} завершилось ошибкой: "
                               f"{exc}", job['ID'], job['Operator'],
                               level='ERROR')
            except Exception:
                traceback.print_exc()
        finally:
            self.ui_queue.put(('refresh', None))

    # ---------------------------------------------------------------
    # Главный поток DearPyGui
    # ---------------------------------------------------------------
    def process_queue(self):
        """Разбирает очередь событий (вызывается из главного цикла)."""
        try:
            while True:
                event, payload = self.ui_queue.get_nowait()
                try:
                    self.on_event(event, payload)
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass


# Единственный экземпляр контроллера модуля
controller = AutoProtocolController()
