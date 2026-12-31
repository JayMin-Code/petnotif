from __future__ import annotations

import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

from profile_store import REPO_DIR
from security import (
    SCHEMA_VERSION,
    action_key,
    redact,
    seal_credentials,
    validate_bot_api,
    validate_user_id,
    validate_username,
)

BUNDLE_DOCS = ("LICENSE", "THIRD_PARTY_NOTICES.md", "README.md")


@dataclass
class BuildResult:
    target_username: str
    ok: bool
    path: Optional[Path] = None
    error: str = ""
    warnings: List[str] = field(default_factory=list)


def compile_profiles(
    profile_names, *, store, bot_api, user_id, exe_path=None, output_dir=None,
    shared_bot=True, on_progress=None, on_status=None, should_cancel=None,
) -> List[BuildResult]:
    """profile_names=None compiles all. Callbacks run on the calling thread."""
    bot_api, user_id = validate_bot_api(bot_api), validate_user_id(user_id)
    requested = store.profile_names() if profile_names is None else profile_names
    names = list(dict.fromkeys(store.resolve(n) for n in requested))
    inputs = {
        "petnotif.exe": Path(exe_path or REPO_DIR / "dist" / "petnotif.exe"),
        "install.bat": REPO_DIR / "install.bat",
        **{doc: REPO_DIR / doc for doc in BUNDLE_DOCS},
    }
    missing = [name for name, path in inputs.items() if not path.is_file()]
    if missing:
        raise FileNotFoundError("Missing build inputs: " + ", ".join(missing))
    output = Path(output_dir or REPO_DIR / "bundles")

    results = []
    for done, name in enumerate(names, 1):
        if should_cancel and should_cancel():
            break
        if on_status:
            on_status(f"Building {name}")
        try:
            path, warnings = _build(store, name, inputs, output, bot_api, user_id, shared_bot)
            results.append(BuildResult(name, True, path, warnings=warnings))
        except Exception as error:
            results.append(BuildResult(name, False, error=redact(f"{type(error).__name__}: {error}", bot_api)))
        if on_status:
            on_status(f"{name}: {'done' if results[-1].ok else 'failed'}")
        if on_progress:
            on_progress(done, len(names))
    return results


def _recipient_config(automations, actions, warnings) -> dict:
    default = automations["default"] or "kiss"
    if not actions:
        warnings.append("No GIFs configured (the placeholder will show).")
    else:
        if default not in actions:
            if automations["default"]:
                warnings.append(f"Default action '{default}' has no GIFs.")
            default = actions[0]
        used = {r["gif"] for r in automations["reminders"]} | set(automations["phrases"].values())
        missing = sorted(used - set(actions))
        if missing:
            warnings.append("No GIFs for: " + ", ".join(missing) + " (another action will play).")
    return {
        "default": default,
        "interval": automations["interval"] or [1800, 3600],
        "reminders": automations["reminders"],
        "phrases": automations["phrases"],
        "waiting": [],
    }


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def _build(store, name, inputs, output, bot_api, user_id, shared_bot):
    name = validate_username(name)
    warnings = []
    with tempfile.TemporaryDirectory(prefix="petnotif-") as temp:
        stage = Path(temp)
        for arcname, source in inputs.items():
            shutil.copy2(source, stage / arcname)
        batch = stage / "install.bat"
        batch.write_bytes(batch.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

        for filename, source in store.sprites(name).items():
            (stage / "sprites").mkdir(exist_ok=True)
            shutil.copy2(source, stage / "sprites" / filename)
        gifs = store.gifs(name)
        for action, sources in gifs.items():
            folder = stage / "gifs" / action_key(action)
            folder.mkdir(parents=True, exist_ok=True)
            for source in sources:
                shutil.copy2(source, folder / source.name)

        _write_json(stage / "config.json",
                    _recipient_config(store.automations(name), sorted(gifs), warnings))
        _write_json(stage / "settings.json", {
            "schema_version": SCHEMA_VERSION,
            "target_username": name,
            "shared_bot": bool(shared_bot),
            "credentials": seal_credentials(bot_api, user_id, name),
        })

        target = output / name
        target.mkdir(parents=True, exist_ok=True)
        final, partial = target / f"{name}.zip", target / f"{name}.zip.tmp"
        try:
            with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in sorted(stage.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(stage).as_posix())
            os.replace(partial, final)
        finally:
            partial.unlink(missing_ok=True)
    return final, warnings
