from pathlib import Path

import yaml

from .models import RadarConfig


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        value = yaml.safe_load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"Configuration must be a mapping: {path}")
    return value


def _string_list(data: dict, field: str) -> tuple[str, ...]:
    value = data.get(field)
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 100
        or any(
            not isinstance(item, str)
            or not item.strip()
            or len(item.strip()) > 200
            for item in value
        )
    ):
        raise ValueError(f"{field} must be a non-empty list of bounded strings")
    return tuple(item.strip() for item in value)


def _reject_unknown(data: dict, allowed: set[str], filename: str) -> None:
    unknown = set(data) - allowed
    if unknown:
        raise ValueError(f"Unknown field in {filename}")


def load_config(root: Path) -> RadarConfig:
    keywords = _read_yaml(root / "config" / "keywords.yml")
    audience = _read_yaml(root / "config" / "audience.yml")
    _reject_unknown(
        keywords, {"topics", "exclude_terms", "max_queries_per_day"}, "keywords.yml"
    )
    _reject_unknown(audience, {"audiences", "conversion_paths"}, "audience.yml")
    max_queries = keywords.get("max_queries_per_day", 20)
    if (
        not isinstance(max_queries, int)
        or isinstance(max_queries, bool)
        or not 1 <= max_queries <= 100
    ):
        raise ValueError("max_queries_per_day must be between 1 and 100")
    return RadarConfig(
        topics=_string_list(keywords, "topics"),
        exclude_terms=_string_list(keywords, "exclude_terms"),
        max_queries_per_day=max_queries,
        audiences=_string_list(audience, "audiences"),
        conversion_paths=_string_list(audience, "conversion_paths"),
    )
