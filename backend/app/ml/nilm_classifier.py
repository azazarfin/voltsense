"""Module 1: Non-Intrusive Load Monitoring (NILM) Appliance Classifier.

Classifies the active electrical appliance plugged into the smart socket using
steady-state AC power signatures measured by the PZEM-004T v3.0 sensor.

Electrical Feature Engineering (IEEE 1459 AC Power Triangle):
  From raw [Active Power P (W), Power Factor PF], we derive two voltage-invariant
  quantities that distinguish resistive, inductive (motor), and non-linear SMPS
  loads even when Bangladesh grid voltage floats between 220 V and 265 V:
    - Apparent Power    S = P / max(PF, 0.05)                    [VA]
    - Non-Active Power  N = sqrt(max(0, S^2 - P^2))              [VAR]
      (combines fundamental reactive power Q and harmonic distortion D)

Models & Evaluation:
  - Primary   : Random Forest Classifier (n_estimators=100, max_depth=8)
  - Benchmark : StandardScaler + Distance-Weighted K-Nearest Neighbors (KNN)
  - Evaluation: Stratified K-Fold out-of-fold predictions (`cross_val_predict`)
    for unbiased confusion matrix and Precision/Recall/F1 (avoiding training-set
    leakage), alongside training accuracy for overfitting inspection.
  - Unknown Load (OOD) Guard: Piecewise-linear trajectory & nearest-sample 2D
    distance in (Power, PF) space plus RF probability floor prevents
    overconfident misclassifications of uncalibrated appliances — while
    supporting multi-state variable loads calibrated across operating points.
"""

from __future__ import annotations

import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.neighbors import KNeighborsClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

FEATURE_NAMES = [
    "Power (W)",
    "Power Factor (PF)",
    "Apparent Power S (VA)",
    "Non-Active Power N (VAR)",
]


def compute_power_triangle_features(power_w: np.ndarray, pf: np.ndarray) -> np.ndarray:
    """Transform raw [Power (W), PF] arrays into 4D AC power-triangle feature matrix.

    Returns columns: [P (W), PF, S (VA), N (VAR)].
    """
    p = np.asarray(power_w, dtype=float)
    pf_clamped = np.clip(np.asarray(pf, dtype=float), 0.05, 1.0)
    apparent_s = p / pf_clamped
    non_active_n = np.sqrt(np.maximum(0.0, apparent_s**2 - p**2))
    return np.column_stack([p, np.clip(np.asarray(pf, dtype=float), 0.0, 1.0), apparent_s, non_active_n])


class NILMClassifier:
    """Thread-safe Random Forest + KNN NILM classifier with live recalibration."""

    def __init__(
        self,
        real_csv_path: Path,
        baseline_csv_path: Path,
        confidence_threshold: float = 0.50,
        ood_distance_threshold: float = 3.5,
    ) -> None:
        self.real_csv_path = real_csv_path
        self.baseline_csv_path = baseline_csv_path
        self.confidence_threshold = confidence_threshold
        self.ood_distance_threshold = ood_distance_threshold

        self._lock = threading.RLock()
        self.df: pd.DataFrame = pd.DataFrame()
        self.dataset_source: str = "calibration_baseline.csv"
        self.rf_model: RandomForestClassifier | None = None
        self.knn_model: Pipeline | None = None
        self.classes_: list[str] = []
        self.baselines: dict[str, dict[str, float]] = {}
        self.metrics: dict[str, Any] = {}

        self.load_and_train()

    def _active_path(self) -> tuple[Path, str]:
        if self.real_csv_path.exists():
            return self.real_csv_path, "calibration_real.csv"
        if self.baseline_csv_path.exists():
            return self.baseline_csv_path, "calibration_baseline.csv"
        raise FileNotFoundError(
            f"No calibration dataset found at {self.real_csv_path} or {self.baseline_csv_path}"
        )

    def load_and_train(self) -> dict[str, Any]:
        """Load active calibration CSV and fit RF + KNN classifiers."""
        with self._lock:
            path, source = self._active_path()
            self.dataset_source = source
            raw = pd.read_csv(path)
            self.df = self._clean_dataframe(raw)
            return self._fit_models()

    @staticmethod
    def _clean_dataframe(df: pd.DataFrame) -> pd.DataFrame:
        cleaned = df.copy()
        cleaned["Power"] = pd.to_numeric(cleaned["Power"], errors="coerce")
        cleaned["PF"] = pd.to_numeric(cleaned["PF"], errors="coerce")
        cleaned["Appliance"] = (
            cleaned["Appliance"].astype(str).str.strip().str.upper().str.slice(0, 15)
        )
        cleaned = cleaned.dropna(subset=["Power", "PF", "Appliance"])
        cleaned = cleaned[
            (cleaned["Power"] > 0.0)
            & (cleaned["PF"] >= 0.0)
            & (cleaned["PF"] <= 1.0)
            & (cleaned["Appliance"] != "")
        ]
        return cleaned.reset_index(drop=True)

    def _fit_models(self) -> dict[str, Any]:
        if self.df.empty:
            raise ValueError("Calibration dataset is empty after cleaning.")

        power_arr = self.df["Power"].to_numpy(dtype=float)
        pf_arr = self.df["PF"].to_numpy(dtype=float)
        X = compute_power_triangle_features(power_arr, pf_arr)
        y = self.df["Appliance"].to_numpy(dtype=str)
        classes = sorted(self.df["Appliance"].unique().tolist())

        # Primary model: Random Forest on 4D AC power-triangle features
        rf = RandomForestClassifier(
            n_estimators=100,
            max_depth=8,
            class_weight="balanced_subsample",
            random_state=42,
        )
        rf.fit(X, y)

        # Benchmark model: Standardized distance-weighted KNN
        n_neighbors = min(3, max(1, len(self.df) // max(1, len(classes))))
        knn = Pipeline(
            [
                ("scaler", StandardScaler()),
                ("knn", KNeighborsClassifier(n_neighbors=n_neighbors, weights="distance")),
            ]
        )
        knn.fit(X, y)

        # Per-appliance healthy baselines (used by OOD gate & Module 4 Health)
        baselines: dict[str, dict[str, float]] = {}
        for app_name, grp in self.df.groupby("Appliance"):
            grp_p = grp["Power"].to_numpy(dtype=float)
            grp_pf = grp["PF"].to_numpy(dtype=float)
            grp_feats = compute_power_triangle_features(grp_p, grp_pf)
            _, _, local_std_pf = self._extract_power_pf_curve(grp_p, grp_pf)
            baselines[str(app_name)] = {
                "samples": int(len(grp)),
                "mean_power_w": round(float(grp_p.mean()), 2),
                "std_power_w": round(float(grp_p.std(ddof=0)), 2),
                "min_power_w": round(float(grp_p.min()), 2),
                "max_power_w": round(float(grp_p.max()), 2),
                "mean_pf": round(float(grp_pf.mean()), 3),
                "std_pf": round(float(grp_pf.std(ddof=0)), 3),
                "local_std_pf": round(local_std_pf, 4),
                "min_pf": round(float(grp_pf.min()), 3),
                "max_pf": round(float(grp_pf.max()), 3),
                "mean_apparent_va": round(float(grp_feats[:, 2].mean()), 2),
                "mean_non_active_var": round(float(grp_feats[:, 3].mean()), 2),
            }

        # Reproducible evaluation: prefer Out-of-Fold Stratified CV over in-sample fit
        rf_train_pred = rf.predict(X)
        knn_train_pred = knn.predict(X)
        rf_train_acc = float(accuracy_score(y, rf_train_pred))
        knn_train_acc = float(accuracy_score(y, knn_train_pred))

        min_class_count = int(self.df["Appliance"].value_counts().min())
        cv_folds = min(5, min_class_count) if len(classes) >= 2 and min_class_count >= 2 else 0

        rf_cv_acc: float | None = None
        knn_cv_acc: float | None = None
        eval_mode = "training_only_insufficient_classes"
        eval_pred = rf_train_pred

        if cv_folds >= 2:
            skf = StratifiedKFold(n_splits=cv_folds, shuffle=True, random_state=42)
            rf_oof_pred = cross_val_predict(
                RandomForestClassifier(
                    n_estimators=100,
                    max_depth=8,
                    class_weight="balanced_subsample",
                    random_state=42,
                ),
                X,
                y,
                cv=skf,
            )
            knn_cv_k = min(3, max(1, min_class_count - 1))
            knn_oof_pred = cross_val_predict(
                Pipeline(
                    [
                        ("scaler", StandardScaler()),
                        ("knn", KNeighborsClassifier(n_neighbors=knn_cv_k, weights="distance")),
                    ]
                ),
                X,
                y,
                cv=skf,
            )
            rf_cv_acc = round(float(accuracy_score(y, rf_oof_pred)), 4)
            knn_cv_acc = round(float(accuracy_score(y, knn_oof_pred)), 4)
            eval_mode = f"stratified_{cv_folds}_fold_oof_cv"
            eval_pred = rf_oof_pred

        if len(classes) == 1:
            cm = [[int(len(y))]]
        else:
            cm = confusion_matrix(y, eval_pred, labels=classes).tolist()
        cls_report = classification_report(
            y, eval_pred, labels=classes, output_dict=True, zero_division=0
        )

        fi = rf.feature_importances_
        status_note = (
            "Single appliance class calibrated — record ≥2 classes to enable multi-class CV & feature splits."
            if len(classes) < 2
            else (
                "Record ≥2 samples per class to enable Stratified K-Fold cross-validation."
                if cv_folds < 2
                else f"Evaluated via {cv_folds}-fold Stratified out-of-fold cross-validation."
            )
        )

        # Atomic swap of fitted state under lock
        self.rf_model = rf
        self.knn_model = knn
        self.classes_ = classes
        self.baselines = baselines
        self.metrics = {
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "dataset_source": self.dataset_source,
            "is_real_calibrated": self.dataset_source == "calibration_real.csv",
            "total_samples": int(len(self.df)),
            "num_classes": len(classes),
            "classes": classes,
            "feature_names": FEATURE_NAMES,
            "evaluation_mode": eval_mode,
            "status_note": status_note,
            "random_forest": {
                "n_estimators": 100,
                "max_depth": 8,
                "train_accuracy": round(rf_train_acc, 4),
                "cv_folds": cv_folds,
                "cv_accuracy": rf_cv_acc,
                "feature_importance": {
                    "power": round(float(fi[0]), 4),
                    "pf": round(float(fi[1]), 4),
                    "apparent_va": round(float(fi[2]), 4),
                    "non_active_var": round(float(fi[3]), 4),
                },
            },
            "knn_benchmark": {
                "n_neighbors": n_neighbors,
                "train_accuracy": round(knn_train_acc, 4),
                "cv_folds": cv_folds,
                "cv_accuracy": knn_cv_acc,
            },
            "confusion_matrix": {
                "evaluation_mode": eval_mode,
                "labels": classes,
                "matrix": cm,
            },
            "classification_report": cls_report,
            "baselines": baselines,
        }
        return self.metrics

    @staticmethod
    def _extract_power_pf_curve(
        pts_p: np.ndarray, pts_pf: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, float]:
        """Collapse duplicate power levels into a sorted `(P -> PF)` curve and local PF residual SD."""
        rounded_p = np.round(pts_p, 1)
        unique_p = np.unique(rounded_p)
        curve_p = np.empty(len(unique_p), dtype=float)
        curve_pf = np.empty(len(unique_p), dtype=float)
        for idx, rp in enumerate(unique_p):
            mask = rounded_p == rp
            curve_p[idx] = float(pts_p[mask].mean())
            curve_pf[idx] = float(pts_pf[mask].mean())
        order = np.argsort(curve_p)
        curve_p = curve_p[order]
        curve_pf = curve_pf[order]

        if len(curve_p) >= 2:
            expected = np.interp(pts_p, curve_p, curve_pf)
        else:
            expected = np.full_like(pts_pf, curve_pf[0])
        local_std_pf = float(np.sqrt(np.mean((pts_pf - expected) ** 2)))
        return curve_p, curve_pf, local_std_pf

    def _compute_ood_distance(self, power_w: float, pf: float, appliance: str) -> float:
        """Compute normalized 2D (Power, PF) distance to a class's calibrated trajectory.

        Uses local PF residual dispersion around the `(P -> PF)` curve (floor `0.018` PF)
        and local power neighborhood scaling (`max(8% P, 1.5 W)`) so distinct SMPS loads
        sharing the same wattage band (e.g., 10–14 W monitor at PF 0.41 vs USB-PD charger
        taper at PF 0.49–0.52) do not bleed across curves.
        """
        baseline = self.baselines.get(appliance)
        if baseline is None:
            return float("inf")

        sub = self.df[self.df["Appliance"] == appliance]
        if sub.empty:
            return float("inf")

        pts_p = sub["Power"].to_numpy(dtype=float)
        pts_pf = sub["PF"].to_numpy(dtype=float)
        curve_p, curve_pf, local_std_pf = self._extract_power_pf_curve(pts_p, pts_pf)

        sigma_pf = max(float(baseline.get("local_std_pf", local_std_pf)), 0.018)

        # 1. Nearest calibrated operating point in tight local (P, PF) space
        sigma_p_pts = np.maximum(0.08 * np.maximum(pts_p, 1.0), 1.5)
        z_p = np.abs(power_w - pts_p) / sigma_p_pts
        z_pf = np.abs(pf - pts_pf) / sigma_pf
        best_dist = float(np.min(np.hypot(z_p, z_pf)))

        # 2. Piecewise-linear operating curve between calibrated states (for variable loads)
        if len(curve_p) >= 2 and curve_p[0] <= power_w <= curve_p[-1]:
            expected_pf = float(np.interp(power_w, curve_p, curve_pf))
            seg_dist = abs(pf - expected_pf) / sigma_pf
            if seg_dist < best_dist:
                best_dist = seg_dist

        return best_dist

    def ood_distance_for(self, power_w: float, pf: float, appliance: str) -> float:
        """Thread-safe public query for normalized `(P, PF)` distance to `appliance`."""
        with self._lock:
            return self._compute_ood_distance(float(power_w), float(pf), appliance.strip().upper())

    def predict(self, power_w: float, pf: float) -> dict[str, Any]:
        """Classify active load from [Power, PF] with power-triangle features & OOD guard."""
        with self._lock:
            rf = self.rf_model
            knn = self.knn_model
            classes = list(self.classes_)

            if rf is None or not classes:
                return {
                    "appliance": "ML: WAITING",
                    "raw_prediction": "ML: WAITING",
                    "confidence": 0.0,
                    "is_unknown": True,
                    "ood_distance": None,
                    "knn_prediction": None,
                    "models_agree": False,
                    "oled_label": "ML: WAITING",
                    "probabilities": {},
                    "derived_features": {
                        "apparent_va": 0.0,
                        "non_active_var": 0.0,
                    },
                }

            x = compute_power_triangle_features(
                np.array([float(power_w)]), np.array([float(pf)])
            )
            apparent_va = round(float(x[0, 2]), 2)
            non_active_var = round(float(x[0, 3]), 2)

            probs = rf.predict_proba(x)[0]
            model_classes = [str(c) for c in rf.classes_]
            ranked_indices = [int(i) for i in np.argsort(probs)[::-1]]
            best_idx = ranked_indices[0]
            raw_pred = model_classes[best_idx]
            rf_prob = float(probs[best_idx])

            knn_pred = str(knn.predict(x)[0]) if knn is not None else None
            ood_distance = self._compute_ood_distance(power_w, pf, raw_pred)
            distance_out_of_range = ood_distance > self.ood_distance_threshold

            # If top axis-aligned RF vote is outside its OOD curve, check if a strong
            # runner-up class (>= 0.35 tree vote) actually lies inside its calibrated curve.
            if distance_out_of_range and len(ranked_indices) > 1:
                for alt_idx in ranked_indices[1:]:
                    alt_prob = float(probs[alt_idx])
                    if alt_prob < 0.35:
                        break
                    alt_cls = model_classes[alt_idx]
                    alt_dist = self._compute_ood_distance(power_w, pf, alt_cls)
                    if alt_dist <= self.ood_distance_threshold:
                        raw_pred = alt_cls
                        rf_prob = max(alt_prob, self.confidence_threshold)
                        ood_distance = alt_dist
                        distance_out_of_range = False
                        break

            # Honest confidence when only 1 class is calibrated: decay smoothly with OOD distance
            if len(model_classes) == 1:
                effective_confidence = max(0.0, min(1.0, 1.0 - (ood_distance / (self.ood_distance_threshold * 1.35))))
            else:
                effective_confidence = rf_prob

            is_unknown = effective_confidence < self.confidence_threshold or distance_out_of_range
            final_label = "UNKNOWN LOAD" if is_unknown else raw_pred

            prob_map = {
                cls: round(float(p if len(model_classes) > 1 else effective_confidence), 3)
                for cls, p in sorted(zip(model_classes, probs), key=lambda kv: kv[1], reverse=True)
            }

            return {
                "appliance": final_label,
                "raw_prediction": raw_pred,
                "confidence": round(effective_confidence, 3),
                "is_unknown": is_unknown,
                "ood_distance": round(ood_distance, 2),
                "knn_prediction": knn_pred,
                "models_agree": (knn_pred == raw_pred) and not is_unknown,
                "oled_label": final_label[:15],
                "probabilities": prob_map,
                "derived_features": {
                    "apparent_va": apparent_va,
                    "non_active_var": non_active_var,
                },
            }

    def list_samples(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                {
                    "id": int(idx),
                    "power": round(float(row["Power"]), 2),
                    "pf": round(float(row["PF"]), 3),
                    "appliance": str(row["Appliance"]),
                }
                for idx, row in self.df.iterrows()
            ]

    def _save_real_csv(self) -> None:
        self.real_csv_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.real_csv_path.with_suffix(".csv.tmp")
        self.df[["Power", "PF", "Appliance"]].to_csv(tmp_path, index=False)
        os.replace(tmp_path, self.real_csv_path)
        self.dataset_source = "calibration_real.csv"

    def replace_samples(self, new_rows: list[dict[str, Any]]) -> dict[str, Any]:
        """Atomically replace calibration_real.csv with `new_rows` (used for cloud backup hydration)."""
        incoming = self._clean_dataframe(pd.DataFrame(new_rows))
        if incoming.empty:
            raise ValueError(
                "No valid calibration samples (Power > 0, 0 <= PF <= 1, non-empty Appliance required)."
            )

        with self._lock:
            self.df = incoming
            self._save_real_csv()
            return self._fit_models()

    def add_samples(
        self, new_rows: list[dict[str, Any]], replace_baseline: bool = False
    ) -> dict[str, Any]:
        """Append calibrated samples to calibration_real.csv and retrain immediately."""
        incoming = self._clean_dataframe(pd.DataFrame(new_rows))
        if incoming.empty:
            raise ValueError(
                "No valid calibration samples (Power > 0, 0 <= PF <= 1, non-empty Appliance required)."
            )

        with self._lock:
            if replace_baseline and self.dataset_source != "calibration_real.csv":
                self.df = incoming
            else:
                self.df = pd.concat([self.df, incoming], ignore_index=True)

            self._save_real_csv()
            return self._fit_models()

    def delete_sample(self, sample_id: int) -> dict[str, Any]:
        with self._lock:
            if sample_id < 0 or sample_id >= len(self.df):
                raise IndexError(f"Sample id {sample_id} out of range")
            if len(self.df) <= 1:
                raise ValueError("Cannot delete the last remaining calibration sample.")
            self.df = self.df.drop(index=sample_id).reset_index(drop=True)
            self._save_real_csv()
            return self._fit_models()

    def delete_appliance(self, appliance_name: str) -> dict[str, Any]:
        target = appliance_name.strip().upper()[:15]
        with self._lock:
            remaining = self.df[self.df["Appliance"] != target].reset_index(drop=True)
            if remaining.empty:
                raise ValueError("Cannot remove the last remaining appliance class.")
            self.df = remaining
            self._save_real_csv()
            return self._fit_models()

    def reset_to_baseline(self) -> dict[str, Any]:
        with self._lock:
            if self.real_csv_path.exists():
                self.real_csv_path.unlink()
            return self.load_and_train()
