# -*- coding: utf-8 -*-
"""
Предсказание спецификаций sklearn-моделью (HistGradientBoostingClassifier).

Артефакты модели лежат в папке 'spc_model' рядом с программой:
  preprocessor.joblib, classifier.joblib, label_encoder.joblib,
  features.joblib (обучаются скриптом tran_spc_model.py).

Публичный API (используется Options.py и Analyze_Data.py):
  get_model(force_reload=False)      -> dict | None
  predict_spc(sample, top_k=3)       -> (best_label, [(label, prob), ...])
  rank_spc_list_with_ai(candidates, sample, top_k=5) -> list[str]
  ensure_db_table()                  -> bool
  save_model_to_db(name, note)       -> bool
  load_model_from_db(name)           -> bool
"""

import os
import sys
import time
import pickle

import joblib
import numpy as np
import pandas as pd

MODEL_DIR_NAME = 'spc_model'
_ARTIFACT_FILES = ('preprocessor.joblib', 'classifier.joblib',
                   'label_encoder.joblib', 'features.joblib')

_bundle = None


def _app_directory() -> str:
    """Каталог программы (без импорта Options, чтобы не зациклить импорты)."""
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    argv0 = os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else ''
    if argv0:
        d = os.path.dirname(argv0)
        if d:
            return d
    return os.getcwd()


def get_model_directory() -> str:
    return os.path.join(_app_directory(), MODEL_DIR_NAME)


def _artifacts_present(model_dir: str) -> bool:
    return all(os.path.isfile(os.path.join(model_dir, f)) for f in _ARTIFACT_FILES)


def get_model(force_reload: bool = False):
    """
    Лениво загружает артефакты модели.

    Возвращает dict {'prep', 'clf', 'le', 'features', 'loaded_at'}
    или None, если артефакты не найдены / не загрузились.
    """
    global _bundle
    if _bundle is not None and not force_reload:
        return _bundle
    model_dir = get_model_directory()
    if not _artifacts_present(model_dir):
        print(f'[SpcAI] артефакты модели не найдены в {model_dir}', flush=True)
        return None
    try:
        t0 = time.time()
        prep = joblib.load(os.path.join(model_dir, 'preprocessor.joblib'))
        clf = joblib.load(os.path.join(model_dir, 'classifier.joblib'))
        le = joblib.load(os.path.join(model_dir, 'label_encoder.joblib'))
        features = joblib.load(os.path.join(model_dir, 'features.joblib'))
        _bundle = {
            'prep': prep,
            'clf': clf,
            'le': le,
            'features': list(features),
            'loaded_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        }
        print(f'[SpcAI] модель загружена из {model_dir} '
              f'за {time.time() - t0:.1f} с', flush=True)
        return _bundle
    except Exception as e:
        print(f'[SpcAI] ошибка загрузки модели: {e}', flush=True)
        _bundle = None
        return None


def _sample_frame(sample: dict) -> pd.DataFrame:
    """DataFrame с колонками в порядке FEATURES модели."""
    bundle = get_model()
    if bundle is None:
        return None
    features = bundle['features']
    data = {}
    for col in features:
        v = sample.get(col)
        try:
            data[col] = float(v) if v is not None else np.nan
        except (TypeError, ValueError):
            data[col] = np.nan
    return pd.DataFrame([data])[features]


def _proba(sample: dict):
    """Вероятности по всем классам: (classes, probs) или None."""
    bundle = get_model()
    if bundle is None:
        return None
    frame = _sample_frame(sample)
    if frame is None:
        return None
    x = bundle['prep'].transform(frame.to_numpy(dtype=np.float64))
    proba = bundle['clf'].predict_proba(x)[0]
    return bundle['le'].classes_, proba


def predict_spc(sample: dict, top_k: int = 3):
    """
    Предсказание спецификации по признакам измерения.

    sample: dict с ключами FEATURES ('Nominal', 'F', 'R', 'C0', 'Cq', 'Q').
    Возвращает (best_label, [(label, prob), ...]) или (None, []).
    """
    try:
        pr = _proba(sample)
        if pr is None:
            return None, []
        classes, proba = pr
        order = np.argsort(proba)[::-1]
        top = [(str(classes[i]), round(float(proba[i]), 4))
               for i in order[:max(1, int(top_k))]]
        best = top[0][0] if top else None
        return best, top
    except Exception as e:
        print(f'[SpcAI] predict_spc: {e}', flush=True)
        return None, []


def rank_spc_list_with_ai(candidates, sample: dict, top_k: int = 5):
    """
    Переупорядочивает список кандидатов спецификаций по вероятности модели.

    candidates: список строк (имён спецификаций).
    Возвращает новый список, отсортированный по убыванию вероятности.
    Кандидаты, которых нет в классах модели, остаются в конце списка.
    """
    try:
        if not candidates:
            return list(candidates)
        pr = _proba(sample)
        if pr is None:
            return list(candidates)
        classes, proba = pr
        prob_map = {str(c): float(p) for c, p in zip(classes, proba)}
        known = [c for c in candidates if c in prob_map]
        unknown = [c for c in candidates if c not in prob_map]
        known.sort(key=lambda c: prob_map[c], reverse=True)
        # уникальность с сохранением порядка
        seen = set()
        ranked = []
        for c in known[:max(1, int(top_k))] + known[max(1, int(top_k)):]:
            if c not in seen:
                seen.add(c)
                ranked.append(c)
        for c in unknown:
            if c not in seen:
                ranked.append(c)
        return ranked
    except Exception as e:
        print(f'[SpcAI] rank_spc_list_with_ai: {e}', flush=True)
        return list(candidates)


# ---------------------------------------------------------------------------
# Хранение модели в БД (coordinator, таблица spc_model_store)
# ---------------------------------------------------------------------------

def _engine():
    from Options import get_connection_string
    from sqlalchemy import create_engine
    return create_engine(get_connection_string(), pool_pre_ping=True)


def ensure_db_table() -> bool:
    """Создаёт таблицу spc_model_store, если её нет."""
    try:
        from sqlalchemy import text
        with _engine().begin() as conn:
            conn.execute(text(
                'CREATE TABLE IF NOT EXISTS spc_model_store ('
                '  id INT AUTO_INCREMENT PRIMARY KEY,'
                '  name VARCHAR(100) NOT NULL,'
                '  note VARCHAR(255) NULL,'
                '  created_at DATETIME NOT NULL,'
                '  payload LONGBLOB NOT NULL,'
                '  model_meta TEXT NULL'
                ')'
            ))
        return True
    except Exception as e:
        print(f'[SpcAI] ensure_db_table: {e}', flush=True)
        return False


def save_model_to_db(name: str = 'spc_model', note: str = '') -> bool:
    """Сохраняет текущие артефакты модели с диска в БД одним BLOB."""
    try:
        from sqlalchemy import text
        model_dir = get_model_directory()
        if not _artifacts_present(model_dir):
            print(f'[SpcAI] нет артефактов для сохранения в {model_dir}',
                  flush=True)
            return False
        data = {}
        for f in _ARTIFACT_FILES:
            with open(os.path.join(model_dir, f), 'rb') as fh:
                data[f] = fh.read()
        payload = pickle.dumps(data)
        meta = f'files={list(data.keys())}'
        with _engine().begin() as conn:
            conn.execute(text(
                'INSERT INTO spc_model_store (name, note, created_at, '
                'payload, model_meta) VALUES (:n, :note, NOW(), :p, :m)'
            ), {'n': name, 'note': note, 'p': payload, 'm': meta})
        print(f'[SpcAI] модель сохранена в БД: {name} '
              f'({len(payload)} байт)', flush=True)
        return True
    except Exception as e:
        print(f'[SpcAI] save_model_to_db: {e}', flush=True)
        return False


def load_model_from_db(name: str = 'spc_model') -> bool:
    """Загружает последнюю версию модели из БД и раскладывает на диск."""
    try:
        from sqlalchemy import text
        with _engine().begin() as conn:
            row = conn.execute(text(
                'SELECT payload FROM spc_model_store WHERE name = :n '
                'ORDER BY id DESC LIMIT 1'
            ), {'n': name}).fetchone()
        if row is None:
            print(f'[SpcAI] в БД нет модели {name}', flush=True)
            return False
        data = pickle.loads(bytes(row[0]))
        model_dir = get_model_directory()
        os.makedirs(model_dir, exist_ok=True)
        for f, blob in data.items():
            with open(os.path.join(model_dir, f), 'wb') as fh:
                fh.write(blob)
        get_model(force_reload=True)
        print(f'[SpcAI] модель {name} восстановлена в {model_dir}',
              flush=True)
        return True
    except Exception as e:
        print(f'[SpcAI] load_model_from_db: {e}', flush=True)
        return False
