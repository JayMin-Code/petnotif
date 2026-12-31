from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request

from security import redact, validate_bot_api, validate_user_id

API_ROOT = "https://api.telegram.org"
MAX_DOWNLOAD = 20 * 1024 * 1024


class TelegramError(RuntimeError):
    def __init__(self, message, code=None, retry_after=None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def _request(url, data, timeout, bot_api, label, reader):
    # "from None" drops the chained exception, which carries the token URL.
    try:
        with urllib.request.urlopen(url, data, timeout=timeout) as reply:
            return reader(reply)
    except urllib.error.HTTPError as error:
        try:
            body = json.load(error)
        except (ValueError, OSError):
            body = {}
        raise TelegramError(
            redact(f"{label} failed: {error.code} {body.get('description', error.reason)}", bot_api),
            error.code,
            body.get("parameters", {}).get("retry_after"),
        ) from None
    except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
        raise TelegramError(redact(f"{label} failed: {type(error).__name__}: {error}", bot_api)) from None


def call(bot_api, method, params=None, timeout=40, on_status=None, on_progress=None):
    bot_api = validate_bot_api(bot_api)
    if on_status:
        on_status(f"Telegram: {method}")
    if on_progress:
        on_progress(0, 1)
    data = urllib.parse.urlencode(params or {}).encode()
    result = _request(
        f"{API_ROOT}/bot{bot_api}/{method}", data, timeout, bot_api, method,
        lambda reply: json.load(reply)["result"],
    )
    if on_progress:
        on_progress(1, 1)
    return result


def get_me(bot_api, **callbacks):
    return call(bot_api, "getMe", **callbacks)


def get_updates(bot_api, offset=None, timeout=30, **callbacks):
    params = {"timeout": timeout, "allowed_updates": json.dumps(["message"])}
    if offset is not None:
        params["offset"] = offset
    return call(bot_api, "getUpdates", params, timeout=timeout + 10, **callbacks)


def send_message(bot_api, chat_id, text, **callbacks):
    return call(bot_api, "sendMessage", {"chat_id": chat_id, "text": text[:4096]}, **callbacks)


def send_test(bot_api, user_id, **callbacks):
    return send_message(bot_api, validate_user_id(user_id), "petnotif test message", **callbacks)


def discover_user_ids(bot_api, **callbacks) -> dict:
    """{user_id: name} for recent private senders. Message the bot first."""
    found = {}
    for update in get_updates(bot_api, offset=-100, timeout=0, **callbacks):
        message = update.get("message") or {}
        sender = message.get("from")
        if sender and message.get("chat", {}).get("type") == "private":
            found[sender["id"]] = sender.get("username") or sender.get("first_name", "")
    return found


def download_file(bot_api, file_id, on_status=None, on_progress=None) -> bytes:
    info = call(bot_api, "getFile", {"file_id": file_id}, on_status=on_status)
    url = f"{API_ROOT}/file/bot{validate_bot_api(bot_api)}/{urllib.parse.quote(info['file_path'])}"

    def read(reply):
        total = int(reply.headers.get("Content-Length") or info.get("file_size") or 0)
        data = bytearray()
        while chunk := reply.read(65536):
            data += chunk
            if len(data) > MAX_DOWNLOAD:
                raise ValueError("file too large")
            if on_progress:
                on_progress(len(data), total)
        return bytes(data)

    return _request(url, None, 60, bot_api, "download", read)