import re

from .prompts import application_resource
from .telemetry import RunbookSection


def retrieve(profile, symptom):
    """Local runbook lookup. Return candidate probes for this app."""
    return list(profile.probes) if symptom.strip() else []


def retrieve_sections(app, symptom, evidence, gaps=(), limit=3):
    """Rank registered app runbook sections locally; no embedding service needed."""
    document = application_resource(app, "runbook")
    version = re.search(r"^Version: (.+)$", document, re.MULTILINE)
    if version is None:
        raise ValueError("runbook is missing its version")
    query = " ".join([symptom] + [row.message + " " + (row.metric or "") for row in evidence])
    tokens = {word for word in re.findall(r"[a-z0-9_]+", query.lower()) if len(word) > 3}
    sections = []
    for chunk in re.split(r"^## ", document, flags=re.MULTILINE)[1:]:
        title, _, body = chunk.partition("\n")
        identifier = re.search(r"^Section ID: (\S+)$", body, re.MULTILINE)
        if identifier is None:
            raise ValueError("runbook section is missing its ID")
        words = set(re.findall(r"[a-z0-9_]+", chunk.lower()))
        score = len(tokens & words)
        if gaps and "Category: evidence-gaps" in body:
            score += len(tokens) + 1
        section = RunbookSection(
            section_id=identifier[1], app=app, version=version[1],
            title=title, text=body.strip(),
        )
        sections.append((score, section))
    if not sections:
        raise ValueError("application runbook contains no sections")
    return [section for _, section in sorted(sections, key=lambda pair: -pair[0])[:limit]]
