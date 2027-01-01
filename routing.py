from __future__ import annotations

from security import BROADCAST


def _is_me(token: str, target_username) -> bool:
    token = token.lstrip("@").casefold()
    return token == BROADCAST or (target_username is not None and token == target_username.casefold())


def route(text: str, target_username, shared_bot: bool):
    """Return the text with its address removed, or None if it is not for us."""
    text = text.strip()
    if text.startswith("/"):
        head, rest = (text.split(maxsplit=1) + [""])[:2]
        command = head.split("@", 1)[0].lower()
        address, remainder = (rest.split(maxsplit=1) + ["", ""])[:2]
        if address and _is_me(address, target_username):
            return f"{command} {remainder}".strip()
        return None if shared_bot else f"{command} {rest}".strip()
    if text.startswith("@"):
        address, remainder = (text.split(maxsplit=1) + [""])[:2]
        return remainder if remainder and _is_me(address, target_username) else None
    return None if shared_bot or not text else text


def route_caption(caption: str, target_username, shared_bot: bool):
    parts = caption.strip().split(maxsplit=1)
    if len(parts) == 2 and _is_me(parts[0], target_username):
        return parts[1]
    return None if shared_bot else caption.strip()


def _is_explicitly_only_me(token: str, target_username) -> bool:
    token = token.lstrip("@").casefold()
    return bool(target_username) and token != BROADCAST and token == target_username.casefold()


def is_exclusive_target(text: str, target_username) -> bool:
    """True only if text explicitly targets target_username alone (never @all)."""
    if not target_username:
        return False
    text = text.strip()
    if text.startswith("/"):
        _, rest = (text.split(maxsplit=1) + [""])[:2]
        address = rest.split(maxsplit=1)[0] if rest else ""
        return bool(address) and _is_explicitly_only_me(address, target_username)
    if text.startswith("@"):
        address, remainder = (text.split(maxsplit=1) + [""])[:2]
        return bool(remainder) and _is_explicitly_only_me(address, target_username)
    return False


def is_exclusive_caption(caption: str, target_username) -> bool:
    """True only if a document caption explicitly targets target_username alone."""
    parts = caption.strip().split(maxsplit=1)
    return len(parts) == 2 and _is_explicitly_only_me(parts[0], target_username)
