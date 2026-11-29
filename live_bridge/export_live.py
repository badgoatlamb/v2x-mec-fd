import json
import math
import os
import tempfile
from pathlib import Path


def sanitize_json_value(value):
    """Replace non-finite floats with JSON null."""

    if isinstance(value, float):
        return value if math.isfinite(value) else None

    if isinstance(value, dict):
        return {
            key: sanitize_json_value(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            sanitize_json_value(item)
            for item in value
        ]

    return value


def write_live_json(output_path, data):
    """Safely write a complete JSON file."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    temp_path = None

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=output_path.parent,
            prefix=".live_",
            suffix=".tmp",
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            json.dump(
                sanitize_json_value(data),
                temp_file,
                ensure_ascii=False,
                indent=2,
                allow_nan=False,
            )
            temp_file.write("\n")

        os.replace(temp_path, output_path)

    finally:
        if temp_path is not None and temp_path.exists():
            temp_path.unlink()


def build_live_data(latest_records):
    """Build a snapshot of the latest UE records."""
    from datetime import datetime, timezone

    return {
        "source": "local_simulation",
        "live": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "intersections": {
            "A": latest_records.get("A"),
            "B": latest_records.get("B"),
        },
    }


def normalize_latency(value):
    """Return a valid non-negative latency or None."""
    if isinstance(value, bool):
        return None

    if not isinstance(value, (int, float)):
        return None

    if not math.isfinite(value) or value < 0:
        return None

    return value


def build_mec_live_data(
    vehicle_state,
    latest_ue_records=None,
    *,
    live=False,
):
    """Build a multi-vehicle MEC dashboard snapshot."""
    from datetime import datetime, timezone

    if latest_ue_records is None:
        latest_ue_records = {}

    vehicles_by_intersection = {}
    vehicle_counts = {}
    risk_counts = {}
    intersections = {}

    for node in ("A", "B"):
        vehicles = [
            dict(record)
            for record in vehicle_state.get(node, {}).values()
        ]

        vehicles_by_intersection[node] = vehicles
        vehicle_counts[node] = len(vehicles)

        counts = {
            "unclassified": 0,
            "safe": 0,
            "caution": 0,
            "danger": 0,
            "unknown": 0,
        }

        risk_names = {
            -1: "unclassified",
            0: "safe",
            1: "caution",
            2: "danger",
        }

        for record in vehicles:
            risk = record.get("risk_pred")

            if type(risk) is int:
                name = risk_names.get(risk, "unknown")
            else:
                name = "unknown"

            counts[name] += 1

        risk_counts[node] = counts

        latest = max(
            vehicles,
            key=lambda record: record["ts_recv"],
            default=None,
        )

        if latest is None:
            intersections[node] = None
        else:
            summary = dict(latest)

            summary["ue_prev_rtt_ms"] = normalize_latency(
                latest.get("ue_prev_rtt_ms")
            )
            summary["t_mec_ms"] = normalize_latency(
                latest.get("t_mec_ms")
            )
            summary["t3_inference_ms"] = normalize_latency(
                latest.get("t3_inference_ms")
            )

            # Preserve the legacy dashboard RTT field.
            summary["t_total_ms"] = summary["ue_prev_rtt_ms"]

            ue_record = latest_ue_records.get(node)

            if (
                ue_record
                and latest.get("msg_id") is not None
                and ue_record.get("msg_id") == latest["msg_id"]
                and ue_record.get("vehicle_id")
                    == latest.get("vehicle_id")
            ):
                if "ue_prev_rtt_ms" not in latest:
                    summary["t_total_ms"] = normalize_latency(
                        ue_record.get("t_total_ms")
                    )
                    summary.pop("ue_prev_rtt_ms", None)

                if "t3_inference_ms" not in latest:
                    summary["t3_inference_ms"] = normalize_latency(
                        ue_record.get("t3_inference_ms")
                    )

            intersections[node] = summary

    return {
        "schema_version": 2,
        "source": (
            "mec_inference" if live else "local_simulation"
        ),
        "live": live,
        "updated_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "intersections": intersections,
        "vehicles_by_intersection": vehicles_by_intersection,
        "vehicle_counts": vehicle_counts,
        "risk_counts": risk_counts,
    }
