"""Publish the state of the data refresh independently of the strategy review."""
import json
from datetime import datetime, timezone
from pathlib import Path


def main():
    directory = Path("docs/data")
    path = directory / "review-status.json"
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    catalogue = json.loads((directory / "indicators.json").read_text(encoding="utf-8"))
    valuation = json.loads(Path("data/benchmarks/bernard_valuation_status.json").read_text(encoding="utf-8"))
    delayed = [item["id"] for item in catalogue["external_observations"] if item["quality"] != "fresh"]
    state.update(
        data_update_status="partial" if delayed else "completed",
        data_update_completed_at=datetime.now(timezone.utc).isoformat(),
        data_update_as_of_date=catalogue["price_as_of_date"],
        data_update_consolidated_date=valuation.get("latest_consolidated_date"),
        data_update_delayed_context=delayed,
    )
    state.pop("data_update_failed_at", None)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
