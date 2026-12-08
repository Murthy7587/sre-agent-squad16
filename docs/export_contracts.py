"""Run from the repository root with python -m docs.export_contracts."""
import json
from pathlib import Path
from sre_agent.contracts import AppProfile, Evidence, IncidentBrief

if __name__ == "__main__":
    target = Path("contracts/v1")
    target.mkdir(parents=True, exist_ok=True)
    for model in (AppProfile, Evidence, IncidentBrief):
        (target / f"{model.__name__}.schema.json").write_text(
            json.dumps(model.model_json_schema(), indent=2) + "\n")
