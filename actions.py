import io
import os
import random
import re
import shutil
import sys
import zipfile

import telegram_api
from automations import phrase_key as clean
from security import ValidationError, action_key, is_action, safe_stem

MAX_ZIP_ENTRIES = 100
MAX_UNZIPPED = 50 * 1024 * 1024

DATA_DIR = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__)))
GIF_DIR = os.path.join(DATA_DIR, "gifs")


def prepare():
    os.makedirs(GIF_DIR, exist_ok=True)
    for name in os.listdir(GIF_DIR):
        if name.lower().endswith(".gif"):
            try:
                action = action_key(name[:-4])
            except ValidationError:
                continue
            folder = os.path.join(GIF_DIR, action)
            os.makedirs(folder, exist_ok=True)
            os.replace(os.path.join(GIF_DIR, name), os.path.join(folder, name))


def files(action):
    if not is_action(action):
        return []
    folder = os.path.join(GIF_DIR, action)
    if not os.path.isdir(folder):
        return []
    return sorted(f for f in os.listdir(folder) if f.lower().endswith(".gif"))


def names():
    if not os.path.isdir(GIF_DIR):
        return []
    return sorted(a.casefold() for a in os.listdir(GIF_DIR) if files(a))


def pick_gif(action):
    if not files(action):
        available = names()
        if not available:
            return None
        action = available[0]
    return os.path.join(GIF_DIR, action, random.choice(files(action)))


def action_for(config, text):
    action = config.get("phrases", {}).get(clean(text)) or config.get("default") or "kiss"
    available = names()
    return action if action in available or not available else available[0]


def handle(config, text):
    """Return a reply for an action or phrase command, or None if it is not one."""
    command, _, rest = text.strip().partition(" ")
    rest = rest.strip()
    if command in ("/files", "/remove", "/default"):
        rest = rest.lower()
    phrases = config.setdefault("phrases", {})

    if command in ("/actions", "/gifs"):
        return ", ".join(f"{a} ({len(files(a))})" for a in names())
    if command == "/files":
        listing = "\n".join(f"{i}. {f}" for i, f in enumerate(files(rest), 1) if rest in names())
        return listing or "Use /files <action>. See /actions"
    if command == "/remove":
        action, _, number = rest.partition(" ")
        found = files(action) if action in names() else []
        if number == "all" and found:
            if len(names()) == 1:
                return "That is the only action, so I kept it."
            try:
                shutil.rmtree(os.path.join(GIF_DIR, action))
            except OSError:
                return "That action is in use. Try again after another one has shown."
            return f"Deleted {action}."
        if not (number.isdigit() and 0 < int(number) <= len(found)):
            return "Use /remove <action> <number>. See /files"
        if len(found) == 1 and len(names()) == 1:
            return "That is the last GIF, so I kept it."
        try:
            os.remove(os.path.join(GIF_DIR, action, found[int(number) - 1]))
        except OSError:
            return "That GIF is in use. Try again after another one has shown."
        return "Removed."
    if command == "/phrase":
        phrase, _, action = rest.rpartition("=")
        phrase, action = clean(phrase), "_".join(action.split()).casefold()
        if not phrase or phrase.startswith("/") or action not in names():
            return "Use /phrase love uuuu = <action>. See /actions"
        phrases[phrase] = action
        return f'"{phrase}" now uses {action}.'
    if command == "/unphrase":
        removed = phrases.pop(clean(rest), None)
        return "Removed." if removed else "No such phrase. See /phrases"
    if command == "/phrases":
        return "\n".join(f"{p} = {a}" for p, a in phrases.items()) or "No phrases yet."
    if command == "/default":
        if rest not in names():
            return "Use /default <action>. See /actions"
        config["default"] = rest
        return f"Other messages now use {rest}."
    if command == "/interval":
        if rest:
            found = [re.fullmatch(r"(\d+)([smh])", part) for part in rest.lower().split()]
            if len(found) != 2 or not all(found):
                return "Use /interval 10s 30s, or /interval 30m 1h"
            low, high = (int(m[1]) * {"s": 1, "m": 60, "h": 3600}[m[2]] for m in found)
            if not 5 <= low <= high <= 86400:
                return "Use at least 5s, at most 24h, smaller number first."
            config["interval"] = [low, high]
        low, high = config.get("interval", [1800, 3600])
        return f"Random visits every {low} to {high} seconds."
    return None


def receive(bot_api, document, action):
    try:
        action = action_key(action)
    except ValidationError:
        return "Add a caption with the action name, like flying_kiss"
    try:
        data = telegram_api.download_file(bot_api, document["file_id"])
        found = []
        if data.startswith(b"GIF8"):
            found.append((document.get("file_name", "new.gif"), data))
        elif zipfile.is_zipfile(io.BytesIO(data)):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                items = archive.infolist()
                if len(items) > MAX_ZIP_ENTRIES or sum(i.file_size for i in items) > MAX_UNZIPPED:
                    return "That zip is too large."
                for item in items:
                    content = archive.read(item)
                    if content.startswith(b"GIF8"):
                        found.append((item.filename, content))
        if not found:
            return "No real GIF in that. Telegram may have made it a video, so zip it first."
        folder = os.path.join(GIF_DIR, action)
        os.makedirs(folder, exist_ok=True)
        for name, content in found:
            stem = safe_stem(name)
            target, number = os.path.join(folder, stem + ".gif"), 2
            while os.path.exists(target):
                target, number = os.path.join(folder, f"{stem}_{number}.gif"), number + 1
            with open(target, "wb") as f:
                f.write(content)
        return f"Saved {len(found)} GIF(s) to {action}."
    except Exception as error:
        return f"Could not save it: {type(error).__name__}"
