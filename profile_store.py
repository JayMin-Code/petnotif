from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
from pathlib import Path

import automations as rules
from security import (
    SCHEMA_VERSION,
    ValidationError,
    action_key,
    is_action,
    safe_stem,
    validate_username,
)

REPO_DIR = Path(__file__).resolve().parent
SPRITE_SLOTS = ("sitting.png", "wiggle.png", "hanging.png", "tray.png")
MANIFEST = "manifest.json"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class ProfileStore:
    def __init__(self, root=REPO_DIR):
        self.root = Path(root)
        self.state_path = self.root / "builder_profiles.json"
        self.data_dir = self.root / "builder_data"
        if self.state_path.exists():
            self.state = self._load()
        else:
            self.state = {"schema_version": SCHEMA_VERSION, "global": rules.empty(), "profiles": {}}
            self.save()

    def _load(self) -> dict:
        raw = json.loads(self.state_path.read_text(encoding="utf-8-sig"))
        if (
            not isinstance(raw, dict)
            or set(raw) != {"schema_version", "global", "profiles"}
            or raw["schema_version"] != SCHEMA_VERSION
        ):
            raise ValidationError("builder_profiles.json has an unexpected layout.")
        profiles, seen = {}, set()
        for name, entry in raw["profiles"].items():
            validate_username(name)
            if name.casefold() in seen:
                raise ValidationError(f"Duplicate profile: {name}")
            seen.add(name.casefold())
            if set(entry) != {"include_global", "ignore_global", "automations"}:
                raise ValidationError(f"Profile {name} has an unexpected layout.")
            profiles[name] = {
                "include_global": entry["include_global"] is True,
                "ignore_global": entry["ignore_global"] is True,
                "automations": rules.sanitize(entry["automations"]),
            }
        return {
            "schema_version": SCHEMA_VERSION,
            "global": rules.sanitize(raw["global"]),
            "profiles": profiles,
        }

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.state_path.with_name(self.state_path.name + ".tmp")
        temp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, self.state_path)

    def profile_names(self) -> list:
        return sorted(self.state["profiles"], key=str.casefold)

    def resolve(self, name) -> str:
        wanted = validate_username(name).casefold()
        for existing in self.state["profiles"]:
            if existing.casefold() == wanted:
                return existing
        raise ValidationError(f"No such profile: {name}")

    def get_profile(self, name) -> dict:
        return copy.deepcopy(self.state["profiles"][self.resolve(name)])

    def automations(self, owner=None) -> dict:
        if owner is None:
            return copy.deepcopy(self.state["global"])
        return self.get_profile(owner)["automations"]

    def set_automations(self, owner, data) -> None:
        clean = rules.sanitize(data)
        if owner is None:
            self.state["global"] = clean
        else:
            self.state["profiles"][self.resolve(owner)]["automations"] = clean
        self.save()

    def create_profile(self, target_username, *, include_global=True, ignore_global=False, automations=None) -> str:
        name = validate_username(target_username)
        if name.casefold() in (n.casefold() for n in self.state["profiles"]):
            raise ValidationError(f"Profile already exists: {name}")
        own = rules.sanitize(automations)
        if include_global:
            own = rules.merge(own, self.state["global"], "merge")
        self.state["profiles"][name] = {
            "include_global": bool(include_global),
            "ignore_global": bool(ignore_global),
            "automations": own,
        }
        if include_global:
            self._copy_global_gifs(name, replace=False)
            self._copy_global_sprites(name, replace=False)
        self.save()
        return name

    def set_ignore_global(self, name, ignore: bool) -> None:
        self.state["profiles"][self.resolve(name)]["ignore_global"] = bool(ignore)
        self.save()

    def delete_profile(self, name) -> None:
        name = self.resolve(name)
        del self.state["profiles"][name]
        shutil.rmtree(self.data_dir / "profiles" / name, ignore_errors=True)
        self.save()

    def _gif_dir(self, owner) -> Path:
        if owner is None:
            return self.data_dir / "global" / "gifs"
        return self.data_dir / "profiles" / self.resolve(owner) / "gifs"

    def gifs(self, owner=None) -> dict:
        root, found = self._gif_dir(owner), {}
        if root.is_dir():
            for folder in sorted(root.iterdir()):
                if folder.is_dir() and is_action(folder.name):
                    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".gif")
                    if files:
                        found[folder.name.casefold()] = files
        return found

    def add_gif(self, owner, action, source) -> bool:
        """Copy a GIF into an action folder. Returns False if identical content exists."""
        action, source = action_key(action), Path(source)
        data = source.read_bytes()
        if not data.startswith(b"GIF8"):
            raise ValidationError(f"{source.name} is not a GIF.")
        folder = self._gif_dir(owner) / action
        folder.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(data).digest()
        if any(hashlib.sha256(p.read_bytes()).digest() == digest for p in folder.iterdir() if p.is_file()):
            return False
        stem, number = safe_stem(source.name), 2
        target = folder / f"{stem}.gif"
        while target.exists():
            target, number = folder / f"{stem}_{number}.gif", number + 1
        target.write_bytes(data)
        return True

    def _copy_global_gifs(self, name, replace: bool) -> None:
        for action, files in self.gifs(None).items():
            if replace:
                shutil.rmtree(self._gif_dir(name) / action, ignore_errors=True)
            for source in files:
                self.add_gif(name, action, source)

    def apply_global(self, mode, profile_names=None, on_progress=None, on_status=None) -> dict:
        if mode not in rules.MODES:
            raise ValidationError(f"mode must be one of {', '.join(rules.MODES)}.")
        names = self.profile_names() if profile_names is None else [self.resolve(n) for n in profile_names]
        report = {}
        for done, name in enumerate(names, 1):
            entry = self.state["profiles"][name]
            if entry["ignore_global"]:
                report[name] = "skipped (ignore_global)"
            elif mode == "ignore":
                report[name] = "unchanged"
            else:
                entry["automations"] = rules.merge(entry["automations"], self.state["global"], mode)
                self._copy_global_gifs(name, replace=mode == "override")
                self._copy_global_sprites(name, replace=mode == "override")
                self._copy_global_sprites(name, replace=mode == "override")
                report[name] = "merged" if mode == "merge" else "overridden"
            if on_status:
                on_status(f"{name}: {report[name]}")
            if on_progress:
                on_progress(done, len(names))
        self.save()
        return report

    def remove_action(self, owner, action) -> None:
        shutil.rmtree(self._gif_dir(owner) / action_key(action), ignore_errors=True)
    def _sprite_dir(self, owner) -> Path:
        return self._gif_dir(owner).parent / "sprites"
    def sprites(self, owner=None) -> dict:
        root = self._sprite_dir(owner)
        if not root.is_dir():
            return {}
        return {p.name: p for p in sorted(root.iterdir())
                if p.is_file() and (p.suffix.lower() == ".png" or p.name == MANIFEST)}
    def _read_png(self, source) -> bytes:
        data = Path(source).read_bytes()
        if not data.startswith(PNG_MAGIC):
            raise ValidationError(f"{Path(source).name} is not a PNG.")
        return data
    def set_sprite(self, owner, slot, source) -> None:
        if slot not in SPRITE_SLOTS:
            raise ValidationError(f"Unknown sprite slot: {slot}")
        data = self._read_png(source)
        folder = self._sprite_dir(owner)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / slot).write_bytes(data)
    def import_sprite_pack(self, owner, source_dir) -> None:
        source_dir = Path(source_dir)
        raw = (source_dir / MANIFEST).read_bytes()
        files = {}
        try:
            for meta in json.loads(raw.decode("utf-8-sig"))["animations"].values():
                sheet = meta["sheet"]
                if Path(sheet).name != sheet or sheet.lower() in SPRITE_SLOTS or not sheet.lower().endswith(".png"):
                    raise ValidationError(f"Invalid sheet name: {sheet}")
                if min(int(meta[k]) for k in ("frames", "frame_width", "frame_height")) < 1:
                    raise ValidationError(f"Invalid frame data for {sheet}")
                files[sheet] = self._read_png(source_dir / sheet)
        except (KeyError, TypeError, AttributeError):
            raise ValidationError("manifest.json has an unexpected layout.") from None
        folder = self._sprite_dir(owner)
        folder.mkdir(parents=True, exist_ok=True)
        for name, data in {**files, MANIFEST: raw}.items():
            (folder / name).write_bytes(data)
    def clear_sprites(self, owner) -> None:
        shutil.rmtree(self._sprite_dir(owner), ignore_errors=True)
    def _copy_global_sprites(self, name, replace: bool) -> None:
        own = self.sprites(name)
        for filename, source in self.sprites(None).items():
            exists = filename in own if filename in SPRITE_SLOTS else MANIFEST in own
            if replace or not exists:
                target = self._sprite_dir(name)
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target / filename)
