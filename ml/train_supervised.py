"""Supervised ML engine training: RandomForest + HistGradientBoosting calibrated ensemble."""

from __future__ import annotations

import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import (
    HistGradientBoostingClassifier,
    RandomForestClassifier,
    VotingClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def train_baseline_logistic(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    random_state: int = 42,
) -> Pipeline:
    """Train a fast class-balanced Logistic Regression baseline for quantitative comparison."""
    pipe = Pipeline(
        [
            ("scaler", StandardScaler()),
            (
                "clf",
                LogisticRegression(
                    max_iter=1000,
                    class_weight="balanced",
                    random_state=random_state,
                ),
            ),
        ]
    )
    pipe.fit(X_train, y_train)
    return pipe


def train_supervised_ensemble(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    random_state: int = 42,
) -> CalibratedClassifierCV:
    """Train a class-balanced RF + HistGradientBoosting soft-voting ensemble with calibration."""
    rf = RandomForestClassifier(
        n_estimators=150,
        max_depth=14,
        min_samples_leaf=3,
        class_weight="balanced_subsample",
        random_state=random_state,
        n_jobs=-1,
    )
    hgb = HistGradientBoostingClassifier(
        max_iter=200,
        max_depth=6,
        learning_rate=0.05,
        class_weight="balanced",
        random_state=random_state,
    )
    ensemble = VotingClassifier(
        estimators=[("rf", rf), ("hgb", hgb)],
        voting="soft",
        weights=[0.45, 0.55],
    )

    positives = int(y_train.sum())
    cv_folds = 3 if positives >= 15 else 2
    method = "isotonic" if positives >= 100 else "sigmoid"

    tscv = TimeSeriesSplit(n_splits=cv_folds)
    has_both_classes_per_fold = all(
        y_train.iloc[tr_idx].nunique() == 2 and y_train.iloc[va_idx].nunique() == 2
        for tr_idx, va_idx in tscv.split(X_train)
    )
    cv_strategy = tscv if has_both_classes_per_fold else cv_folds

    calibrated = CalibratedClassifierCV(
        estimator=ensemble,
        method=method,
        cv=cv_strategy,
    )
    calibrated.fit(X_train, y_train)
    return calibrated
