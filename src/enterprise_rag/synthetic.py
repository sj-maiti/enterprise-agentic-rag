"""Generate deterministic fictional runbooks, incident records and telemetry."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

SERVICES = ("atlas", "beacon", "cedar", "delta")

DOCUMENTS = {
    "atlas-replay.md": """# Atlas ingestion replay SOP

Atlas recovery from a stalled ingestion begins by inspecting the dead-letter queue.
Confirm the watermark in the ingestion checkpoint against the last committed batch.
Pause downstream publishing before replaying. Replay only the failed partition with
the original idempotency key. Reconcile the row counts, then resume publishing.

Runbook AT-17. Owner: Data Platform. Acknowledge the on-call alert within 15 minutes.
""",
    "beacon-cache.txt": """Beacon stale cache troubleshooting

When Beacon shows stale dashboard values, compare the cache generation with the primary datastore.
Invalidate the affected tenant key after confirming the primary record is current.
Avoid clearing the entire cache. Check the stale-read counter for five minutes after invalidation.
Runbook BC-22. Owner: Observability.
""",
    "cedar-certificate.md": """# Cedar certificate rotation

For Cedar certificate rotation, install the new certificate on the canary first.
Verify the certificate chain and expiration before shifting traffic.
Keep the previous certificate available for rollback for 24 hours.
Runbook CE-42. Owner: Runtime Platform.
""",
    "delta-capacity.md": """# Delta capacity runbook

If Delta queue depth remains above 500 jobs for ten minutes, scale workers one step.
Verify queue drain rate before increasing worker capacity again.
Stop scaling if downstream backpressure increases. Runbook DL-09. Owner: Batch Operations.
""",
    "atlas-restore.md": """# Atlas restore validation

For Atlas backup recovery, restore the latest verified snapshot into a staging database.
Verify the snapshot checksum before any production cutover.
Use the reconciliation report to compare critical table row counts. Runbook AT-41.
""",
    "beacon-alerts.md": """# Beacon alert escalation

Escalate a Beacon error budget alert to the observability on-call after ten minutes.
Verify the alert against the dashboard before paging a secondary responder. Runbook BC-16.
""",
    "cedar-deploy.md": """# Cedar deployment rollback

Roll back a Cedar deployment when canary error rate exceeds two percent for five minutes.
Pin the previous release and verify canary health before restoring traffic. Runbook CE-13.
""",
    "delta-ownership.md": """# Delta ownership and escalation

Batch Operations owns Delta. Route delayed worker schedules to the batch on-call.
Include the workflow owner and queue depth in the incident handover.
""",
}


def _write_csv(path: Path, header: tuple[str, ...], rows: list[tuple]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def generate(root: Path) -> Path:
    """Write a repeatable snapshot for the fictional Northstar operations group."""
    docs, tables = root / "docs", root / "tables"
    docs.mkdir(parents=True, exist_ok=True)
    tables.mkdir(parents=True, exist_ok=True)
    for name, text in DOCUMENTS.items():
        (docs / name).write_text(text, encoding="utf-8", newline="\n")
    (docs / "severity.json").write_text(
        json.dumps(
            {
                "title": "Severity policy",
                "policy": "For SEV1 incidents, open an incident "
                "bridge within 10 minutes and nominate an incident commander.",
            },
            indent=2,
        ),
        encoding="utf-8",
        newline="\n",
    )
    pdf = canvas.Canvas(str(docs / "network-triage.pdf"), pagesize=letter, invariant=1)
    pdf.setTitle("Northstar network triage")
    pdf.drawString(60, 730, "Northstar network triage")
    pdf.drawString(
        60, 708, "Check the regional packet-loss monitor before escalating connectivity."
    )
    pdf.drawString(60, 686, "Open a network ticket if packet loss exceeds five percent.")
    pdf.save()
    _write_csv(
        tables / "incidents.csv",
        ("incident_id", "service", "severity", "downtime_minutes", "day"),
        [
            ("INC-101", "atlas", "sev1", 35, "2026-01-03"),
            ("INC-102", "atlas", "sev2", 15, "2026-01-09"),
            ("INC-103", "atlas", "sev2", 5, "2026-01-16"),
            ("INC-104", "beacon", "sev2", 8, "2026-01-07"),
            ("INC-105", "beacon", "sev3", 2, "2026-01-19"),
            ("INC-106", "cedar", "sev1", 25, "2026-01-21"),
            ("INC-107", "delta", "sev2", 12, "2026-01-26"),
        ],
    )
    _write_csv(
        tables / "metrics.csv",
        ("metric_id", "service", "latency_ms", "requests", "day"),
        [
            (
                f"MET-{i}{j}",
                service,
                100 + i * 40 + j * 10,
                (i + 1) * (j + 1) * 1000,
                f"2026-01-{j + 1:02d}",
            )
            for i, service in enumerate(SERVICES)
            for j in range(3)
        ],
    )
    assets = [
        {
            "asset_id": f"ASSET-{i:02d}",
            "service": service,
            "owner": owner,
            "environment": "production" if i % 2 == 0 else "staging",
        }
        for i, (service, owner) in enumerate(
            zip(
                (*SERVICES, "atlas"),
                (
                    "Data Platform",
                    "Observability",
                    "Runtime Platform",
                    "Batch Operations",
                    "Data Platform",
                ),
                strict=True,
            )
        )
    ]
    (tables / "assets.json").write_text(
        json.dumps(assets, indent=2), encoding="utf-8", newline="\n"
    )
    return root
