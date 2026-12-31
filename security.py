from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sys
import unicodedata
from dataclasses import dataclass, field
from logging.handlers import RotatingFileHandler
from typing import Optional

SCHEMA_VERSION = 1
BROADCAST = "all"
USERNAME_RE = re.compile(r"[a-zA-Z0-9_-]{1,32}")
ACTION_RE = re.compile(r"[a-z0-9_-]{1,32}")
BOT_API_RE = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{30,64}")
RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10)}
TOKEN_IN_TEXT = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{30,}")
USER_DIR_IN_TEXT = re.compile(r"(?i)([A-Z]:[\\/]+Users[\\/]+|/(?:home|Users)/)[^\\/\"'\r\n]+")
# Public by design: this is obfuscation plus tamper detection, not secrecy.
_APP_SECRET = b"petnotif/bundle-credentials/v1"


class ValidationError(ValueError):
    pass


class SettingsError(ValidationError):
    pass


@dataclass(frozen=True)
class Settings:
    bot_api: str = field(repr=False)
    user_id: int
    target_username: Optional[str]
    shared_bot: bool


def validate_username(name) -> str:
    # fullmatch: "$" with match() would accept a trailing newline.
    if not isinstance(name, str) or not USERNAME_RE.fullmatch(name):
        raise ValidationError("target_username must be 1-32 characters: letters, digits, _ or -.")
    if name.casefold() in RESERVED_NAMES | {BROADCAST}:
        raise ValidationError(f"target_username '{name}' is reserved.")
    return name


def action_key(name) -> str:
    key = "_".join(unicodedata.normalize("NFKC", str(name)).split()).casefold()
    if not ACTION_RE.fullmatch(key) or key in RESERVED_NAMES:
        raise ValidationError("Action names must be 1-32 characters: letters, digits, _ or -.")
    return key


def is_action(name) -> bool:
    try:
        return action_key(name) == str(name).casefold()
    except ValidationError:
        return False


def safe_stem(filename) -> str:
    stem = os.path.splitext(os.path.basename(str(filename)))[0]
    stem = re.sub(r"[^A-Za-z0-9_-]", "_", stem)[:40] or "gif"
    return f"_{stem}" if stem.casefold() in RESERVED_NAMES else stem


def validate_bot_api(value) -> str:
    token = str(value).strip()
    if not BOT_API_RE.fullmatch(token):
        raise ValidationError("The bot token is not in the expected format.")
    return token


def validate_user_id(value) -> int:
    text = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,19}", text) or int(text) <= 0:
        raise ValidationError("user_id must be a positive whole number.")
    return int(text)


def _keys(target_username: str):
    material = hashlib.pbkdf2_hmac(
        "sha256", _APP_SECRET, target_username.casefold().encode(), 100_000, dklen=64
    )
    return material[:32], material[32:]


def _xor(key: bytes, nonce: bytes, data: bytes) -> bytes:
    stream, counter = bytearray(), 0
    while len(stream) < len(data):
        stream += hmac.new(key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        counter += 1
    return bytes(a ^ b for a, b in zip(data, stream))


def seal_credentials(bot_api, user_id, target_username) -> str:
    target = validate_username(target_username)
    plain = json.dumps(
        {"bot_api": validate_bot_api(bot_api), "user_id": validate_user_id(user_id)}
    ).encode()
    encrypt_key, mac_key = _keys(target)
    nonce = secrets.token_bytes(16)
    body = nonce + _xor(encrypt_key, nonce, plain)
    tag = hmac.new(mac_key, body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(body + tag).decode("ascii")


def unseal_credentials(blob: str, target_username: str):
    damaged = SettingsError("Credentials are damaged or belong to another recipient.")
    try:
        raw = base64.urlsafe_b64decode(blob.encode("ascii"))
    except ValueError:
        raise damaged from None
    body, tag = raw[:-32], raw[-32:]
    encrypt_key, mac_key = _keys(target_username)
    if len(body) <= 16 or not hmac.compare_digest(tag, hmac.new(mac_key, body, hashlib.sha256).digest()):
        raise damaged
    data = json.loads(_xor(encrypt_key, body[:16], body[16:]))
    if not isinstance(data, dict) or set(data) != {"bot_api", "user_id"}:
        raise damaged
    return validate_bot_api(data["bot_api"]), validate_user_id(data["user_id"])


def parse_settings(data) -> Settings:
    if not isinstance(data, dict):
        raise SettingsError("settings.json must contain an object.")
    for token_key, user_key in (("token", "owner_id"), ("bot_api", "user_id")):
        if set(data) == {token_key, user_key}:
            return Settings(validate_bot_api(data[token_key]), validate_user_id(data[user_key]), None, False)
    base = {"schema_version", "target_username", "shared_bot"}
    if set(data) not in (base | {"credentials"}, base | {"bot_api", "user_id"}):
        raise SettingsError("settings.json has missing or unexpected keys.")
    if data["schema_version"] != SCHEMA_VERSION or not isinstance(data["shared_bot"], bool):
        raise SettingsError("settings.json has an unsupported version or value type.")
    target = validate_username(data["target_username"])
    if "credentials" in data:
        bot_api, user_id = unseal_credentials(str(data["credentials"]), target)
    else:
        bot_api, user_id = validate_bot_api(data["bot_api"]), validate_user_id(data["user_id"])
    return Settings(bot_api, user_id, target, data["shared_bot"])


def load_settings(path) -> Settings:
    try:
        with open(path, encoding="utf-8-sig") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        raise SettingsError("settings.json is missing or is not valid JSON.") from None
    try:
        return parse_settings(data)
    except SettingsError:
        raise
    except ValidationError as error:
        raise SettingsError(f"settings.json: {error}") from None


def redact(text, *known_secrets) -> str:
    text = str(text)
    for secret in known_secrets:
        if secret:
            text = text.replace(str(secret), "<redacted>")
    home = os.path.expanduser("~")
    if len(home) > 3:
        for variant in (home, home.replace("\\", "\\\\"), home.replace("\\", "/")):
            text = text.replace(variant, "~")
    text = TOKEN_IN_TEXT.sub("<bot_api>", text)
    return USER_DIR_IN_TEXT.sub(r"\1<user>", text)


class _RedactingFormatter(logging.Formatter):
    def format(self, record):
        return redact(super().format(record))


def configure_logging(log_path) -> None:
    try:
        handler = RotatingFileHandler(log_path, maxBytes=200_000, backupCount=1, encoding="utf-8")
    except OSError:
        handler = logging.NullHandler()
    handler.setFormatter(_RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    sys.excepthook = lambda *info: root.error("Unhandled error", exc_info=info)