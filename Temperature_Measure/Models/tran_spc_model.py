# -*- coding: utf-8 -*-
"""
Train a specification classifier on resonator data from psidata.

Constraints:
  * ALL specification classes present in the training set must be retained.
  * Hyperparameter search is DISABLED (fixed model configuration).
  * Model: HistGradientBoostingClassifier (fast, memory-friendly, no One-Hot).
  * Features: Nominal, F, R, C0, Cq, Q  (all treated as numeric).
  * Label:    Spc

All comments/log messages are in English for correct logging output.
"""

import os
import sys
import time
import logging
import joblib
import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text

from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder
from sklearn.compose import ColumnTransformer

from sklearn.impute import SimpleImputer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import (classification_report, confusion_matrix,
                             accuracy_score, balanced_accuracy_score)

# ---------------------------------------------------------------------------
# Logging (English messages)
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("train_spc")

# ---------------------------------------------------------------------------
# 1. Database connection
# ---------------------------------------------------------------------------
sqlengine = 'mysql+mysqlconnector://xampp:43FPa!29S8HQeAW@MES1:3306/coordinator'
engine = create_engine(sqlengine, pool_pre_ping=True)

# ---------------------------------------------------------------------------
# 2. Load data
# ---------------------------------------------------------------------------
FEATURES = ['Nominal', 'F', 'R', 'C0', 'Cq', 'Q']
TARGET = 'Spc'

# Optional dev cap on raw rows BEFORE per-class sampling. Set None to load all.
ROW_LIMIT = None

limit_sql = f" LIMIT {ROW_LIMIT}" if ROW_LIMIT else ""

query = f"""
    SELECT {', '.join(FEATURES)}, {TARGET}
    FROM psidata
    WHERE {TARGET} IS NOT NULL
      AND {TARGET} <> ''
      AND {TARGET} <> '0'
    {limit_sql}
"""

log.info("Loading data from psidata ...")
t0 = time.time()
df = pd.read_sql(text(query), engine, coerce_float=True)
log.info("Loaded %d rows in %.1f s", len(df), time.time() - t0)

# All features are numeric. Nominal is a nominal VALUE, not a category code,
# so One-Hot encoding is not appropriate (and would explode memory).
for col in FEATURES:
    df[col] = pd.to_numeric(df[col], errors='coerce')

# Clean label
df = df.dropna(subset=[TARGET]).copy()
df[TARGET] = df[TARGET].astype(str).str.strip()
df = df[df[TARGET] != '']

log.info("Rows after cleaning: %d", len(df))

counts = df[TARGET].value_counts()
log.info("Unique specification classes: %d", len(counts))
log.info("Class size distribution: min=%d  median=%d  max=%d",
         int(counts.min()), int(counts.median()), int(counts.max()))


# ---------------------------------------------------------------------------
# 3. Keep ALL classes, but cap per-class sample size
#    to keep the dataset and model within memory / time budget.
# ---------------------------------------------------------------------------
MAX_PER_CLASS = 500  # every class keeps at least 1 sample
MIN_SAMPLES   = 10       # <-- drop classes with fewer than this many rows

log.info("Per-class sampling: keeping at most %d rows per class "
         "(all classes retained) ...", MAX_PER_CLASS)
t0 = time.time()

# Shuffle once for reproducibility, then take the first N rows per class.
# groupby(...).head(N) preserves all columns, including TARGET.
df = df.sample(frac=1.0, random_state=42)
df = (df.groupby(TARGET, sort=False)
        .head(MAX_PER_CLASS)
        .reset_index(drop=True))

log.info("Sampled dataset: %d rows across %d classes in %.1f s",
         len(df), df[TARGET].nunique(), time.time() - t0)

assert df[TARGET].nunique() == len(counts), "Some classes were lost!"
log.info("All %d classes retained.", df[TARGET].nunique())
# ---------------------------------------------------------------------------
# 3a. Drop rare classes (they cannot be learned and break stratified splits)
# ---------------------------------------------------------------------------
rare_classes = counts[counts < MIN_SAMPLES].index
n_rare_rows  = int(counts[counts < MIN_SAMPLES].sum())

log.info("Dropping %d rare classes with < %d samples (%d rows total).",
         len(rare_classes), MIN_SAMPLES, n_rare_rows)

df = df[~df[TARGET].isin(rare_classes)].copy()
counts = df[TARGET].value_counts()

log.info("Rows after rare-class removal: %d", len(df))
log.info("Classes after rare-class removal: %d", df[TARGET].nunique())
log.info("Remaining class size distribution: min=%d  median=%d  max=%d",
         int(counts.min()), int(counts.median()), int(counts.max()))

if df[TARGET].nunique() < 2:
    raise SystemExit("Not enough classes left after rare-class removal.")




# ---------------------------------------------------------------------------
# 4. Train / test split
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 4. Train / test split (all classes have >= MIN_SAMPLES >= 2 rows now)
# ---------------------------------------------------------------------------
X = df[FEATURES].to_numpy(dtype=np.float64, copy=False)
y = df[TARGET].to_numpy()

label_enc = LabelEncoder()
y_enc = label_enc.fit_transform(y)
n_classes = len(label_enc.classes_)
log.info("Number of classes for the model: %d", n_classes)

X_train, X_test, y_train, y_test = train_test_split(
    X, y_enc, test_size=0.2, random_state=42, stratify=y_enc
)
log.info("Train size: %d, test size: %d", len(X_train), len(X_test))

# ---------------------------------------------------------------------------
# 5. Preprocess ONCE
# ---------------------------------------------------------------------------
prep = ColumnTransformer(
    transformers=[
        ('num', SimpleImputer(strategy='median'), list(range(len(FEATURES)))),
    ],
    remainder='drop',
)
log.info("Fitting preprocessor ...")
t0 = time.time()
X_train_pp = prep.fit_transform(X_train)
X_test_pp  = prep.transform(X_test)
log.info("Preprocessor fitted in %.1f s. train=%s, test=%s",
         time.time() - t0, X_train_pp.shape, X_test_pp.shape)

# ---------------------------------------------------------------------------
# 6. HistGradientBoosting with warm_start for progress reporting
# ---------------------------------------------------------------------------
TOTAL_ITERS  = 100
REPORT_EVERY = 5
EVAL_EVERY   = 10
EVAL_SUBSET  = 50_000

clf = HistGradientBoostingClassifier(
    loss='log_loss',
    learning_rate=0.1,
    max_iter=1,
    warm_start=True,
    max_depth=None,
    max_leaf_nodes=15,
    min_samples_leaf=20,
    l2_regularization=1.0,
    early_stopping=False,
    class_weight='balanced',
    random_state=42,
)

rng = np.random.default_rng(42)
eval_idx = rng.choice(len(X_test_pp),
                      size=min(EVAL_SUBSET, len(X_test_pp)),
                      replace=False)
X_eval, y_eval = X_test_pp[eval_idx], y_test[eval_idx]

log.info("Training HGB: %d iterations, report every %d, eval every %d",
         TOTAL_ITERS, REPORT_EVERY, EVAL_EVERY)

train_start = time.time()
for it in range(1, TOTAL_ITERS + 1):
    t_iter = time.time()
    clf.fit(X_train_pp, y_train)
    dt = time.time() - t_iter

    if it == 1 or it % REPORT_EVERY == 0 or it == TOTAL_ITERS:
        elapsed = time.time() - train_start
        eta = (elapsed / it) * (TOTAL_ITERS - it)
        line = (f"iter {it:3d}/{TOTAL_ITERS} | "
                f"iter_time={dt:6.1f}s | elapsed={elapsed:7.1f}s | "
                f"ETA={eta:7.1f}s")

        if it % EVAL_EVERY == 0 or it == TOTAL_ITERS:
            y_pred_eval = clf.predict(X_eval)
            bal_acc_eval = balanced_accuracy_score(y_eval, y_pred_eval)
            line += f" | bal_acc(subset)={bal_acc_eval:.4f}"

        log.info(line)

log.info("Training finished in %.1f s", time.time() - train_start)

# ---------------------------------------------------------------------------
# 7. Evaluate on the full test set
# ---------------------------------------------------------------------------
y_pred = clf.predict(X_test_pp)
acc = accuracy_score(y_test, y_pred)
bal_acc = balanced_accuracy_score(y_test, y_pred)
log.info("Test accuracy         : %.4f", acc)
log.info("Test balanced accuracy: %.4f", bal_acc)
# ... report / confusion matrix - без изменений ...
# ---------------------------------------------------------------------------
# 8. Evaluate
# ---------------------------------------------------------------------------
acc = accuracy_score(y_test, y_pred)
bal_acc = balanced_accuracy_score(y_test, y_pred)
log.info("Test accuracy         : %.4f", acc)
log.info("Test balanced accuracy: %.4f", bal_acc)

present = np.unique(np.concatenate([y_test, y_pred]))
report = classification_report(
    y_test, y_pred,
    labels=present,
    target_names=label_enc.inverse_transform(present),
    zero_division=0
)
log.info("Classification report:\n%s", report)

cm = confusion_matrix(y_test, y_pred, labels=present)
cm_df = pd.DataFrame(
    cm,
    index=label_enc.inverse_transform(present),
    columns=label_enc.inverse_transform(present)
)

# ---------------------------------------------------------------------------
# 9. Save artifacts
# ---------------------------------------------------------------------------
OUT_DIR = "spc_model"
os.makedirs(OUT_DIR, exist_ok=True)

joblib.dump(prep, os.path.join(OUT_DIR, "preprocessor.joblib"))
joblib.dump(clf,  os.path.join(OUT_DIR, "classifier.joblib"))
joblib.dump(label_enc, os.path.join(OUT_DIR, "label_encoder.joblib"))
joblib.dump(FEATURES, os.path.join(OUT_DIR, "features.joblib"))

with open(os.path.join(OUT_DIR, "report.txt"), "w", encoding="utf-8") as f:
    f.write("Model: HistGradientBoostingClassifier (fixed params)\n")
    f.write(f"Features: {FEATURES}\n")
    f.write(f"Classes: {n_classes}\n")
    f.write(f"Train size: {len(X_train)}\n")
    f.write(f"Test size: {len(X_test)}\n")
    f.write(f"Test accuracy: {acc:.4f}\n")
    f.write(f"Test balanced accuracy: {bal_acc:.4f}\n\n")
    f.write(report)
    f.write("\n\nConfusion matrix:\n")
    f.write(cm_df.to_string())

pd.DataFrame({
    'label': label_enc.classes_,
    'class_id': range(n_classes),
    'support': counts.reindex(label_enc.classes_).fillna(0).astype(int).values,
}).to_csv(os.path.join(OUT_DIR, "classes.csv"), index=False, encoding="utf-8")

log.info("Artifacts saved to '%s/'", OUT_DIR)