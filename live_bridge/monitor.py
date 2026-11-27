import argparse
import time
from pathlib import Path

from bridge import read_new_records
from export_live import (
    build_live_data,
    build_mec_live_data,
    write_live_json,
)

BASE_DIR = Path(__file__).resolve().parents[1]
POLL_INTERVAL = 1.0



VEHICLE_TIMEOUT = 1.0


def create_vehicle_state():
    """Create independent vehicle dictionaries for A and B."""
    return {
        "A": {},
        "B": {},
    }


def update_vehicle_state(state, node, record):
    """Keep the newest MEC record for each vehicle."""
    if node not in state:
        return False

    if not isinstance(record, dict):
        return False

    vehicle_id = record.get("vehicle_id")
    ts_recv = record.get("ts_recv")

    if not isinstance(vehicle_id, str) or not vehicle_id:
        return False

    if not isinstance(ts_recv, (int, float)):
        return False

    if isinstance(ts_recv, bool):
        return False

    import math

    if not math.isfinite(ts_recv):
        return False

    previous = state[node].get(vehicle_id)

    if previous is not None:
        if ts_recv < previous["ts_recv"]:
            return False

    state[node][vehicle_id] = dict(record)
    return True


def remove_stale_vehicles(state, now=None):
    """Remove vehicles not updated for over one second."""
    if now is None:
        now = time.time()

    removed = 0

    for vehicles in state.values():
        stale_ids = [
            vehicle_id
            for vehicle_id, record in vehicles.items()
            if now - record["ts_recv"] > VEHICLE_TIMEOUT
        ]

        for vehicle_id in stale_ids:
            del vehicles[vehicle_id]
            removed += 1

    return removed


def legacy_main():
    parser = argparse.ArgumentParser(
        description="V2X UE JSONL Monitor"
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=BASE_DIR / "logs",
        help="Directory containing UE JSONL logs"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=BASE_DIR / "dashboard" / "live.json",
        help="Output path for the latest UE JSON snapshot（預設即面板讀取的 dashboard/live.json）"
    )
    args = parser.parse_args()

    log_dir = args.log_dir.resolve()

    log_files = {
        "A": log_dir / "ue_a.jsonl",
        "B": log_dir / "ue_b.jsonl",
    }

    # Skip existing records when monitoring starts.
    offsets = {
        node: path.stat().st_size if path.exists() else 0
        for node, path in log_files.items()
    }

    latest_records = {
        "A": None,
        "B": None,
    }

    print("===== V2X Live Bridge Monitor =====")
    print(f"Log directory: {log_dir}")
    print("Monitoring new UE records...")
    print("Press Ctrl+C to stop.")

    try:
        while True:
            has_new_records = False

            for node, path in log_files.items():
                records, offsets[node] = read_new_records(
                    path, offsets[node]
                )

                for record in records:
                    has_new_records = True
                    latest_records[node] = record
                    print(
                        f"[{node}] "
                        f"Vehicle={record.get('vehicle_id')} "
                        f"Risk={record.get('risk_pred')} "
                        f"Latency={record.get('t_total_ms')} ms",
                        flush=True
                    )

            if has_new_records:
                snapshot = build_live_data(latest_records)
                write_live_json(args.output, snapshot)

            time.sleep(POLL_INTERVAL)

    except KeyboardInterrupt:
        print("\nMonitor stopped.")



MEC_POLL_INTERVAL = 0.5


def run_mec_monitor(log_dir, output, *, mock=False):
    """Monitor MEC inference logs and publish vehicle snapshots."""
    log_dir = Path(log_dir).resolve()
    output = Path(output).resolve()

    log_files = {
        "A": log_dir / "inference_a.jsonl",
        "B": log_dir / "inference_b.jsonl",
    }

    offsets = {
        node: path.stat().st_size if path.exists() else 0
        for node, path in log_files.items()
    }

    vehicle_state = create_vehicle_state()

    print("===== V2X MEC Live Monitor =====", flush=True)
    print(f"Log directory: {log_dir}", flush=True)
    print(f"Output: {output}", flush=True)
    print(f"Mock mode: {mock}", flush=True)
    print("Poll interval: 0.5 seconds", flush=True)
    print("Vehicle timeout: 1.0 second", flush=True)
    print("Press Ctrl+C to stop.", flush=True)

    try:
        while True:
            started = time.monotonic()

            accepted = 0

            for node, path in log_files.items():
                records, offsets[node] = read_new_records(
                    path, offsets[node]
                )

                for record in records:
                    if update_vehicle_state(
                        vehicle_state, node, record
                    ):
                        accepted += 1

            removed = remove_stale_vehicles(vehicle_state)

            snapshot = build_mec_live_data(
                vehicle_state,
                live=not mock,
            )

            write_live_json(output, snapshot)

            counts = snapshot["vehicle_counts"]

            if accepted or removed:
                print(
                    f"A={counts['A']} "
                    f"B={counts['B']} "
                    f"Updated={accepted} "
                    f"Expired={removed}",
                    flush=True,
                )

            elapsed = time.monotonic() - started

            time.sleep(
                max(0.0, MEC_POLL_INTERVAL - elapsed)
            )

    except KeyboardInterrupt:
        print("\nMEC monitor stopped.", flush=True)


def main():
    parser = argparse.ArgumentParser(
        description="V2X MEC Live Dashboard Monitor"
    )

    parser.add_argument(
        "--log-dir",
        type=Path,
        default=BASE_DIR / "logs",
        help="Directory containing inference JSONL logs",
    )

    parser.add_argument(
        "--output",
        type=Path,
        default=BASE_DIR / "dashboard" / "live.json",
        help="Dashboard JSON output path",
    )

    mode = parser.add_mutually_exclusive_group()

    mode.add_argument(
        "--mock",
        action="store_true",
        help="Mark snapshots as local simulation",
    )

    mode.add_argument(
        "--legacy-ue",
        action="store_true",
        help="Run the original UE log monitor",
    )

    args = parser.parse_args()

    if args.legacy_ue:
        import sys

        sys.argv = [
            sys.argv[0],
            "--log-dir",
            str(args.log_dir),
            "--output",
            str(args.output),
        ]

        legacy_main()
        return

    run_mec_monitor(
        args.log_dir,
        args.output,
        mock=args.mock,
    )


if __name__ == "__main__":
    main()






