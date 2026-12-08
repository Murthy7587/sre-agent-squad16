class IncidentMemory:
    """Per-run observations. A new CLI invocation starts empty."""
    def __init__(self):
        self.rows = {}

    def record(self, evidence):
        if evidence.id in self.rows:
            raise ValueError("duplicate evidence ID")
        self.rows[evidence.id] = evidence

    def recall(self):
        return list(self.rows.values())
