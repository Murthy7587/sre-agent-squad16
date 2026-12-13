"""Read-only ICM catalog for the replay browser."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "fixtures" / "sre-replay" / "icms.json"


def load_icms():
    incidents = json.loads(CATALOG.read_text(encoding="utf-8"))
    if not isinstance(incidents, list) or not incidents:
        raise ValueError("ICM catalog is empty")
    ids = [row.get("id") for row in incidents]
    if len(ids) != len(set(ids)) or any(not value for value in ids):
        raise ValueError("ICM catalog has duplicate or missing IDs")
    return incidents


def get_icm(incident_id):
    matches = [row for row in load_icms() if row["id"] == incident_id]
    if not matches:
        raise KeyError(incident_id)
    return matches[0]
