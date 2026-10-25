"""
Automated RCA Incident Report Generator.

Generates structured JSON payloads and professional Markdown post-mortem reports
with executive summaries, dimensional concentration rankings, waterfall tables,
and operational action recommendations.
"""

import json
from pathlib import Path

from src.pipeline.config import PROJECT_ROOT
from src.rca.attribution import attribute_anomaly
from src.rca.ranker import RootCauseRanker

REPORTS_DIR = PROJECT_ROOT / "data" / "processed" / "rca_reports"
REPORTS_DIR.mkdir(parents=True, exist_ok=True)


class RCAReportGenerator:
    """Generates Markdown and JSON Root-Cause Analysis incident reports."""

    def __init__(self, ranker: RootCauseRanker | None = None):
        self.ranker = ranker or RootCauseRanker(top_k_per_dimension=3)

    def generate_report_data(
        self,
        engine_or_df,
        target_date: str,
        baseline_type: str = "rolling_4w",
        severity_score: float = 0.8,
    ) -> dict:
        """Construct full structured RCA incident payload."""
        attr_df = attribute_anomaly(
            engine_or_df, target_date=target_date, baseline_type=baseline_type
        )
        concentration_df = self.ranker.compute_dimension_concentration(attr_df)
        top_drivers_by_dim = self.ranker.rank_top_drivers(attr_df)
        exec_summary = self.ranker.generate_executive_summary(
            attr_df, concentration_df, target_date
        )

        # Net citywide change
        first_dim = attr_df["dimension_type"].iloc[0] if not attr_df.empty else ""
        dim_slice = attr_df[attr_df["dimension_type"] == first_dim]
        city_actual = float(dim_slice["segment_trips_actual"].sum())
        city_baseline = float(dim_slice["segment_trips_baseline"].sum())
        city_delta = float(dim_slice["trip_delta"].sum())
        city_pct_change = round((city_delta / city_baseline * 100.0), 2) if city_baseline else 0.0

        # Build clean JSON serializable dictionary
        drivers_serialized = {
            dim: df.to_dict(orient="records") for dim, df in top_drivers_by_dim.items()
        }

        return {
            "incident_date": target_date,
            "baseline_type": baseline_type,
            "severity_score": severity_score,
            "city_metrics": {
                "actual_trips": city_actual,
                "baseline_trips": city_baseline,
                "trip_delta": city_delta,
                "pct_change": city_pct_change,
            },
            "executive_summary": exec_summary,
            "dimension_concentration": concentration_df.to_dict(orient="records"),
            "top_drivers_by_dimension": drivers_serialized,
        }

    def render_markdown_report(self, report_data: dict) -> str:
        """Render beautiful Markdown incident report."""
        date = report_data["incident_date"]
        city = report_data["city_metrics"]
        direction = "DROP" if city["trip_delta"] < 0 else "SURGE"

        lines = [
            "# NYC Taxi Demand Anomaly - Root-Cause Incident Report",
            "",
            f"**Incident Date:** `{date}`  ",
            f"**Classification:** `{direction}`  ",
            f"**Anomaly Severity:** `{report_data['severity_score']:.2f} / 1.00`  ",
            f"**Baseline Comparison:** `{report_data['baseline_type']}`  ",
            "",
            "---",
            "",
            "## 1. Executive Summary",
            f"> {report_data['executive_summary']}",
            "",
            "| Metric | Actual | Expected Baseline | Net Delta | Change (%) |",
            "| :--- | :--- | :--- | :--- | :--- |",
            f"| **Citywide Daily Trips** | **{city['actual_trips']:,.0f}** | {city['baseline_trips']:,.0f} | **{city['trip_delta']:+,.0f}** | **{city['pct_change']:+.2f}%** |",
            "",
            "---",
            "",
            "## 2. Dimension Concentration Ranking",
            "Identifies which business hierarchy layer exhibits the highest divergence concentration.",
            "",
            "| Dimension | Total Delta | Top Driver | Driver Delta | Driver Share (%) | HHI Concentration | Anomaly Pattern |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]

        for row in report_data["dimension_concentration"]:
            lines.append(
                f"| **{row['dimension_type'].capitalize()}** | {row['total_dimension_delta']:+,.0f} | "
                f"`{row['top_1_driver']}` | {row['top_1_driver_delta']:+,.0f} | "
                f"**{row['top_1_share_pct']:.1f}%** | {row['concentration_hhi']:.3f} | {row['anomaly_pattern']} |"
            )

        lines.extend(
            [
                "",
                "---",
                "",
                "## 3. Segment-Level Waterfall Attribution",
            ]
        )

        for dim, drivers in report_data["top_drivers_by_dimension"].items():
            lines.extend(
                [
                    "",
                    f"### {dim.capitalize()} Breakdown (Top Drivers)",
                    "| Segment Name | Actual Trips | Baseline Trips | Trip Delta | Relative Change (%) | Contribution to Drop (%) |",
                    "| :--- | :--- | :--- | :--- | :--- | :--- |",
                ]
            )
            for d in drivers:
                lines.append(
                    f"| **{d['segment_name']}** | {d['segment_trips_actual']:,.0f} | "
                    f"{d['segment_trips_baseline']:,.0f} | {d['trip_delta']:+,.0f} | "
                    f"{d['relative_decline_pct']:+.1f}% | **{d['contribution_pct']:.1f}%** |"
                )

        # Operational Recommendations
        primary_dim = (
            report_data["dimension_concentration"][0]["dimension_type"]
            if report_data["dimension_concentration"]
            else "general"
        )
        recommendations = self._generate_recommendations(primary_dim, direction)

        lines.extend(
            [
                "",
                "---",
                "",
                "## 4. Operational Action Items",
            ]
        )
        for rec in recommendations:
            lines.append(f"- {rec}")

        return "\n".join(lines)

    def _generate_recommendations(self, primary_dimension: str, direction: str) -> list[str]:
        """Generate automated operations recommendations based on root-cause signature."""
        if primary_dimension == "borough":
            if direction == "DROP":
                return [
                    "**Dispatch Geo-Rebalancing:** Dispatch driver incentives and surge pricing to underperforming boroughs.",
                    "**Transit & Weather Verification:** Audit local MTA subway disruptions, street closures, or local road events in the affected borough.",
                    "**Airport Fleet Allocation:** Check flight cancellation logs if airport boroughs (Queens: JFK/LGA) account for disproportionate loss.",
                ]
            else:
                return [
                    "**Capacity Augmentation:** High demand surge in specific borough; alert fleet operations to position vehicles in high-traffic corridors.",
                ]
        elif primary_dimension == "payment_type":
            return [
                "**Payment Gateway Health Audit:** Credit card drop indicates potential in-vehicle VeriFone/Curb terminal offline connectivity glitches.",
                "**Tender Reconciliation:** Audit merchant processor gateway response codes during peak pickup hours.",
            ]
        elif primary_dimension == "vendor":
            return [
                "**Vendor API & Meter Integration Check:** Investigate specific vendor telemetry feed outages or data transmission lag.",
                "**Fleet Partner Outreach:** Contact affected vendor engineering lead for root-cause outage confirmation.",
            ]
        else:
            return [
                "**System-wide Review:** Macroeconomic or severe weather event; monitor next-day recovery pattern.",
            ]

    def save_report(
        self,
        report_data: dict,
        output_prefix: str | None = None,
    ) -> tuple[Path, Path]:
        """Save report to JSON and Markdown on disk."""
        date = report_data["incident_date"]
        prefix = output_prefix or f"rca_incident_{date}"

        json_path = REPORTS_DIR / f"{prefix}.json"
        md_path = REPORTS_DIR / f"{prefix}.md"

        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(report_data, f, indent=2)

        md_content = self.render_markdown_report(report_data)
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(md_content)

        return json_path, md_path
