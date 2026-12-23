"""7-Module AI/ML Smart Energy Analytics Package.

Modules:
  - preprocessing     : Frozen-hardware post-relay 0V & glitch filtering
  - nilm_classifier   : Module 1 — Random Forest + KNN NILM (4D Power Triangle + OOD gate)
  - tariff_forecaster : Module 2 — BERC LT-A (June 2026) monthly bill projection
  - anomaly_detector  : Module 3 — Cached Isolation Forest [Power, Voltage, PF]
  - appliance_health  : Module 4 — Calibrated baseline drift & PF degradation
  - peak_analyzer     : Module 5 — UTC+6 hourly demand & grid peak window analysis
  - standby_detector  : Module 6 — Vampire/standby waste detection
  - recommendations   : Module 7 — Context-aware energy-saving rule engine
  - pipeline          : Unified orchestrator (`EnergyAnalyticsPipeline`)
  - reporting         : Reproducible JSON/Markdown & 300-DPI report figure generator
"""

from app.ml.anomaly_detector import AnomalyDetector
from app.ml.nilm_classifier import NILMClassifier
from app.ml.pipeline import EnergyAnalyticsPipeline
from app.ml.tariff_forecaster import calculate_berc_bill, project_monthly_bill

__all__ = [
    "AnomalyDetector",
    "EnergyAnalyticsPipeline",
    "NILMClassifier",
    "calculate_berc_bill",
    "project_monthly_bill",
]
