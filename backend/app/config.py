"""Application configuration via environment variables."""

from __future__ import annotations

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).resolve().parents[1] / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    firebase_url: str = (
        "https://smart-power-monitor-de0fc-default-rtdb.asia-southeast1.firebasedatabase.app"
    )
    firebase_base_prefix: str = ""

    live_poll_interval_sec: float = 0.8
    history_poll_interval_sec: float = 15.0
    history_window_limit: int = 2500
    analytics_heartbeat_sec: float = 10.0
    oled_heartbeat_sec: float = 30.0
    device_offline_timeout_sec: float = 6.0

    max_power_w: float = 250.0
    max_voltage_v: float = 265.0
    min_voltage_v: float = 185.0
    idle_power_threshold_w: float = 1.5
    neon_noise_power_max_w: float = 2.2
    neon_noise_pf_max: float = 0.25
    nilm_confidence_threshold: float = 0.50
    nilm_ood_distance_threshold: float = 3.5

    calibration_real_path: Path = REPO_ROOT / "data" / "calibration_real.csv"
    calibration_baseline_path: Path = REPO_ROOT / "data" / "calibration_baseline.csv"
    admin_state_path: Path = REPO_ROOT / "data" / ".admin_state.json"
    reports_dir: Path = REPO_ROOT / "reports"

    admin_username: str = "admin"
    admin_password: str = "voltsense2026"
    auth_secret_key: str = ""
    auth_token_ttl_hours: int = 168
    cors_origins: str = "*"

    host: str = "0.0.0.0"
    port: int = 8085
    enable_worker: bool = True

    @property
    def firebase_root(self) -> str:
        base = self.firebase_url.rstrip("/")
        prefix = self.firebase_base_prefix.strip("/")
        return f"{base}/{prefix}" if prefix else base


settings = Settings()
