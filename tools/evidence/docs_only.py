"""The one definition of a docs-only change (#346).

The reviewer assignment, the production sample, the fast checks and docs/agents/sdlc.md use it.
"""


def is_doc(path: str) -> bool:
    return path.endswith(".md") or path.startswith("docs/reviews/")


def docs_only(paths: list[str]) -> bool:
    """Whether a change to these files needs no agent review. A moved file has two paths."""
    return bool(paths) and all(map(is_doc, paths))
