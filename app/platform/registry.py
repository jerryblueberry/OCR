"""Extraction-model registry: DB versions + YAML built-ins."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.extraction_model import (
    ExtractionModel,
    ModelVersion,
    ModelVersionStatus,
)
from app.platform.compiler import compile_definition, definition_from_yaml_spec
from app.platform.definitions import ExtractionModelDefinition
from app.registry.loader import DocumentTypeSpec, get_document_type, list_document_types

SourceKind = Literal["db", "yaml"]


class RegistryError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


class PublishedImmutable(RegistryError):
    def __init__(self, key: str, version: int):
        super().__init__(
            "PUBLISHED_IMMUTABLE",
            f"Model {key} v{version} is published and cannot be modified",
        )


class ModelNotFound(RegistryError):
    def __init__(self, key: str, version: int | None = None):
        detail = f" v{version}" if version is not None else ""
        super().__init__("MODEL_NOT_FOUND", f"Model {key}{detail} not found")


@dataclass
class ResolvedModel:
    key: str
    name: str
    version: int
    status: str
    source: SourceKind
    definition: ExtractionModelDefinition
    definition_sha256: str
    workspace_id: str = "default"
    description: str | None = None


def definition_sha256(definition: ExtractionModelDefinition | dict) -> str:
    if isinstance(definition, ExtractionModelDefinition):
        payload = definition.model_dump(mode="json")
    else:
        payload = definition
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def yaml_builtin_definition(document_type: str) -> ExtractionModelDefinition | None:
    spec = get_document_type(document_type)
    if spec is None:
        return None
    return definition_from_yaml_spec(spec)


@lru_cache(maxsize=1)
def list_yaml_builtins() -> tuple[ResolvedModel, ...]:
    out: list[ResolvedModel] = []
    for key in list_document_types():
        definition = yaml_builtin_definition(key)
        if definition is None:
            continue
        out.append(
            ResolvedModel(
                key=definition.key,
                name=definition.name,
                version=1,
                status=ModelVersionStatus.PUBLISHED.value,
                source="yaml",
                definition=definition,
                definition_sha256=definition_sha256(definition),
                description=definition.description,
            )
        )
    return tuple(out)


def clear_yaml_builtin_cache() -> None:
    list_yaml_builtins.cache_clear()


def resolve_yaml(key: str, version: int | None = None) -> ResolvedModel | None:
    if version is not None and version != 1:
        return None
    for item in list_yaml_builtins():
        if item.key == key:
            return item
    return None


async def create_model(
    db: AsyncSession,
    *,
    definition: ExtractionModelDefinition,
    workspace_id: str = "default",
) -> tuple[ExtractionModel, ModelVersion]:
    """Create model + draft v1 from a validated definition."""
    existing = await db.scalar(
        select(ExtractionModel).where(
            ExtractionModel.workspace_id == workspace_id,
            ExtractionModel.key == definition.key,
        )
    )
    if existing is not None:
        raise RegistryError(
            "MODEL_EXISTS",
            f"Model key already exists in workspace: {definition.key}",
        )
    # Ensure definition compiles.
    compile_definition(definition)
    model = ExtractionModel(
        workspace_id=workspace_id,
        key=definition.key,
        name=definition.name,
        description=definition.description or None,
    )
    version = ModelVersion(
        version=1,
        status=ModelVersionStatus.DRAFT,
        definition=definition.model_dump(mode="json"),
        definition_sha256=definition_sha256(definition),
    )
    model.versions.append(version)
    db.add(model)
    await db.flush()
    return model, version


async def list_models(
    db: AsyncSession,
    *,
    workspace_id: str = "default",
) -> list[dict[str, Any]]:
    rows = (
        await db.scalars(
            select(ExtractionModel)
            .where(ExtractionModel.workspace_id == workspace_id)
            .options(selectinload(ExtractionModel.versions))
            .order_by(ExtractionModel.key)
        )
    ).all()
    items: list[dict[str, Any]] = []
    for model in rows:
        items.append(_model_summary(model, source="db"))
    for builtin in list_yaml_builtins():
        if any(i["key"] == builtin.key for i in items):
            continue
        items.append(
            {
                "key": builtin.key,
                "name": builtin.name,
                "description": builtin.description,
                "source": "yaml",
                "workspace_id": workspace_id,
                "versions": [
                    {
                        "version": 1,
                        "status": "published",
                        "definition_sha256": builtin.definition_sha256,
                    }
                ],
            }
        )
    items.sort(key=lambda i: i["key"])
    return items


async def get_model(
    db: AsyncSession,
    key: str,
    *,
    workspace_id: str = "default",
) -> dict[str, Any]:
    model = await _load_model(db, key, workspace_id=workspace_id)
    if model is not None:
        return _model_summary(model, source="db", include_definitions=True)
    builtin = resolve_yaml(key)
    if builtin is None:
        raise ModelNotFound(key)
    return {
        "key": builtin.key,
        "name": builtin.name,
        "description": builtin.description,
        "source": "yaml",
        "workspace_id": workspace_id,
        "versions": [
            {
                "version": 1,
                "status": "published",
                "definition_sha256": builtin.definition_sha256,
                "definition": builtin.definition.model_dump(mode="json"),
                "published_at": None,
            }
        ],
    }


async def create_draft(
    db: AsyncSession,
    key: str,
    *,
    workspace_id: str = "default",
    definition: ExtractionModelDefinition | None = None,
) -> ModelVersion:
    """Create a new draft version from the latest version (or provided definition)."""
    model = await _load_model(db, key, workspace_id=workspace_id)
    if model is None:
        # Promote a YAML built-in into the DB as the base for drafting.
        builtin = resolve_yaml(key)
        if builtin is None:
            raise ModelNotFound(key)
        model = ExtractionModel(
            workspace_id=workspace_id,
            key=builtin.key,
            name=builtin.name,
            description=builtin.description,
        )
        # Persist published v1 from YAML so history is intact.
        v1 = ModelVersion(
            version=1,
            status=ModelVersionStatus.PUBLISHED,
            definition=builtin.definition.model_dump(mode="json"),
            definition_sha256=builtin.definition_sha256,
            published_at=datetime.now(timezone.utc),
        )
        model.versions.append(v1)
        db.add(model)
        await db.flush()

    latest = max(model.versions, key=lambda v: v.version)
    next_version = latest.version + 1
    if definition is None:
        definition = ExtractionModelDefinition.model_validate(latest.definition)
        # Keep key aligned with model.
        definition = definition.model_copy(update={"key": model.key, "name": model.name})
    else:
        definition = definition.model_copy(update={"key": model.key})
        if not definition.name:
            definition = definition.model_copy(update={"name": model.name})
    compile_definition(definition)
    draft = ModelVersion(
        model_id=model.id,
        version=next_version,
        status=ModelVersionStatus.DRAFT,
        definition=definition.model_dump(mode="json"),
        definition_sha256=definition_sha256(definition),
    )
    db.add(draft)
    await db.flush()
    return draft


async def update_draft(
    db: AsyncSession,
    key: str,
    version: int,
    definition: ExtractionModelDefinition,
    *,
    workspace_id: str = "default",
) -> ModelVersion:
    model = await _load_model(db, key, workspace_id=workspace_id)
    if model is None:
        raise ModelNotFound(key)
    row = _find_version(model, version)
    if row is None:
        raise ModelNotFound(key, version)
    if row.status != ModelVersionStatus.DRAFT:
        raise PublishedImmutable(key, version)
    definition = definition.model_copy(update={"key": model.key})
    compile_definition(definition)
    row.definition = definition.model_dump(mode="json")
    row.definition_sha256 = definition_sha256(definition)
    model.name = definition.name
    model.description = definition.description or None
    await db.flush()
    return row


async def publish(
    db: AsyncSession,
    key: str,
    version: int,
    *,
    workspace_id: str = "default",
) -> ModelVersion:
    model = await _load_model(db, key, workspace_id=workspace_id)
    if model is None:
        raise ModelNotFound(key)
    row = _find_version(model, version)
    if row is None:
        raise ModelNotFound(key, version)
    if row.status == ModelVersionStatus.PUBLISHED:
        return row
    if row.status != ModelVersionStatus.DRAFT:
        raise RegistryError(
            "INVALID_STATUS",
            f"Only draft versions can be published (got {row.status.value})",
        )
    definition = ExtractionModelDefinition.model_validate(row.definition)
    compile_definition(definition)
    row.status = ModelVersionStatus.PUBLISHED
    row.published_at = datetime.now(timezone.utc)
    await db.flush()
    return row


async def resolve(
    db: AsyncSession,
    key: str,
    version: int | None = None,
    *,
    workspace_id: str = "default",
) -> ResolvedModel:
    """Resolve a published (or explicit) model version for processing."""
    model = await _load_model(db, key, workspace_id=workspace_id)
    if model is not None:
        if version is None:
            published = [
                v for v in model.versions if v.status == ModelVersionStatus.PUBLISHED
            ]
            if not published:
                raise RegistryError(
                    "NO_PUBLISHED_VERSION",
                    f"Model {key} has no published version",
                )
            row = max(published, key=lambda v: v.version)
        else:
            row = _find_version(model, version)
            if row is None:
                raise ModelNotFound(key, version)
        definition = ExtractionModelDefinition.model_validate(row.definition)
        return ResolvedModel(
            key=model.key,
            name=model.name,
            version=row.version,
            status=row.status.value,
            source="db",
            definition=definition,
            definition_sha256=row.definition_sha256,
            workspace_id=workspace_id,
            description=model.description,
        )

    builtin = resolve_yaml(key, version)
    if builtin is None:
        raise ModelNotFound(key, version)
    return builtin


async def get_version_row(
    db: AsyncSession,
    key: str,
    version: int,
    *,
    workspace_id: str = "default",
) -> ModelVersion | None:
    model = await _load_model(db, key, workspace_id=workspace_id)
    if model is None:
        return None
    return _find_version(model, version)


def compile_or_raise(definition: ExtractionModelDefinition) -> DocumentTypeSpec:
    return compile_definition(definition)


async def _load_model(
    db: AsyncSession,
    key: str,
    *,
    workspace_id: str,
) -> ExtractionModel | None:
    return await db.scalar(
        select(ExtractionModel)
        .where(
            ExtractionModel.workspace_id == workspace_id,
            ExtractionModel.key == key,
        )
        .options(selectinload(ExtractionModel.versions))
    )


def _find_version(model: ExtractionModel, version: int) -> ModelVersion | None:
    for row in model.versions:
        if row.version == version:
            return row
    return None


def _model_summary(
    model: ExtractionModel,
    *,
    source: SourceKind,
    include_definitions: bool = False,
) -> dict[str, Any]:
    versions = []
    for row in sorted(model.versions, key=lambda v: v.version):
        item: dict[str, Any] = {
            "version": row.version,
            "status": row.status.value,
            "definition_sha256": row.definition_sha256,
            "published_at": row.published_at.isoformat() if row.published_at else None,
        }
        if include_definitions:
            item["definition"] = row.definition
        versions.append(item)
    return {
        "key": model.key,
        "name": model.name,
        "description": model.description,
        "source": source,
        "workspace_id": model.workspace_id,
        "versions": versions,
    }
