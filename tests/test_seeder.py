from __future__ import annotations

from pathlib import Path

import pytest

from src.metastore.seeder import load_glossary_config, read_yaml_mapping


def test_read_yaml_mapping_rejects_missing_file_with_clear_message(tmp_path: Path) -> None:
    missing_path = tmp_path / "missing.yaml"

    with pytest.raises(ValueError, match=r"config file does not exist:"):
        read_yaml_mapping(missing_path)


def test_read_yaml_mapping_rejects_non_mapping_payload(tmp_path: Path) -> None:
    config_path = tmp_path / "glossary.yaml"
    config_path.write_text("- not-a-mapping\n", encoding="utf-8")

    with pytest.raises(ValueError, match=r"expected a top-level mapping"):
        read_yaml_mapping(config_path)


def test_load_glossary_config_mentions_model_name_in_validation_errors(
    tmp_path: Path,
) -> None:
    glossary_path = tmp_path / "glossary.yaml"
    glossary_path.write_text(
        """
terms:
  - id: gross_written_premium
    domain: underwriting
    definition: Premium booked before reinsurance.
    owner: finance@example.com
    used_in: []
""".strip(),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r"invalid GlossaryConfig config"):
        load_glossary_config(glossary_path)
