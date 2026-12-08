def retrieve(profile, symptom):
    """Local runbook lookup. Return candidate probes for this app."""
    return list(profile.probes) if symptom.strip() else []
