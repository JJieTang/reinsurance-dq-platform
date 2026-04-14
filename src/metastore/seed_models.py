from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class GlossaryUsage(BaseModel):
    """Reference from a glossary term to a dataset column."""

    model_config = ConfigDict(extra="forbid")

    dataset: str = Field(min_length=1)
    column: str = Field(min_length=1)


class GlossaryTermConfig(BaseModel):
    """Glossary term metadata loaded during metastore seeding."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    domain: str = Field(min_length=1)
    definition: str = Field(min_length=1)
    owner: str = Field(min_length=1)
    used_in: list[GlossaryUsage] = Field(default_factory=list)


class GlossaryConfig(BaseModel):
    """Top-level glossary YAML structure."""

    model_config = ConfigDict(extra="forbid")

    terms: list[GlossaryTermConfig] = Field(min_length=1)


class TeamConfig(BaseModel):
    """Owner team metadata loaded during metastore seeding."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    manager: str = Field(min_length=1)
    slack_channel: str | None = None
    pager_rotation: str | None = None
    responsibilities: list[str] = Field(default_factory=list)


class OwnersConfig(BaseModel):
    """Top-level owners YAML structure."""

    model_config = ConfigDict(extra="forbid")

    teams: list[TeamConfig] = Field(min_length=1)


class LineageNodeConfig(BaseModel):
    """Node definition used by lineage edges."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    label: str = Field(min_length=1)
    layer: str = Field(min_length=1)
    dataset: str | None = None


class LineageEdgeConfig(BaseModel):
    """Directed lineage edge between two nodes."""

    model_config = ConfigDict(extra="forbid")

    from_: str = Field(alias="from", min_length=1)
    to: str = Field(min_length=1)
    transformation: str | None = None


class LineageConfig(BaseModel):
    """Top-level lineage YAML structure."""

    model_config = ConfigDict(extra="forbid")

    nodes: list[LineageNodeConfig] = Field(min_length=1)
    edges: list[LineageEdgeConfig] = Field(min_length=1)
