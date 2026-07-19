from pathlib import Path

import pytest

from xhs_radar.config import load_config


def test_load_config_reads_topics_and_limits(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "keywords.yml").write_text(
        "topics: [AI变现, 美业培训]\nexclude_terms: [招聘]\nmax_queries_per_day: 20\n",
        encoding="utf-8",
    )
    (config_dir / "audience.yml").write_text(
        "audiences: [准备转行的宝妈]\nconversion_paths: [领取清单]\n",
        encoding="utf-8",
    )

    config = load_config(tmp_path)

    assert config.topics == ("AI变现", "美业培训")
    assert config.max_queries_per_day == 20
    assert config.audiences == ("准备转行的宝妈",)


def test_load_config_defaults_max_queries_per_day(tmp_path: Path) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "keywords.yml").write_text(
        "topics: [AI变现]\nexclude_terms: [招聘]\n", encoding="utf-8"
    )
    (config_dir / "audience.yml").write_text(
        "audiences: [宝妈]\nconversion_paths: [领取清单]\n", encoding="utf-8"
    )

    config = load_config(tmp_path)

    assert config.max_queries_per_day == 20


@pytest.mark.parametrize("max_queries_per_day", [0, 101])
def test_load_config_rejects_out_of_range_max_queries_per_day(
    tmp_path: Path, max_queries_per_day: int
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "keywords.yml").write_text(
        f"max_queries_per_day: {max_queries_per_day}\n", encoding="utf-8"
    )
    (config_dir / "audience.yml").write_text("{}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="max_queries_per_day must be between 1 and 100"):
        load_config(tmp_path)


@pytest.mark.parametrize(
    ("filename", "field", "yaml_value"),
    [
        ("keywords.yml", "topics", "AI变现"),
        ("keywords.yml", "topics", "null"),
        ("keywords.yml", "topics", "[]"),
        ("keywords.yml", "topics", "[AI变现, 7]"),
        ("keywords.yml", "exclude_terms", "招聘"),
        ("keywords.yml", "exclude_terms", "[]"),
        ("audience.yml", "audiences", "宝妈"),
        ("audience.yml", "audiences", "[]"),
        ("audience.yml", "conversion_paths", "领取清单"),
        ("audience.yml", "conversion_paths", "[领取清单, false]"),
    ],
)
def test_load_config_rejects_non_string_or_empty_lists(
    tmp_path: Path, filename: str, field: str, yaml_value: str
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    values = {
        "keywords.yml": {
            "topics": "[AI变现]",
            "exclude_terms": "[招聘]",
            "max_queries_per_day": "20",
        },
        "audience.yml": {
            "audiences": "[宝妈]",
            "conversion_paths": "[领取清单]",
        },
    }
    values[filename][field] = yaml_value
    for name, fields in values.items():
        (config_dir / name).write_text(
            "".join(f"{key}: {value}\n" for key, value in fields.items()),
            encoding="utf-8",
        )

    with pytest.raises(ValueError, match=field):
        load_config(tmp_path)


@pytest.mark.parametrize("yaml_value", ["true", "1.5", "'20'", "null"])
def test_load_config_rejects_non_integer_max_queries(
    tmp_path: Path, yaml_value: str
) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "keywords.yml").write_text(
        f"topics: [AI变现]\nexclude_terms: [招聘]\nmax_queries_per_day: {yaml_value}\n",
        encoding="utf-8",
    )
    (config_dir / "audience.yml").write_text(
        "audiences: [宝妈]\nconversion_paths: [领取清单]\n", encoding="utf-8"
    )

    with pytest.raises(ValueError, match="max_queries_per_day"):
        load_config(tmp_path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("topics", "x" * 201),
        ("exclude_terms", "x" * 201),
        ("audiences", "x" * 201),
        ("conversion_paths", "x" * 201),
    ],
)
def test_load_config_bounds_text_members(tmp_path: Path, field: str, value: str) -> None:
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    keywords = {
        "topics": ["AI变现"],
        "exclude_terms": ["招聘"],
        "max_queries_per_day": 20,
    }
    audience = {"audiences": ["宝妈"], "conversion_paths": ["领取清单"]}
    target = keywords if field in keywords else audience
    target[field] = [value]
    import yaml

    (config_dir / "keywords.yml").write_text(
        yaml.safe_dump(keywords, allow_unicode=True), encoding="utf-8"
    )
    (config_dir / "audience.yml").write_text(
        yaml.safe_dump(audience, allow_unicode=True), encoding="utf-8"
    )

    with pytest.raises(ValueError, match=field):
        load_config(tmp_path)
