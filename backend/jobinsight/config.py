from __future__ import annotations

import os
import json
import tomllib
from pathlib import Path

from dotenv import load_dotenv

from .models import SourcePolicy


class ConfigurationError(RuntimeError):
    pass


def _discover_project_root() -> Path:
    configured = os.getenv("JOBINSIGHT_PROJECT_ROOT")
    if configured:
        return Path(configured).expanduser().resolve()
    starts = (Path.cwd().resolve(), Path(__file__).resolve().parent)
    for start in starts:
        for candidate in (start, *start.parents):
            if (
                (candidate / "config" / "data_sources.json").is_file()
                and (candidate / "collectors" / "boss-zhipin-scraper").is_dir()
            ):
                return candidate
    return Path(__file__).resolve().parents[2]


PROJECT_ROOT = _discover_project_root()


def load_project_env(env_path: str | Path | None = None, *, override: bool = False) -> Path:
    path = Path(env_path) if env_path is not None else PROJECT_ROOT / ".env"
    if os.getenv("JOBINSIGHT_DEMO_MODE") != "1":
        load_dotenv(dotenv_path=path, override=override)
    return path


def get_beijing_user_key(*, required: bool = True) -> str | None:
    value = os.getenv("BEIJING_OPEN_DATA_USER_KEY")
    if value is not None:
        value = value.strip()
    if not value:
        if required:
            raise ConfigurationError(
                "BEIJING_OPEN_DATA_USER_KEY is missing. Set it in the project .env file."
            )
        return None
    return value


def get_database_path(*, synthetic: bool = False) -> Path:
    variable = "JOBINSIGHT_SYNTHETIC_DB_PATH" if synthetic else "JOBINSIGHT_DB_PATH"
    configured = os.getenv(variable)
    if configured:
        value = configured.strip()
    else:
        settings = load_project_settings()
        key = "synthetic_path" if synthetic else "path"
        value = str(settings.get("database", {}).get(key) or (
            "data/jobinsight_synthetic.db" if synthetic else "data/jobinsight.db"
        ))
    path = Path(value)
    return path if path.is_absolute() else PROJECT_ROOT / path


def load_project_settings(path: str | Path | None = None) -> dict[str, object]:
    if path is None:
        local = PROJECT_ROOT / "config" / "settings.toml"
        path = local if local.is_file() else PROJECT_ROOT / "config" / "settings.example.toml"
    settings_path = Path(path)
    try:
        with settings_path.open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigurationError(f"Unable to read project settings: {settings_path}") from exc


def get_source_policy(
    name: str,
    path: str | Path | None = None,
) -> SourcePolicy:
    source_path = Path(path) if path is not None else PROJECT_ROOT / "config" / "data_sources.json"
    try:
        payload = json.loads(source_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"Unable to read source policy file: {source_path}") from exc
    for item in payload:
        if isinstance(item, dict) and item.get("name") == name:
            return SourcePolicy(**item)
    raise ConfigurationError(f"Source policy {name!r} is not registered in {source_path}")
