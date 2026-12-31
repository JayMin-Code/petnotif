from __future__ import annotations

import keyring
from keyring.errors import PasswordDeleteError

from security import validate_bot_api, validate_user_id

SERVICE = "petnotif-builder"


def save_credentials(bot_api, user_id) -> None:
    token, user = validate_bot_api(bot_api), validate_user_id(user_id)
    keyring.set_password(SERVICE, "bot_api", token)
    keyring.set_password(SERVICE, "user_id", str(user))


def load_credentials():
    token = keyring.get_password(SERVICE, "bot_api")
    user = keyring.get_password(SERVICE, "user_id")
    if not token or not user:
        return None
    return validate_bot_api(token), validate_user_id(user)


def clear_credentials() -> None:
    for key in ("bot_api", "user_id"):
        try:
            keyring.delete_password(SERVICE, key)
        except PasswordDeleteError:
            pass