from __future__ import annotations

import json
import re
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from jobinsight.config import PROJECT_ROOT


DEFAULT_MAPPING_PATH = PROJECT_ROOT / "config" / "boss_occupation_mapping.json"
DEFAULT_PLAN_ROOT = PROJECT_ROOT / "data" / "raw" / "boss"
EMBEDDED_COLLECTOR_SCRIPT = (
    PROJECT_ROOT / "collectors" / "boss-zhipin-scraper" / "scripts" / "boss_cdp_raw.py"
)
TASK_STATUSES = frozenset({"planned", "running", "success", "failed"})
_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class BossTaskConfigurationError(ValueError):
    """A mapping or task manifest is missing, ambiguous, or unsafe."""


def _normalized_keyword(value: str) -> str:
    return " ".join(str(value or "").strip().casefold().split())


@dataclass(frozen=True, slots=True)
class KeywordMapping:
    keyword: str
    occupation_category: str
    slug: str


class BossOccupationMapping:
    def __init__(self, entries: Iterable[KeywordMapping]) -> None:
        self.entries = tuple(entries)
        if not self.entries:
            raise BossTaskConfigurationError("BOSS occupation mapping is empty.")
        self._by_keyword: dict[str, KeywordMapping] = {}
        used_slugs: set[str] = set()
        for entry in self.entries:
            keyword = entry.keyword.strip()
            category = entry.occupation_category.strip()
            slug = entry.slug.strip()
            if not keyword or not category:
                raise BossTaskConfigurationError(
                    "Every BOSS mapping requires keyword and occupation_category."
                )
            if not _SLUG_RE.fullmatch(slug):
                raise BossTaskConfigurationError(
                    f"Invalid BOSS task slug {slug!r}; use lowercase ASCII words."
                )
            key = _normalized_keyword(keyword)
            previous = self._by_keyword.get(key)
            if previous is not None:
                raise BossTaskConfigurationError(
                    f"Keyword mapping conflict for {keyword!r}: "
                    f"{previous.occupation_category!r} and {category!r}."
                )
            if slug in used_slugs:
                raise BossTaskConfigurationError(f"Duplicate BOSS task slug: {slug!r}.")
            used_slugs.add(slug)
            self._by_keyword[key] = KeywordMapping(keyword, category, slug)

    @classmethod
    def load(cls, path: str | Path = DEFAULT_MAPPING_PATH) -> "BossOccupationMapping":
        source = Path(path)
        try:
            payload = json.loads(source.read_text(encoding="utf-8"))
        except OSError as exc:
            raise BossTaskConfigurationError(
                f"BOSS occupation mapping cannot be read: {source}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise BossTaskConfigurationError(
                f"BOSS occupation mapping is invalid JSON: {source}"
            ) from exc
        occupations = payload.get("occupations") if isinstance(payload, dict) else None
        if not isinstance(occupations, list):
            raise BossTaskConfigurationError("Mapping must contain an occupations array.")
        entries: list[KeywordMapping] = []
        for occupation in occupations:
            if not isinstance(occupation, dict):
                raise BossTaskConfigurationError("Every occupation mapping must be an object.")
            category = str(occupation.get("occupation_category") or "").strip()
            keywords = occupation.get("keywords")
            if not isinstance(keywords, list):
                raise BossTaskConfigurationError(
                    f"Occupation {category!r} must contain a keywords array."
                )
            for item in keywords:
                if not isinstance(item, dict):
                    raise BossTaskConfigurationError("Every keyword mapping must be an object.")
                entries.append(
                    KeywordMapping(
                        keyword=str(item.get("keyword") or ""),
                        occupation_category=category,
                        slug=str(item.get("slug") or ""),
                    )
                )
        return cls(entries)

    def resolve(self, keyword: str) -> KeywordMapping:
        entry = self._by_keyword.get(_normalized_keyword(keyword))
        if entry is None:
            raise BossTaskConfigurationError(
                f"Unknown BOSS keyword {keyword!r}; add an explicit mapping before planning."
            )
        return entry

    @property
    def categories(self) -> set[str]:
        return {entry.occupation_category for entry in self.entries}


def embedded_collector_version() -> str:
    try:
        text = EMBEDDED_COLLECTOR_SCRIPT.read_text(encoding="utf-8")
    except OSError as exc:
        raise BossTaskConfigurationError("Embedded BOSS collector script is missing.") from exc
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if match is None:
        raise BossTaskConfigurationError("Embedded BOSS collector version is not defined.")
    return match.group(1)


@dataclass(frozen=True, slots=True)
class BossTaskManifest:
    task_id: str
    keyword: str
    occupation_category: str
    city: str
    pages: int
    max_details: int
    created_at: str
    collector_version: str
    list_output: str
    detail_output: str
    task_status: str = "planned"

    def validate(self) -> "BossTaskManifest":
        if not self.task_id.strip():
            raise BossTaskConfigurationError("task_id is required.")
        if not self.keyword.strip() or not self.occupation_category.strip():
            raise BossTaskConfigurationError("keyword and occupation_category are required.")
        if not self.city.strip():
            raise BossTaskConfigurationError("city is required.")
        if self.pages < 1 or self.pages > 20:
            raise BossTaskConfigurationError("pages must be between 1 and 20.")
        if self.max_details < 1:
            raise BossTaskConfigurationError("max_details must be positive.")
        if self.task_status not in TASK_STATUSES:
            raise BossTaskConfigurationError(
                f"task_status must be one of {sorted(TASK_STATUSES)}."
            )
        if not self.collector_version.strip():
            raise BossTaskConfigurationError("collector_version is required.")
        list_path = Path(self.list_output)
        detail_path = Path(self.detail_output)
        if list_path == detail_path:
            raise BossTaskConfigurationError("list_output and detail_output must differ.")
        return self

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()


def load_manifest(
    path: str | Path,
    *,
    mapping: BossOccupationMapping | None = None,
) -> BossTaskManifest:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
        manifest = BossTaskManifest(**payload).validate()
    except OSError as exc:
        raise BossTaskConfigurationError(f"BOSS manifest cannot be read: {source}") from exc
    except json.JSONDecodeError as exc:
        raise BossTaskConfigurationError(f"BOSS manifest is invalid JSON: {source}") from exc
    except TypeError as exc:
        raise BossTaskConfigurationError(
            f"BOSS manifest fields do not match the required schema: {source}"
        ) from exc
    occupation_mapping = mapping or BossOccupationMapping.load()
    expected = occupation_mapping.resolve(manifest.keyword)
    if expected.occupation_category != manifest.occupation_category:
        raise BossTaskConfigurationError(
            f"Manifest classification conflict for {manifest.keyword!r}: "
            f"expected {expected.occupation_category!r}, got "
            f"{manifest.occupation_category!r}."
        )
    return manifest


def resolve_output_path(manifest_path: str | Path, output: str) -> Path:
    candidate = Path(output)
    if not candidate.is_absolute():
        candidate = Path(manifest_path).resolve().parent / candidate
    return candidate.resolve()


def update_manifest_status(path: str | Path, status: str) -> BossTaskManifest:
    manifest = load_manifest(path)
    updated = replace(manifest, task_status=status).validate()
    _atomic_write_json(Path(path), updated.as_dict())
    return updated


def validate_unique_outputs(
    manifest_paths: Iterable[str | Path],
) -> None:
    used: dict[Path, Path] = {}
    for manifest_path in manifest_paths:
        source = Path(manifest_path).resolve()
        manifest = load_manifest(source)
        for output in (manifest.list_output, manifest.detail_output):
            resolved = resolve_output_path(source, output)
            previous = used.get(resolved)
            if previous is not None:
                raise BossTaskConfigurationError(
                    f"Output path collision: {resolved} is used by {previous} and {source}."
                )
            used[resolved] = source


def create_batch_plan(
    *,
    batch_id: str,
    city: str,
    city_slug: str,
    root: str | Path = DEFAULT_PLAN_ROOT,
    mapping_path: str | Path = DEFAULT_MAPPING_PATH,
    pages: int = 1,
    max_details: int = 5,
    created_at: str | None = None,
) -> list[Path]:
    if not re.fullmatch(r"\d{6}", batch_id):
        raise BossTaskConfigurationError("batch_id must use YYYYMM format.")
    if not _SLUG_RE.fullmatch(city_slug):
        raise BossTaskConfigurationError("city_slug must use lowercase ASCII words.")
    mapping = BossOccupationMapping.load(mapping_path)
    timestamp = created_at or datetime.now(timezone.utc).astimezone().isoformat()
    collector_version = embedded_collector_version()
    batch_root = Path(root).resolve() / batch_id
    plans: list[tuple[Path, BossTaskManifest]] = []
    output_paths: set[Path] = set()
    for entry in mapping.entries:
        task_dir = batch_root / f"{city_slug}_{entry.slug}"
        manifest_path = task_dir / "manifest.json"
        list_path = task_dir / "jobs.json"
        detail_path = task_dir / "details.json"
        manifest = BossTaskManifest(
            task_id=f"{batch_id}-{city_slug}-{entry.slug}",
            keyword=entry.keyword,
            occupation_category=entry.occupation_category,
            city=city,
            pages=pages,
            max_details=max_details,
            created_at=timestamp,
            collector_version=collector_version,
            list_output="jobs.json",
            detail_output="details.json",
            task_status="planned",
        ).validate()
        for candidate in (manifest_path, list_path, detail_path):
            resolved = candidate.resolve()
            if resolved in output_paths:
                raise BossTaskConfigurationError(f"Planned path collision: {resolved}")
            output_paths.add(resolved)
            if candidate.exists():
                raise FileExistsError(
                    f"Refusing to overwrite existing BOSS task file: {candidate}"
                )
        plans.append((manifest_path, manifest))
    for manifest_path, manifest in plans:
        _atomic_write_json(manifest_path, manifest.as_dict())
    return [path for path, _manifest in plans]


__all__ = [
    "BossOccupationMapping",
    "BossTaskConfigurationError",
    "BossTaskManifest",
    "DEFAULT_MAPPING_PATH",
    "DEFAULT_PLAN_ROOT",
    "KeywordMapping",
    "create_batch_plan",
    "embedded_collector_version",
    "load_manifest",
    "resolve_output_path",
    "update_manifest_status",
    "validate_unique_outputs",
]
