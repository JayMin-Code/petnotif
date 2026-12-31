from __future__ import annotations

import json
import logging
import os
import random
import threading
import time
from collections import deque

from PyQt6.QtCore import QThread, pyqtSignal

import actions
import telegram_api
from routing import route, route_caption

log = logging.getLogger("petnotif.bot")


class Bot(QThread):
    received = pyqtSignal(str)
    SHARED_POLL_SECONDS = 4.0

    def __init__(self, settings, state_path):
        super().__init__()
        self.settings = settings
        self.state_path = state_path
        # IDs, not a high-water mark: Telegram may restart IDs after a quiet week.
        self.seen = deque(self._load_seen(), maxlen=500)
        self.offset = None

    def _load_seen(self) -> list:
        try:
            with open(self.state_path, encoding="utf-8") as handle:
                return [int(i) for i in json.load(handle)["seen"]]
        except (OSError, ValueError, KeyError, TypeError):
            return []

    def _save_seen(self) -> None:
        temp = self.state_path + ".tmp"
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump({"seen": list(self.seen)}, handle)
            os.replace(temp, self.state_path)
        except OSError:
            log.exception("Could not save bot state")

    def send(self, text):
        if self.settings.target_username:
            text = f"[{self.settings.target_username}] {text}"

        def work():
            for _ in range(5):
                try:
                    telegram_api.send_message(self.settings.bot_api, self.settings.user_id, text)
                    return
                except telegram_api.TelegramError as error:
                    log.warning("%s", error)
                    time.sleep(error.retry_after or 10)

        threading.Thread(target=work, daemon=True).start()

    def run(self):
        while True:
            try:
                self._poll_once()
                if self.settings.shared_bot:
                    time.sleep(self.SHARED_POLL_SECONDS + random.random())
            except telegram_api.TelegramError as error:
                # 409 is normal when two shared clients poll at the same moment.
                collision = error.code == 409 and self.settings.shared_bot
                if not collision:
                    log.warning("%s", error)
                time.sleep(error.retry_after or (random.uniform(2, 8) if collision else 10))
            except Exception:
                log.exception("Polling error")
                time.sleep(10)

    def _poll_once(self):
        shared = self.settings.shared_bot
        updates = telegram_api.get_updates(
            self.settings.bot_api,
            offset=-100 if shared else self.offset,
            timeout=0 if shared else 30,
        )
        changed = False
        for update in updates:
            update_id = update["update_id"]
            self.offset = update_id + 1
            if update_id in self.seen:
                continue
            self.seen.append(update_id)
            changed = True
            try:
                self._handle(update)
            except Exception:
                log.exception("Could not handle an update")
        if changed:
            self._save_seen()

    def _authorized(self, message) -> bool:
        sender, chat = message.get("from") or {}, message.get("chat") or {}
        return (
            sender.get("id") == self.settings.user_id
            and chat.get("id") == self.settings.user_id
            and chat.get("type") == "private"
        )

    def _handle(self, update):
        message = update.get("message")
        if not message or not self._authorized(message):
            return
        target, shared = self.settings.target_username, self.settings.shared_bot
        document = message.get("document")
        if document:
            action = route_caption(message.get("caption", ""), target, shared)
            if action is not None:
                self.send(actions.receive(self.settings.bot_api, document, action))
            return
        command = route(message.get("text", ""), target, shared)
        if command:
            self.received.emit(command)