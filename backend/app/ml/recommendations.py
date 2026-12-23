"""Module 7: Context-Aware Energy Optimization & Safety Recommendation Engine.

Synthesizes outputs from Modules 1-6 plus edge hardware protection state into
prioritized, actionable guidance for the homeowner (critical safety trips,
standby elimination, overload headroom, power-factor quality, appliance wear,
Bangladesh grid peak shifting, and BERC slab optimization).
"""

from __future__ import annotations

from typing import Any


def generate_recommendations(
    has_live: bool,
    live_power_w: float,
    live_pf: float,
    live_voltage_v: float,
    relay_status: int,
    fault: str,
    nilm_res: dict[str, Any],
    bill_res: dict[str, Any],
    anomaly_res: dict[str, Any],
    health_res: dict[str, Any],
    peak_res: dict[str, Any],
    standby_res: dict[str, Any],
    max_power_w: float = 250.0,
    max_voltage_v: float = 265.0,
) -> list[dict[str, Any]]:
    """Produce ordered, context-aware recommendations from all 6 upstream modules."""
    recs: list[dict[str, Any]] = []

    if not has_live:
        recs.append(
            {
                "severity": "info",
                "category": "Device Connection",
                "title": "Waiting for Smart Socket Telemetry",
                "detail": "Power on the ESP32 socket and confirm Wi-Fi connectivity to receive live recommendations.",
            }
        )
        return recs

    if fault != "NONE":
        detail = (
            f"Verify mains line voltage is safely below {max_voltage_v:.0f} V before restoring supply."
            if fault == "OVERVOLT"
            else "Unplug the heavy appliance from the smart socket, then click Restore power."
        )
        recs.append(
            {
                "severity": "critical",
                "category": "Safety Protection",
                "title": f"Resolve {fault} Fault Before Re-Energizing",
                "detail": detail,
            }
        )
        return recs

    if relay_status == 0:
        recs.append(
            {
                "severity": "info",
                "category": "Relay State",
                "title": "Output Socket Isolated (Zero Standby Draw)",
                "detail": "Relay is OFF, cutting AC mains completely and eliminating phantom standby losses.",
            }
        )
        return recs

    if live_voltage_v <= 0.0:
        recs.append(
            {
                "severity": "info",
                "category": "Mains Supply",
                "title": "No AC Mains Supply Detected",
                "detail": "The ESP32 controller is online (USB powered), but 220 V AC input is not connected to the socket.",
            }
        )
        return recs

    if standby_res.get("detected"):
        recs.append(
            {
                "severity": "warning",
                "category": "Standby Waste",
                "title": f"Cut {standby_res['power_w']:.1f} W Vampire Load",
                "detail": (
                    f"Unplug idle adapters or switch off the smart relay remotely to save "
                    f"~৳{standby_res['yearly_waste_bdt']:.0f}/year ({standby_res['yearly_kwh']:.1f} kWh)."
                ),
            }
        )

    if live_power_w >= max_power_w * 0.80:
        headroom = max(0.0, max_power_w - live_power_w)
        recs.append(
            {
                "severity": "warning",
                "category": "Overload Margin",
                "title": f"Approaching {max_power_w:.0f} W Protection Limit",
                "detail": (
                    f"Only {headroom:.1f} W headroom remaining. Avoid plugging in additional "
                    "appliances to prevent automatic relay cut-off."
                ),
            }
        )

    if live_power_w >= 15.0 and 0.0 < live_pf < 0.75:
        recs.append(
            {
                "severity": "warning",
                "category": "Power Quality",
                "title": f"Low Power Factor ({live_pf:.2f}) Detected",
                "detail": (
                    "Inductive or non-PFC SMPS load is drawing excess reactive/harmonic current. "
                    "Inspect motor capacitor or prefer high-PF appliances."
                ),
            }
        )

    if health_res.get("status") in {"WARNING", "DEGRADED"}:
        recs.append(
            {
                "severity": "warning",
                "category": "Appliance Health",
                "title": f"Inspect {nilm_res.get('appliance', 'Appliance')} for Wear",
                "detail": f"{health_res['label']}. Check bearings, cooling vents, or run capacitor health.",
            }
        )

    if anomaly_res.get("is_anomaly"):
        recs.append(
            {
                "severity": "warning",
                "category": "Anomaly Detection",
                "title": "Investigate Unusual Electrical Event",
                "detail": f"{anomaly_res['label']}. Verify grid voltage stability and connected load.",
            }
        )

    if live_power_w >= 120.0:
        grid_peak_window = peak_res.get("grid_peak_window", "5:00 PM – 11:00 PM")
        if peak_res.get("is_currently_grid_peak"):
            recs.append(
                {
                    "severity": "info",
                    "category": "Peak Shifting",
                    "title": "Heavy Load Running During Grid Peak Hours",
                    "detail": (
                        f"Drawing {live_power_w:.1f} W inside Bangladesh's evening peak window "
                        f"({grid_peak_window}). Deferring heavy tasks reduces grid stress."
                    ),
                }
            )
        else:
            recs.append(
                {
                    "severity": "info",
                    "category": "Load Scheduling",
                    "title": "Good Timing — Heavy Load Running Off-Peak",
                    "detail": (
                        f"Running {live_power_w:.1f} W outside grid peak hours ({grid_peak_window}) "
                        "keeps peak demand low."
                    ),
                }
            )

    if bill_res.get("estimated_monthly_kwh", 0.0) > 200.0:
        recs.append(
            {
                "severity": "info",
                "category": "BERC Tariff Optimization",
                "title": f"Projected in {bill_res['active_slab']}",
                "detail": (
                    f"Reducing average load by 15% helps stay in a lower BERC progressive slab "
                    f"(current marginal rate ৳{bill_res['marginal_rate_bdt']:.2f}/kWh)."
                ),
            }
        )

    if not recs:
        recs.append(
            {
                "severity": "success",
                "category": "Optimal Operation",
                "title": "System Operating Efficiently",
                "detail": (
                    f"Mains voltage ({live_voltage_v:.1f} V), power factor ({live_pf:.2f}), "
                    "and load profile are within healthy operating limits."
                ),
            }
        )

    return recs
