"""Readable root errors for AnyIO/MCP exception groups."""


def root_exceptions(exc):
    if isinstance(exc, BaseExceptionGroup):
        roots = []
        for child in exc.exceptions:
            roots.extend(root_exceptions(child))
        return roots
    return [exc]


def exception_summary(exc, limit=1400):
    summaries = []
    for error in root_exceptions(exc):
        value = f"{type(error).__name__}: {error}"
        if value not in summaries:
            summaries.append(value)
    text = " | ".join(summaries)
    return text[:limit] + "..." if len(text) > limit else text
