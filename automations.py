from __future__ import annotations

import unicodedata

from security import ValidationError, action_key

MODES = ("merge", "override", "ignore")


def clean_text(text) -> str:
    return " ".join(unicodedata.normalize("NFC", str(text)).split())


def text_key(text) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(text)).casefold().split())


def phrase_key(text) -> str:
    return text_key(text).rstrip(" .!?~")


def empty() -> dict:
    return {"default": None, "interval": None, "reminders": [], "phrases": {}}


def upsert_reminder(reminders: list, action, message, replace: bool = False) -> str:
    action, message = action_key(action), clean_text(message)
    if not message:
        raise ValidationError("Message cannot be empty.")
    key = text_key(message)
    for item in reminders:
        if text_key(item.get("message", "")) == key:
            if replace and item.get("gif") != action:
                item["gif"] = action
                return "updated"
            return "unchanged"
    reminders.append({"gif": action, "message": message})
    return "added"


def _interval(value) -> list:
    if not (
        isinstance(value, (list, tuple))
        and len(value) == 2
        and all(type(v) is int for v in value)
        and 5 <= value[0] <= value[1] <= 86400
    ):
        raise ValidationError("interval must be [low, high] seconds between 5 and 86400.")
    return list(value)


def sanitize(raw) -> dict:
    """Validate and deduplicate an automations block. The first duplicate wins."""
    raw = raw or {}
    out = empty()
    if not isinstance(raw, dict) or set(raw) - set(out):
        raise ValidationError("Automations contain unexpected keys.")
    if raw.get("default"):
        out["default"] = action_key(raw["default"])
    if raw.get("interval") is not None:
        out["interval"] = _interval(raw["interval"])
    for item in raw.get("reminders") or []:
        if not isinstance(item, dict) or set(item) != {"gif", "message"}:
            raise ValidationError("Each reminder needs exactly 'gif' and 'message'.")
        upsert_reminder(out["reminders"], item["gif"], item["message"])
    for phrase, action in (raw.get("phrases") or {}).items():
        key = phrase_key(phrase)
        if not key or key.startswith("/"):
            raise ValidationError("Phrases cannot be empty or start with '/'.")
        out["phrases"].setdefault(key, action_key(action))
    return out


def merge(profile, defaults, mode: str) -> dict:
    if mode not in MODES:
        raise ValidationError(f"mode must be one of {', '.join(MODES)}.")
    own, base = sanitize(profile), sanitize(defaults)
    if mode == "ignore":
        return own
    if mode == "override":
        base["default"] = base["default"] or own["default"]
        base["interval"] = base["interval"] or own["interval"]
        return base
    for item in base["reminders"]:
        upsert_reminder(own["reminders"], item["gif"], item["message"])
    for phrase, action in base["phrases"].items():
        own["phrases"].setdefault(phrase, action)
    own["default"] = own["default"] or base["default"]
    own["interval"] = own["interval"] or base["interval"]
    return own