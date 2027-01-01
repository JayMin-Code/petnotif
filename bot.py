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
from routing import is_exclusive_caption, is_exclusive_target, route, route_caption

log = logging.getLogger("petnotif.bot")


class Bot(QThread):
    received = pyqtSignal(str)
    SHARED_POLL_SECONDS = 4.0

    def __init__(self, settings, state_path):
        super().__init__()
        self.settings = settings
        self.state_path = state_path
        # IDs, not a high-water mark: Telegram may restart IDs after a quiet week.
        seen, needs_baseline, baseline_date = self._load_state()
        self.seen = deque(seen, maxlen=500)
        self.needs_baseline = needs_baseline
        self.baseline_date = baseline_date
        self.offset = None
        self.next_shared_offset = None
        self._warned_saturated = False

    def _load_state(self):
        if not os.path.exists(self.state_path):
            return [], True, None
        try:
            with open(self.state_path, encoding="utf-8") as handle:
                data = json.load(handle)
            seen = [int(i) for i in data["seen"]]
            raw_date = data.get("baseline_date")
            baseline_date = (
                raw_date if isinstance(raw_date, int) and not isinstance(raw_date, bool) else None
            )
            return seen, False, baseline_date
        except (OSError, ValueError, KeyError, TypeError):
            return [], True, None

    def _save_state(self) -> None:
        temp = self.state_path + ".tmp"
        payload = {
            "initialized": True,
            "baseline_date": self.baseline_date,
            "seen": list(self.seen),
        }
        try:
            with open(temp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle)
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

    def _capture_baseline(self, shared: bool) -> None:
        updates = telegram_api.get_updates(
            self.settings.bot_api,
            offset=-100 if shared else -1,
            timeout=0,
            limit=100 if shared else 1,
        )
        dates = []
        for update in updates:
            update_id = update["update_id"]
            self.seen.append(update_id)
            if not shared:
                self.offset = update_id + 1
            msg_date = (update.get("message") or {}).get("date")
            if isinstance(msg_date, int) and not isinstance(msg_date, bool):
                dates.append(msg_date)
        self.baseline_date = max(dates) if dates else None
        self.needs_baseline = False
        self._save_state()

    def _is_exclusive(self, update) -> bool:
        message = update.get("message")
        if not message or not self._authorized(message):
            return False
        target = self.settings.target_username
        if message.get("document"):
            return is_exclusive_caption(message.get("caption", ""), target)
        return is_exclusive_target(message.get("text", ""), target)

    def _poll_once(self):
        shared = self.settings.shared_bot
        if self.needs_baseline:
            self._capture_baseline(shared)
            return
        if shared:
            offset = self.next_shared_offset if self.next_shared_offset is not None else -100
            self.next_shared_offset = None
        else:
            offset = self.offset
        updates = telegram_api.get_updates(
            self.settings.bot_api,
            offset=offset,
            timeout=0 if shared else 30,
            limit=100,
        )
        if shared and len(updates) >= 100 and not self._warned_saturated:
            log.warning(
                "Shared bot queue reached 100 pending updates; older unconfirmed updates may drop."
            )
            self._warned_saturated = True
        elif len(updates) < 100:
            self._warned_saturated = False
        changed = False
        prefix_safe_id = None
        prefix_open = shared
        for update in updates:
            update_id = update["update_id"]
            if not shared:
                self.offset = update_id + 1
            handled_ok = False
            if update_id not in self.seen:
                self.seen.append(update_id)
                changed = True
                msg_date = (update.get("message") or {}).get("date")
                if (
                    self.baseline_date is not None
                    and isinstance(msg_date, int)
                    and not isinstance(msg_date, bool)
                    and msg_date < self.baseline_date
                ):
                    handled_ok = True
                else:
                    try:
                        self._handle(update)
                        handled_ok = True
                    except Exception:
                        log.exception("Could not handle an update")
            else:
                handled_ok = True
            if prefix_open:
                if handled_ok and self._is_exclusive(update):
                    prefix_safe_id = update_id
                else:
                    prefix_open = False
        if shared and len(updates) >= 100 and prefix_safe_id is not None:
            self.next_shared_offset = prefix_safe_id + 1
        if changed:
            self._save_state()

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
