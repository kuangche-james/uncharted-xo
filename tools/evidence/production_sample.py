"""Which merges the production sample counts (#241). README.md states the rules."""

from datetime import datetime

# Copied from upstream unchanged, so an update there is a dependency update.
VENDORED = (".agents/skills/", "omarchy/vendor/")


class InvalidMerge(ValueError):
    """Names the merge by its place in the list, and the field."""


def _is_time(value) -> bool:
    """Whether this is a real UTC second as GitHub writes it, so text order is time order."""
    form = "%Y-%m-%dT%H:%M:%SZ"
    try:
        return datetime.strptime(value, form).strftime(form) == value
    except (TypeError, ValueError):
        return False


# No review outcome is among them, so results can't change which merges count.
FIELDS = {
    "files": lambda value: (
        type(value) is list
        and value != []
        and all(type(path) is str and path for path in value)
    ),
    "merged_at": _is_time,
    "pull_request": lambda value: type(value) is int and value > 0,
}


def _check(merges: list[dict], bootstrap: int | None) -> None:
    if bootstrap is not None and not FIELDS["pull_request"](bootstrap):
        raise InvalidMerge("invalid bootstrap")
    seen = set()
    for place, merge in enumerate(merges, 1):
        if type(merge) is not dict:
            raise InvalidMerge(f"merge {place}: not an object")
        if merge.keys() != FIELDS.keys():
            raise InvalidMerge(f"merge {place}: fields must be {', '.join(FIELDS)}")
        for field, valid in FIELDS.items():
            if not valid(merge[field]):
                raise InvalidMerge(f"merge {place}: invalid {field}")
        number = merge["pull_request"]
        if number in seen:
            raise InvalidMerge(f"merge {place}: repeated #{number}")
        seen.add(number)
    if bootstrap is not None and bootstrap not in seen:
        raise InvalidMerge(f"bootstrap #{bootstrap} is not among the merges")


def _is_doc(path: str) -> bool:
    return path.endswith(".md") or path.startswith("docs/")


def _is_dependency(path: str, files: list[str]) -> bool:
    if path.startswith(VENDORED):
        return True
    name = path.rpartition("/")[2]
    if name == "pyproject.toml":
        # It also holds tool settings. A dependency change moves its lock too.
        return path.removesuffix(name) + "uv.lock" in files
    return name.endswith((".lock", ".pin")) or name == "requirements.txt"


def _exclusion_reason(files: list[str]) -> str | None:
    """Return why these changed files keep a merge out of the sample, or None."""
    if all(_is_doc(path) for path in files):
        return "docs_only"
    if all(_is_doc(path) or _is_dependency(path, files) for path in files):
        return "dependency_only"
    return None


def _merge_order(merge: dict) -> tuple[str, int]:
    return merge["merged_at"], merge["pull_request"]


def select_sample(merges: list[dict], bootstrap: int | None) -> dict:
    """Sort merges to main into the sample, later eligible ones and exclusions.

    bootstrap is the number of the PR that closed #150, or None until it merges.
    """
    merges = list(merges)  # read twice below, which would empty a generator
    _check(merges, bootstrap)
    eligible, excluded = [], {}
    bootstrapped = False
    for merge in sorted(merges, key=_merge_order):
        number = merge["pull_request"]
        if number == bootstrap:
            bootstrapped = True
            excluded[number] = "bootstrap"
        elif not bootstrapped:
            excluded[number] = "setup"
        elif reason := _exclusion_reason(merge["files"]):
            excluded[number] = reason
        else:
            eligible.append(number)
    return {"sample": eligible[:5], "later": eligible[5:], "excluded": excluded}
