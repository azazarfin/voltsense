"""Reproducible NILM Evaluation Benchmarks & 300-DPI Diagnostic Figure Generator.

Exports:
  - `reports/ml_evaluation_report.json`   (machine-readable metrics + BERC LT-A examples)
  - `reports/ml_evaluation_summary.md`    (Markdown benchmark summary tables)
  - `reports/figures/*.png`               (optional 300-DPI matplotlib figures):
      1. `nilm_decision_boundary.png`     — (Power, PF) scatter + RF decision regions
      2. `nilm_model_evaluation.png`      — Out-of-fold Confusion Matrix + RF vs KNN
      3. `berc_tariff_curve.png`          — June 2026 BERC LT-A progressive slab curve
      4. `isolation_forest_scores.png`    — Anomaly score distribution (if history given)

Run standalone from `backend/`:
    uv run python -m app.ml.reporting
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import numpy as np

from app.ml.anomaly_detector import AnomalyDetector
from app.ml.nilm_classifier import NILMClassifier, compute_power_triangle_features
from app.ml.preprocessing import current_bdt_datetime, prepare_history_frames
from app.ml.tariff_forecaster import calculate_berc_bill

logger = logging.getLogger("smart_energy.reporting")


def _generate_figures(
    nilm: NILMClassifier,
    anomaly: AnomalyDetector,
    figures_dir: Path,
    history_records: list[dict[str, Any]] | None = None,
    idle_power_threshold_w: float = 1.5,
) -> list[str]:
    """Generate clean 300-DPI matplotlib diagnostic plots for NILM, Isolation Forest & BERC tariffs."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        logger.info("matplotlib not installed; skipping PNG figure generation.")
        return []

    figures_dir.mkdir(parents=True, exist_ok=True)
    generated: list[str] = []

    plt.rcParams.update(
        {
            "font.size": 10,
            "axes.titlesize": 11,
            "axes.titleweight": "bold",
            "axes.edgecolor": "#CBD5E1",
            "axes.grid": True,
            "grid.alpha": 0.3,
            "figure.facecolor": "white",
        }
    )

    df = nilm.df.copy()
    classes = list(nilm.classes_)
    palette = ["#0D9488", "#2563EB", "#D97706", "#DC2626", "#7C3AED", "#059669", "#DB2777"]

    # Figure 1: NILM (Power, PF) Feature Space & Random Forest Decision Regions
    if not df.empty and nilm.rf_model is not None:
        fig, ax = plt.subplots(figsize=(7.5, 4.8), dpi=300)
        p_max = max(float(df["Power"].max()) * 1.25, 60.0)
        p_grid = np.linspace(1.0, p_max, 220)
        pf_grid = np.linspace(0.30, 1.0, 180)
        pp, ff = np.meshgrid(p_grid, pf_grid)

        if len(classes) >= 2:
            grid_feats = compute_power_triangle_features(pp.ravel(), ff.ravel())
            preds = nilm.rf_model.predict(grid_feats)
            cls_to_idx = {c: idx for idx, c in enumerate(classes)}
            zz = np.array([cls_to_idx[str(p)] for p in preds]).reshape(pp.shape)
            from matplotlib.colors import ListedColormap

            cmap_bg = ListedColormap(palette[: len(classes)])
            ax.contourf(pp, ff, zz, alpha=0.14, cmap=cmap_bg, levels=np.arange(len(classes) + 1) - 0.5)

        for idx, cls in enumerate(classes):
            sub = df[df["Appliance"] == cls]
            color = palette[idx % len(palette)]
            ax.scatter(
                sub["Power"],
                sub["PF"],
                label=f"{cls} (n={len(sub)})",
                color=color,
                edgecolors="white",
                linewidths=0.9,
                s=72,
                zorder=4,
            )

        ax.set_title(f"NILM Feature Space & Random Forest Regions ({nilm.dataset_source})")
        ax.set_xlabel("Active Power, P (W)")
        ax.set_ylabel("Power Factor (PF)")
        ax.set_ylim(0.30, 1.03)
        ax.set_xlim(0.0, p_max)
        ax.legend(frameon=True, facecolor="white", edgecolor="#E2E8F0", fontsize=8.5)
        fig.tight_layout()
        out_path = figures_dir / "nilm_decision_boundary.png"
        fig.savefig(out_path, dpi=300)
        plt.close(fig)
        generated.append(str(out_path))

    # Figure 2: Out-of-Fold Confusion Matrix & RF vs KNN Model Comparison
    metrics = nilm.metrics
    cm_data = metrics.get("confusion_matrix", {})
    cm_labels = cm_data.get("labels", [])
    cm_matrix = np.array(cm_data.get("matrix", []), dtype=int)
    if cm_matrix.size > 0:
        fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.0, 4.3), dpi=300, gridspec_kw={"width_ratios": [1.3, 1.0]})

        im = ax1.imshow(cm_matrix, cmap="Blues", aspect="auto")
        ax1.set_xticks(range(len(cm_labels)))
        ax1.set_yticks(range(len(cm_labels)))
        ax1.set_xticklabels(cm_labels, rotation=28, ha="right", fontsize=8.5)
        ax1.set_yticklabels(cm_labels, fontsize=8.5)
        ax1.set_xlabel("Predicted Appliance")
        ax1.set_ylabel("Actual Appliance")
        eval_tag = "OOF CV" if "oof" in str(cm_data.get("evaluation_mode", "")) else "Train"
        ax1.set_title(f"Confusion Matrix ({eval_tag})")
        ax1.grid(False)
        thresh = cm_matrix.max() / 2.0 if cm_matrix.max() > 0 else 0.5
        for r in range(cm_matrix.shape[0]):
            for c in range(cm_matrix.shape[1]):
                val = cm_matrix[r, c]
                ax1.text(
                    c,
                    r,
                    str(val),
                    ha="center",
                    va="center",
                    color="white" if val > thresh else "#0F172A",
                    fontweight="bold",
                )
        fig.colorbar(im, ax=ax1, fraction=0.046, pad=0.04)

        rf = metrics["random_forest"]
        knn = metrics["knn_benchmark"]
        labels_bar = ["RF Train", "RF CV", "KNN Train", "KNN CV"]
        values_bar = [
            rf["train_accuracy"] * 100.0,
            (rf["cv_accuracy"] or 0.0) * 100.0,
            knn["train_accuracy"] * 100.0,
            (knn["cv_accuracy"] or 0.0) * 100.0,
        ]
        colors_bar = ["#0D9488", "#14B8A6", "#2563EB", "#60A5FA"]
        bars = ax2.bar(labels_bar, values_bar, color=colors_bar, width=0.55)
        ax2.set_ylim(0, 112)
        ax2.set_ylabel("Accuracy (%)")
        ax2.set_title("Random Forest vs. KNN Benchmark")
        for bar, val, raw in zip(bars, values_bar, [rf["train_accuracy"], rf["cv_accuracy"], knn["train_accuracy"], knn["cv_accuracy"]]):
            txt = "N/A" if raw is None else f"{val:.1f}%"
            ax2.text(bar.get_x() + bar.get_width() / 2, val + 2.5, txt, ha="center", va="bottom", fontsize=8.5, fontweight="bold")

        fig.tight_layout()
        out_path = figures_dir / "nilm_model_evaluation.png"
        fig.savefig(out_path, dpi=300)
        plt.close(fig)
        generated.append(str(out_path))

    # Figure 3: BERC June 2026 Progressive Residential Tariff Curve
    units_x = np.linspace(0, 700, 141)
    bills_y = [calculate_berc_bill(u)["total_bdt"] for u in units_x]
    eff_y = [calculate_berc_bill(u)["effective_rate_bdt"] for u in units_x]

    fig, ax1 = plt.subplots(figsize=(7.5, 4.4), dpi=300)
    ax1.plot(units_x, bills_y, color="#0D9488", linewidth=2.2, label="Total Monthly Bill (BDT)")
    ax1.set_xlabel("Monthly Consumption (kWh)")
    ax1.set_ylabel("Total Monthly Bill (BDT)", color="#0D9488")
    ax1.tick_params(axis="y", labelcolor="#0D9488")
    for boundary in (50, 75, 200, 300, 400, 600):
        ax1.axvline(boundary, color="#94A3B8", linestyle="--", linewidth=0.8, alpha=0.6)

    ax2 = ax1.twinx()
    ax2.plot(units_x, eff_y, color="#D97706", linewidth=1.8, linestyle="-.", label="Effective Rate (BDT/kWh)")
    ax2.set_ylabel("Effective Unit Rate (BDT/kWh)", color="#D97706")
    ax2.tick_params(axis="y", labelcolor="#D97706")
    ax2.grid(False)

    ax1.set_title("BERC Residential (LT-A) Progressive Tariff — Effective June 2026")
    lines1, lbls1 = ax1.get_legend_handles_labels()
    lines2, lbls2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, lbls1 + lbls2, loc="upper left", frameon=True, facecolor="white", fontsize=8.5)
    fig.tight_layout()
    out_path = figures_dir / "berc_tariff_curve.png"
    fig.savefig(out_path, dpi=300)
    plt.close(fig)
    generated.append(str(out_path))

    # Figure 4: Isolation Forest Anomaly Scores (when active history is available)
    if history_records:
        prepared = prepare_history_frames(history_records, idle_power_threshold_w=idle_power_threshold_w)
        scored = anomaly.score_history(
            prepared.active_df,
            calibration_df=nilm.df,
            calibration_sig=str(nilm.metrics.get("trained_at", "")),
        )
        if scored.get("ready") and scored["scores"]:
            fig, ax = plt.subplots(figsize=(7.5, 4.2), dpi=300)
            powers = np.array(scored["powers"])
            scores = np.array(scored["scores"])
            flags = np.array(scored["flags"])
            normal_mask = flags == 1
            anom_mask = flags == -1

            ax.scatter(powers[normal_mask], scores[normal_mask], color="#0D9488", alpha=0.75, s=36, label=f"Normal (n={int(normal_mask.sum())})")
            if anom_mask.any():
                ax.scatter(powers[anom_mask], scores[anom_mask], color="#DC2626", marker="x", s=55, linewidths=1.8, label=f"Flagged Anomaly (n={int(anom_mask.sum())})")
            ax.axhline(0.0, color="#DC2626", linestyle="--", linewidth=1.0, label="Decision Boundary (score = 0)")
            ax.set_title(f"Isolation Forest Decision Scores (n={scored['trained_samples']} Active Logs)")
            ax.set_xlabel("Active Power (W)")
            ax.set_ylabel("Anomaly Decision Score (higher = more normal)")
            ax.legend(frameon=True, facecolor="white", fontsize=8.5)
            fig.tight_layout()
            out_path = figures_dir / "isolation_forest_scores.png"
            fig.savefig(out_path, dpi=300)
            plt.close(fig)
            generated.append(str(out_path))

    return generated


def export_report_artifacts(
    nilm: NILMClassifier,
    anomaly: AnomalyDetector,
    reports_dir: Path,
    history_records: list[dict[str, Any]] | None = None,
    idle_power_threshold_w: float = 1.5,
    generate_figures: bool = False,
) -> dict[str, Any]:
    """Persist reproducible ML metrics, BERC worked tables, and optional PNG figures."""
    reports_dir.mkdir(parents=True, exist_ok=True)
    berc_examples = {
        f"{units}_kwh": calculate_berc_bill(units)
        for units in (50, 75, 120, 250, 350, 500, 650)
    }

    anomaly_summary: dict[str, Any] | None = None
    if history_records:
        prepared = prepare_history_frames(history_records, idle_power_threshold_w=idle_power_threshold_w)
        scored = anomaly.score_history(
            prepared.active_df,
            calibration_df=nilm.df,
            calibration_sig=str(nilm.metrics.get("trained_at", "")),
        )
        anomaly_summary = {
            "total_history_rows": prepared.total_rows,
            "valid_voltage_rows": prepared.valid_voltage_rows,
            "active_load_rows": prepared.active_load_rows,
            "filtered_zero_v_rows": prepared.filtered_zero_v_rows,
            "filtered_corrupt_rows": prepared.filtered_corrupt_rows,
            "isolation_forest_ready": scored["ready"],
            "anomaly_count": scored.get("anomaly_count", 0),
            "normal_count": scored.get("normal_count", 0),
        }

    figure_paths: list[str] = []
    if generate_figures:
        figure_paths = _generate_figures(
            nilm=nilm,
            anomaly=anomaly,
            figures_dir=reports_dir / "figures",
            history_records=history_records,
            idle_power_threshold_w=idle_power_threshold_w,
        )

    generated_at = current_bdt_datetime().isoformat()
    payload = {
        "generated_at": generated_at,
        "nilm_evaluation": nilm.metrics,
        "anomaly_summary": anomaly_summary,
        "berc_worked_examples": berc_examples,
        "figures": figure_paths,
    }
    json_path = reports_dir / "ml_evaluation_report.json"
    json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    m = nilm.metrics
    rf = m["random_forest"]
    knn = m["knn_benchmark"]
    fi = rf["feature_importance"]
    rf_cv_text = (
        f"{rf['cv_accuracy'] * 100:.1f}% ({rf['cv_folds']}-fold OOF)"
        if rf["cv_accuracy"] is not None
        else "Need ≥2 classes & ≥2 samples/class"
    )
    knn_cv_text = (
        f"{knn['cv_accuracy'] * 100:.1f}% ({knn['cv_folds']}-fold OOF)"
        if knn["cv_accuracy"] is not None
        else "Need ≥2 classes & ≥2 samples/class"
    )

    md_lines = [
        "# ML Evaluation & BERC Tariff Report Artifact",
        "",
        f"- **Generated:** {generated_at}",
        f"- **Calibration Dataset:** `{m['dataset_source']}` ({m['total_samples']} samples across {m['num_classes']} class(es))",
        f"- **Evaluation Protocol:** `{m.get('evaluation_mode', 'unknown')}` — {m.get('status_note', '')}",
        f"- **Engineered Features (4D Power Triangle):** {', '.join(m['feature_names'])}",
        "",
        "## 1. NILM Classifier Comparison (Module 1)",
        "",
        "| Algorithm | Training Accuracy | Out-of-Fold CV Accuracy | Notes |",
        "|---|---:|---:|---|",
        (
            f"| **Random Forest** (Primary, `n=100, depth=8`) | {rf['train_accuracy'] * 100:.1f}% | {rf_cv_text} | "
            f"Importance: P={fi['power']:.2f}, PF={fi['pf']:.2f}, S={fi['apparent_va']:.2f}, N={fi['non_active_var']:.2f} |"
        ),
        (
            f"| **KNN** (Benchmark, `k={knn['n_neighbors']}`) | {knn['train_accuracy'] * 100:.1f}% | {knn_cv_text} | "
            "StandardScaler + distance weighting |"
        ),
        "",
        "## 2. Calibrated Appliance Signatures (Modules 1 & 4)",
        "",
        "| Appliance | Samples | Power Mean ± SD (W) | Power Range (W) | PF Mean ± SD | Apparent S (VA) | Non-Active N (VAR) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for app_name, stats in m["baselines"].items():
        md_lines.append(
            f"| `{app_name}` | {stats['samples']} | {stats['mean_power_w']:.1f} ± {stats['std_power_w']:.1f} | "
            f"{stats['min_power_w']:.1f} – {stats['max_power_w']:.1f} | "
            f"{stats['mean_pf']:.2f} ± {stats['std_pf']:.2f} | "
            f"{stats.get('mean_apparent_va', 0.0):.1f} | {stats.get('mean_non_active_var', 0.0):.1f} |"
        )

    if anomaly_summary:
        md_lines.extend(
            [
                "",
                "## 3. Data Hygiene & Isolation Forest Summary (Module 3)",
                "",
                f"- **Total Firebase History Rows:** {anomaly_summary['total_history_rows']}",
                f"- **Filtered Post-Relay `0 V` Rows:** {anomaly_summary['filtered_zero_v_rows']} (excluded cleanly)",
                f"- **Filtered Corrupt Glitch Rows:** {anomaly_summary['filtered_corrupt_rows']}",
                f"- **Valid Active Load Rows (`V > 0, P ≥ 1.5 W`):** {anomaly_summary['active_load_rows']}",
                f"- **Isolation Forest Results:** {anomaly_summary['normal_count']} normal, {anomaly_summary['anomaly_count']} flagged anomalies",
            ]
        )

    md_lines.extend(
        [
            "",
            "## 4. BERC Residential (LT-A) Tariff Worked Examples — Effective June 2026 (Module 2)",
            "",
            "| Monthly Usage (kWh) | Active Slab | Total Bill (BDT) | Effective Rate (BDT/kWh) | Marginal Rate (BDT/kWh) |",
            "|---:|---|---:|---:|---:|",
        ]
    )
    for units in (50, 75, 120, 250, 350, 500, 650):
        ex = berc_examples[f"{units}_kwh"]
        md_lines.append(
            f"| {units} | {ex['active_slab']} | ৳ {ex['total_bdt']:.2f} | "
            f"৳ {ex['effective_rate_bdt']:.2f} | ৳ {ex['marginal_rate_bdt']:.2f} |"
        )

    if figure_paths:
        md_lines.extend(["", "## 5. Generated Report Figures", ""])
        for fp in figure_paths:
            md_lines.append(f"- `{Path(fp).name}`")

    md_path = reports_dir / "ml_evaluation_summary.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    return {
        "json_path": str(json_path),
        "markdown_path": str(md_path),
        "figures": figure_paths,
    }


async def _cli_main() -> None:
    """Standalone CLI entrypoint: fetches live Firebase history and generates full reports + figures."""
    from app.config import settings
    from app.firebase_client import FirebaseRTDBClient

    nilm = NILMClassifier(
        real_csv_path=settings.calibration_real_path,
        baseline_csv_path=settings.calibration_baseline_path,
        confidence_threshold=settings.nilm_confidence_threshold,
    )
    anomaly = AnomalyDetector(
        idle_power_threshold_w=settings.idle_power_threshold_w,
        max_power_w=settings.max_power_w,
        max_voltage_v=settings.max_voltage_v,
    )

    history_records: list[dict[str, Any]] = []
    client = FirebaseRTDBClient(settings.firebase_root)
    try:
        history_records = await client.get_history_logs(limit_last=500)
    except Exception as exc:
        print(f"[warn] Could not fetch Firebase history (generating static ML/BERC figures only): {exc}")
    finally:
        await client.close()

    artifacts = export_report_artifacts(
        nilm=nilm,
        anomaly=anomaly,
        reports_dir=settings.reports_dir,
        history_records=history_records,
        idle_power_threshold_w=settings.idle_power_threshold_w,
        generate_figures=True,
    )
    print("Exported VoltSense ML evaluation artifacts:")
    print(f"  JSON     : {artifacts['json_path']}")
    print(f"  Markdown : {artifacts['markdown_path']}")
    for fig in artifacts["figures"]:
        print(f"  Figure   : {fig}")


if __name__ == "__main__":
    import asyncio

    asyncio.run(_cli_main())
