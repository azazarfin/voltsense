# ML Evaluation & BERC Tariff Report Artifact

- **Generated:** 2026-12-25T18:17:46.256619+06:00
- **Calibration Dataset:** `calibration_real.csv` (63 samples across 3 class(es))
- **Evaluation Protocol:** `stratified_5_fold_oof_cv` — Evaluated via 5-fold Stratified out-of-fold cross-validation.
- **Engineered Features (4D Power Triangle):** Power (W), Power Factor (PF), Apparent Power S (VA), Non-Active Power N (VAR)

## 1. NILM Classifier Comparison (Module 1)

| Algorithm | Training Accuracy | Out-of-Fold CV Accuracy | Notes |
|---|---:|---:|---|
| **Random Forest** (Primary, `n=100, depth=8`) | 100.0% | 96.8% (5-fold OOF) | Importance: P=0.25, PF=0.38, S=0.17, N=0.19 |
| **KNN** (Benchmark, `k=3`) | 100.0% | 100.0% (5-fold OOF) | StandardScaler + distance weighting |

## 2. Calibrated Appliance Signatures (Modules 1 & 4)

| Appliance | Samples | Power Mean ± SD (W) | Power Range (W) | PF Mean ± SD | Apparent S (VA) | Non-Active N (VAR) |
|---|---:|---:|---:|---:|---:|---:|
| `MSI PRO MP225` | 29 | 11.5 ± 4.7 | 7.0 – 18.9 | 0.42 ± 0.06 | 26.5 | 23.8 |
| `PREDATORLAPTOP` | 8 | 67.1 ± 4.8 | 57.1 – 72.1 | 0.82 ± 0.01 | 82.2 | 47.4 |
| `XIAOMI 45W` | 26 | 23.1 ± 8.8 | 10.3 – 32.7 | 0.57 ± 0.05 | 39.5 | 31.9 |

## 3. Data Hygiene & Isolation Forest Summary (Module 3)

- **Total Firebase History Rows:** 2335
- **Filtered Post-Relay `0 V` Rows:** 562 (excluded cleanly)
- **Filtered Corrupt Glitch Rows:** 0
- **Valid Active Load Rows (`V > 0, P ≥ 1.5 W`):** 1577
- **Isolation Forest Results:** 1536 normal, 41 flagged anomalies

## 4. BERC Residential (LT-A) Tariff Worked Examples — Effective June 2026 (Module 2)

| Monthly Usage (kWh) | Active Slab | Total Bill (BDT) | Effective Rate (BDT/kWh) | Marginal Rate (BDT/kWh) |
|---:|---|---:|---:|---:|
| 50 | Lifeline (0–50 kWh) | ৳ 231.50 | ৳ 4.63 | ৳ 4.63 |
| 75 | Step 1 (0–75 kWh) | ৳ 394.50 | ৳ 5.26 | ৳ 5.26 |
| 120 | Step 2 (76–200 kWh) | ৳ 777.00 | ৳ 6.47 | ৳ 8.50 |
| 250 | Step 3 (201–300 kWh) | ৳ 1912.00 | ৳ 7.65 | ৳ 9.10 |
| 350 | Step 4 (301–400 kWh) | ৳ 2848.00 | ৳ 8.14 | ৳ 9.62 |
| 500 | Step 5 (401–600 kWh) | ৳ 4830.00 | ৳ 9.66 | ৳ 15.01 |
| 650 | Step 6 (600+ kWh) | ৳ 7198.50 | ৳ 11.07 | ৳ 17.35 |
