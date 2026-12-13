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
    critical = " ".join(
        row.message for row in evidence
        if row.level in {"WARN", "ERROR"} or row.kind in {"deployment", "trace"}
    )
    critical_tokens = {
        word for word in re.findall(r"[a-z0-9_]+", critical.lower()) if len(word) > 3
    }
    structured_signals = {
        token for token in critical_tokens if "_" in token
    }
    chunks = []
    for chunk in re.split(r"^## ", document, flags=re.MULTILINE)[1:]:
        title, _, body = chunk.partition("\n")
        identifier = re.search(r"^Section ID: (\S+)$", body, re.MULTILINE)
        if identifier is None:
            raise ValueError("runbook section is missing its ID")
        words = set(re.findall(r"[a-z0-9_]+", chunk.lower()))
        section = RunbookSection(
            section_id=identifier[1], app=app, version=version[1],
            title=title, text=body.strip(),
        )
        chunks.append((words, body, section))
    if not chunks:
        raise ValueError("application runbook contains no sections")
    focused = tokens | critical_tokens
    frequency = {
        token: sum(token in words for words, _, _ in chunks)
        for token in focused
    }
    sections = []
    for words, body, section in chunks:
        distinctive = {
            token for token in focused & words if frequency[token] <= 4
        }
        score = (
            sum(10 if frequency[token] <= 1 else 5 for token in distinctive)
            + 3 * len(critical_tokens & distinctive)
            + 8 * len(structured_signals & distinctive)
        )
        if gaps and "Category: evidence-gaps" in body:
            score += len(tokens) + 1
        sections.append((score, section))
    ranked = sorted(sections, key=lambda pair: -pair[0])
    if app == "payment-replay":
        triage = next(
            (section for _, section in ranked if section.section_id == "REPLAY-RB-00"),
            None,
        )
        selected = [section for _, section in ranked[:limit]]
        if triage is not None and triage not in selected:
            selected = [triage] + selected[:max(0, limit - 1)]
        return selected
    return [section for _, section in ranked[:limit]]
