"""
Desktop Pet: Nyanko-sensei
--------------------------
A desktop pet application built in PyQt6:
- Reminder / Quiet Mode preserves the original Nyanko-sensei images, tail wiggle,
  hanging drag pose, speech bubble, and tray behavior.
- Play Mode switches to the multi-frame 2D pixel-art Nyanko-sensei game character
  with screen-aware cursor chasing, jumping, multi-monitor crossing, and breaks.

License: MIT License
"""

from __future__ import annotations

import json
import os
import sys
import random
from datetime import datetime
from typing import Dict, List, Optional

from PyQt6.QtCore import QElapsedTimer, QPoint, QPropertyAnimation, QSize, Qt, QTimer
from PyQt6.QtGui import (
    QAction,
    QColor,
    QCursor,
    QGuiApplication,
    QIcon,
    QImageReader,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

import actions
from automations import upsert_reminder
from bot import Bot
from pet_engine import PlayModeEngine, ScreenBounds, find_screen_index
from security import SettingsError, configure_logging, load_settings
from version import __version__

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else BASE_DIR
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
SETTINGS_PATH = os.path.join(DATA_DIR, "settings.json")
STATE_PATH = os.path.join(DATA_DIR, "bot_state.json")
LOG_PATH = os.path.join(DATA_DIR, "petnotif.log")
SPRITES_DIR = os.path.join(DATA_DIR, "sprites")
MANIFEST_PATH = os.path.join(SPRITES_DIR, "manifest.json")
def load_sprite(name: str, size: int = 200) -> Optional[QPixmap]:
    pixmap = QPixmap(os.path.join(SPRITES_DIR, name))
    if pixmap.isNull():
        return None
    return pixmap.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
def placeholder_pixmap(size: int = 200) -> QPixmap:
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 200, size / 200)
    painter.setPen(QPen(QColor("black"), 3))
    painter.setBrush(QColor("#dddddd"))
    painter.drawEllipse(30, 30, 140, 140)
    painter.setBrush(QColor("black"))
    painter.drawEllipse(72, 80, 12, 16)
    painter.drawEllipse(116, 80, 12, 16)
    painter.drawArc(75, 100, 50, 35, 200 * 16, 140 * 16)
    painter.end()
    return pixmap


class SpeechBubble(QWidget):
    """Comic-style speech bubble shown above Nyanko-sensei for reminders."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.label = QLabel(text, self)
        self.label.setStyleSheet(
            """
            QLabel {
                font-size: 16px;
                font-family: Comic Sans MS, Arial;
                font-weight: bold;
                color: black;
                background-color: transparent;
            }
            """
        )
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 30)
        layout.addWidget(self.label)

    def setText(self, text: str) -> None:
        # Only word-wrap exceptionally wide single-line strings so standard reminders match original layout
        self.label.setWordWrap(False)
        self.label.setText(text)
        self.label.adjustSize()
        if self.label.width() > 360:
            self.label.setWordWrap(True)
            self.label.setMaximumWidth(360)
            self.label.adjustSize()
        else:
            self.label.setMaximumWidth(16777215)
        self.adjustSize()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        painter.setBrush(QColor("white"))
        painter.setPen(QPen(QColor("black"), 2))

        rect = self.rect()
        bubble_rect = rect.adjusted(1, 1, -1, -20).toRectF()

        path = QPainterPath()
        path.addRoundedRect(bubble_rect, 15, 15)

        pointer_path = QPainterPath()
        center_x = rect.width() / 2.0
        bottom_y = bubble_rect.bottom()

        pointer_path.moveTo(center_x - 10, bottom_y)
        pointer_path.lineTo(center_x, bottom_y + 19)
        pointer_path.lineTo(center_x + 10, bottom_y)

        final_path = path.united(pointer_path)
        painter.drawPath(final_path)


class RemindersDialog(QDialog):
    """Modal table editor for adding, testing, deleting, and saving reminders."""

    def __init__(self, parent: DesktopPet) -> None:
        super().__init__(parent)
        self.parent_app = parent
        self.setWindowTitle("Manage Reminders")
        self.resize(500, 300)

        layout = QVBoxLayout(self)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Interval (mins)", "Message", "Test"])
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(2, 60)
        layout.addWidget(self.table)

        for reminder in self.parent_app.config.get("reminders", []):
            self.add_row(reminder["interval"], reminder["message"])

        form_layout = QHBoxLayout()
        self.spin_interval = QSpinBox()
        self.spin_interval.setRange(1, 10000)
        self.spin_interval.setValue(60)
        form_layout.addWidget(QLabel("Mins:"))
        form_layout.addWidget(self.spin_interval)

        self.edit_message = QLineEdit()
        self.edit_message.setPlaceholderText("Reminder message...")
        form_layout.addWidget(self.edit_message)

        btn_add = QPushButton("Add")
        btn_add.clicked.connect(self.on_add)
        form_layout.addWidget(btn_add)
        layout.addLayout(form_layout)

        action_layout = QHBoxLayout()
        btn_delete = QPushButton("Delete Selected")
        btn_delete.clicked.connect(self.on_delete)
        action_layout.addWidget(btn_delete)

        btn_save = QPushButton("Save & Apply")
        btn_save.clicked.connect(self.on_save)
        action_layout.addWidget(btn_save)
        layout.addLayout(action_layout)

    def add_row(self, interval: int, message: str) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)

        item_interval = QTableWidgetItem(str(interval))
        item_message = QTableWidgetItem(message)

        self.table.setItem(row, 0, item_interval)
        self.table.setItem(row, 1, item_message)

        btn_test = QPushButton("Test")
        btn_test.clicked.connect(lambda _, item=item_message: self.parent_app.show_message(item.text()))
        self.table.setCellWidget(row, 2, btn_test)

    def on_add(self) -> None:
        msg = self.edit_message.text().strip()
        if not msg:
            QMessageBox.warning(self, "Error", "Message cannot be empty!")
            return
        self.add_row(self.spin_interval.value(), msg)
        self.edit_message.clear()

    def on_delete(self) -> None:
        rows = {item.row() for item in self.table.selectedItems()}
        for row in sorted(rows, reverse=True):
            self.table.removeRow(row)

    def on_save(self) -> None:
        reminders = []
        for i in range(self.table.rowCount()):
            interval_item = self.table.item(i, 0)
            message_item = self.table.item(i, 1)
            raw_interval = interval_item.text().strip() if interval_item else ""
            msg = message_item.text().strip() if message_item else ""
            try:
                interval = int(raw_interval)
            except ValueError:
                QMessageBox.warning(self, "Invalid Interval", f"Row {i + 1}: '{raw_interval}' is not a valid integer.")
                return
            if interval < 1:
                QMessageBox.warning(self, "Invalid Interval", f"Row {i + 1}: interval must be at least 1 minute.")
                return
            if not msg:
                QMessageBox.warning(self, "Invalid Message", f"Row {i + 1}: message cannot be empty.")
                return
            reminders.append({"interval": interval, "message": msg})

        self.parent_app.config["reminders"] = reminders
        self.parent_app.save_config()
        self.parent_app.reload_settings()
        self.accept()


class SpriteBank:
    """Loads Play Mode pixel-art sprite sheets and caches right/left 200x200 pixmaps."""

    def __init__(self, target_size: int = 200) -> None:
        self.target_size = target_size
        self.base_frame_size = 200
        self.base_ground_y = 158
        self.animations: Dict[str, dict] = {}
        self.frames_right: Dict[str, List[QPixmap]] = {}
        self.frames_left: Dict[str, List[QPixmap]] = {}
        self.load()

    @property
    def ground_offset(self) -> int:
        return int(round(self.base_ground_y * (self.target_size / max(1, self.base_frame_size))))

    def load(self) -> None:
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8-sig") as f:
                manifest = json.load(f)
            self.base_frame_size = int(manifest.get("frame_height", 200))
            self.base_ground_y = int(manifest.get("ground_y", 158))
            self.animations = manifest.get("animations", {})
            self._rebuild_scaled_cache()
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            self.animations = {}
            self.frames_right.clear()
            self.frames_left.clear()

    def set_target_size(self, target_size: int) -> None:
        if target_size == self.target_size and self.frames_right:
            return
        self.target_size = target_size
        self._rebuild_scaled_cache()

    def _rebuild_scaled_cache(self) -> None:
        self.frames_right.clear()
        self.frames_left.clear()
        flip_x = QTransform().scale(-1, 1)

        for name, meta in self.animations.items():
            sheet_path = os.path.join(SPRITES_DIR, meta["sheet"])
            sheet = QPixmap(sheet_path)
            if sheet.isNull():
                continue
            fw = int(meta["frame_width"])
            fh = int(meta["frame_height"])
            count = int(meta["frames"])

            right_list: List[QPixmap] = []
            left_list: List[QPixmap] = []
            for idx in range(count):
                frame = sheet.copy(idx * fw, 0, fw, fh)
                if self.target_size != fh:
                    frame = frame.scaled(
                        self.target_size,
                        self.target_size,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.FastTransformation,
                    )
                right_list.append(frame)
                left_list.append(frame.transformed(flip_x, Qt.TransformationMode.FastTransformation))

            self.frames_right[name] = right_list
            self.frames_left[name] = left_list

    def get_frame(self, state: str, index: int, facing: int) -> Optional[QPixmap]:
        bank = self.frames_right if facing >= 0 else self.frames_left
        frames = bank.get(state) or bank.get("idle_blink")
        if not frames:
            return None
        return frames[index % len(frames)]

    def frame_count(self, state: str) -> int:
        meta = self.animations.get(state)
        return int(meta["frames"]) if meta else 1

    def fps(self, state: str) -> float:
        meta = self.animations.get(state)
        return float(meta.get("fps", 10)) if meta else 10.0


class DesktopPet(QWidget):
    """
    Nyanko-sensei Desktop Pet:
    - Reminder / Quiet Mode uses the original character artwork and features as-is.
    - Play Mode uses the multi-frame 2D pixel-art character with cursor chasing & screen awareness.
    """

    PET_SIZE = 200

    def __init__(self) -> None:
        super().__init__()
        self.active_timers: List[QTimer] = []
        self.load_config()

        self.pet_size = self.PET_SIZE

        self.play_mode: bool = bool(self.config.get("play_mode", False))
        self.quiet_mode: bool = bool(self.config.get("quiet_mode", True))
        if self.play_mode:
            self.quiet_mode = False

        self.reminder_x: int = int(self.config.get("x", 100))
        self.reminder_y: int = int(self.config.get("y", 100))

        self.sprites = SpriteBank(self.pet_size)
        self.engine = PlayModeEngine(self.pet_size, self.sprites.ground_offset)

        self._load_legacy_assets()
        self.movie = None
        self.builder = None
        self.leaving = False
        self.showing_reminder = False
        self.is_dismissed = False
        self.is_tail_up = False
        self.is_legacy_dragging = False
        self.drag_offset = QPoint()

        self.anim_state = "idle_blink"
        self.anim_frame_idx = 0
        self.anim_accum_ms = 0
        self.last_window_pos: Optional[QPoint] = None

        self.init_ui()
        self.init_timers()
        self._apply_mode_visibility(initial=True)
        self.current = None
        self.slide = QPropertyAnimation(self, b"pos")
        self.slide.setDuration(500)
        self.slide.finished.connect(self.after_slide)
        actions.prepare()
        self.bot = Bot(load_settings(SETTINGS_PATH), STATE_PATH)
        self.bot.received.connect(self.on_telegram)
        self.bot.start()
        QTimer.singleShot(1000, self.show_next)

    def _load_legacy_assets(self) -> None:
        def pick(name, fallback):
            pixmap = load_sprite(name)
            return fallback if pixmap is None else pixmap
        self.has_legacy_assets = True
        self.old_sitting_pixmap = pick("sitting.png", placeholder_pixmap())
        self.old_tail_wiggle_pixmap = pick("wiggle.png", self.old_sitting_pixmap)
        self.old_hanging_pixmap = pick("hanging.png", self.old_sitting_pixmap)

    def _is_using_old_reminder_char(self) -> bool:
        """Reminder character and non-play mode always use the original artwork."""
        return (not self.play_mode) or self.showing_reminder

    def load_config(self) -> None:
        self.config = {
            "x": 100,
            "y": 100,
            "play_mode": False,
            "quiet_mode": True,
            "reminders": [],
            "waiting": [],
        }
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        self.config.update(loaded)
            except Exception:
                pass
        self.config.pop("pet_size", None)

    def save_config(self) -> None:
        self.config["x"] = self.reminder_x
        self.config["y"] = self.reminder_y
        self.config["play_mode"] = self.play_mode
        self.config["quiet_mode"] = self.quiet_mode
        self.config.pop("pet_size", None)
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2)
        except Exception:
            pass

    def _get_screens(self) -> List[ScreenBounds]:
        qt_screens = QGuiApplication.screens()
        bounds: List[ScreenBounds] = []
        for idx, scr in enumerate(qt_screens):
            g = scr.geometry()
            ag = scr.availableGeometry()
            bounds.append(
                ScreenBounds(
                    index=idx,
                    x=g.x(),
                    y=g.y(),
                    width=g.width(),
                    height=g.height(),
                    avail_x=ag.x(),
                    avail_y=ag.y(),
                    avail_width=ag.width(),
                    avail_height=ag.height(),
                )
            )
        if not bounds:
            bounds.append(ScreenBounds(0, 0, 0, 1920, 1080, 0, 0, 1920, 1040))
        return bounds

    def init_ui(self) -> None:
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)

        self.cat_label = QLabel(self)
        self.cat_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if self.has_legacy_assets:
            self.cat_label.setPixmap(self.old_sitting_pixmap)

        self.message_label = SpeechBubble("", self)
        self.message_label.hide()

        self.cat_label.setGeometry(50, 100, 200, 200)
        self.resize(300, 320)
        self.move(self.reminder_x, self.reminder_y)

        icon = load_sprite("tray.png")
        self.tray_icon = QSystemTrayIcon(QIcon(self.old_sitting_pixmap if icon is None else icon), self)
        self.tray_icon.setToolTip("petnotif")
        self.build_tray_menu()
        self.tray_icon.show()

    def _populate_pet_menu(self, menu: QMenu) -> None:
        builder_action = QAction("Setup && Builder...", menu)
        builder_action.triggered.connect(self.open_builder)
        menu.addAction(builder_action)
        exit_action = QAction("Exit", menu)
        exit_action.triggered.connect(QApplication.instance().quit)
        menu.addAction(exit_action)
    def open_builder(self) -> None:
        try:
            if self.builder is None:
                from builder_gui import BuilderWindow
                self.builder = BuilderWindow(DATA_DIR)
            self.builder.show()
            self.builder.raise_()
            self.builder.activateWindow()
        except Exception as error:
            QMessageBox.warning(None, "petnotif", f"Could not open the builder: {error}")

    def build_tray_menu(self) -> None:
        if hasattr(self, "tray_menu"):
            self.tray_menu.clear()
        else:
            self.tray_menu = QMenu()
        self._populate_pet_menu(self.tray_menu)
        self.tray_icon.setContextMenu(self.tray_menu)

    def contextMenuEvent(self, event) -> None:
        menu = QMenu(self)
        self._populate_pet_menu(menu)
        menu.exec(event.globalPos())

    def init_timers(self) -> None:
        for t in self.active_timers:
            t.stop()
            t.deleteLater()
        self.active_timers.clear()

        self.random_timer = QTimer(self)
        self.random_timer.setSingleShot(True)
        self.random_timer.timeout.connect(self.random_visit)
        self.schedule()

        if not hasattr(self, "hide_timer"):
            self.hide_timer = QTimer(self)
            self.hide_timer.timeout.connect(self.hide_pet)
            self.hide_timer.setSingleShot(True)

        if not hasattr(self, "elapsed_timer"):
            self.elapsed_timer = QElapsedTimer()
            self.elapsed_timer.start()

        if not hasattr(self, "tick_timer"):
            self.tick_timer = QTimer(self)
            self.tick_timer.timeout.connect(self._on_tick)
            self.tick_timer.start(16)

    def reload_settings(self) -> None:
        self.init_timers()
        self.build_tray_menu()

    def _place_play_mode_on_primary_or_current(self) -> None:
        screens = self._get_screens()
        cursor_pos = QCursor.pos()
        scr_idx = find_screen_index(cursor_pos.x(), cursor_pos.y(), screens)
        scr = screens[scr_idx]
        self.engine.current_screen_idx = scr_idx
        self.engine.x = scr.avail_x + scr.avail_width * 0.5
        self.engine.y = scr.ground_y
        self.engine.vx = 0.0
        self.engine.vy = 0.0
        self.engine.grounded = True
        self.engine.reset_cycle()

    def _apply_mode_visibility(self, initial: bool = False) -> None:
        if self.play_mode and not self.showing_reminder:
            if initial:
                self._place_play_mode_on_primary_or_current()
            self.last_window_pos = None
            self._sync_play_geometry()
            self._render_play_frame()
            self.show()
        else:
            self.last_window_pos = None
            self._sync_legacy_geometry()
            if self.has_legacy_assets:
                self.cat_label.setPixmap(self.old_sitting_pixmap)
                self.is_tail_up = False
            if self.quiet_mode and not self.showing_reminder:
                self.hide()
            else:
                self.show()

    def toggle_play_mode(self, enabled: bool) -> None:
        self.play_mode = bool(enabled)
        if self.play_mode:
            self.quiet_mode = False
            self.showing_reminder = False
            self.is_dismissed = False
            self.message_label.hide()
            self.hide_timer.stop()
            self._place_play_mode_on_primary_or_current()
            self.anim_state = "idle_blink"
            self.anim_frame_idx = 0
            self.anim_accum_ms = 0
        else:
            if not self.showing_reminder and self.quiet_mode:
                self.hide()
        self.save_config()
        self.build_tray_menu()
        self._apply_mode_visibility(initial=False)

    def toggle_quiet_mode(self, enabled: bool) -> None:
        self.quiet_mode = bool(enabled)
        if self.quiet_mode:
            self.play_mode = False
        self.save_config()
        self.build_tray_menu()
        self._apply_mode_visibility(initial=False)

    def bring_pet_to_cursor_screen(self) -> None:
        if not self.play_mode:
            return
        screens = self._get_screens()
        cursor_pos = QCursor.pos()
        scr_idx = find_screen_index(cursor_pos.x(), cursor_pos.y(), screens)
        scr = screens[scr_idx]
        self.engine.current_screen_idx = scr_idx
        self.engine.x = min(
            max(float(cursor_pos.x()), scr.avail_x + self.engine.body_half_w),
            scr.avail_right - self.engine.body_half_w,
        )
        self.engine.y = scr.ground_y
        self.engine.vx = 0.0
        self.engine.vy = 0.0
        self.engine.grounded = True
        self.engine.reset_cycle()
        self.showing_reminder = False
        self.message_label.hide()
        self.show()
        self.last_window_pos = None
        self._sync_play_geometry()
        self._render_play_frame()

    def open_settings(self) -> None:
        dialog = RemindersDialog(self)
        dialog.exec()

    def show_message(self, message: dict, from_you: bool = False) -> None:
        self.current = (message, from_you)
        self.showing_reminder = True
        self.leaving = False
        path = actions.pick_gif(message.get("gif", ""))
        size = QImageReader(path).size() if path else QSize()
        if size.isValid():
            self.movie = QMovie(path)
            self.movie.setScaledSize(size.scaled(QSize(200, 200), Qt.AspectRatioMode.KeepAspectRatio))
            self.cat_label.setMovie(self.movie)
            self.movie.start()
        else:
            self.movie = None
            self.cat_label.setPixmap(self.old_sitting_pixmap)
        self.message_label.setText(message["message"])
        self.message_label.adjustSize()
        self.message_label.show()
        self._sync_legacy_geometry()
        screen = QGuiApplication.primaryScreen().availableGeometry()
        x = screen.right() - self.width() - 20
        self.hidden_pos = QPoint(x, screen.bottom())
        self.move(self.hidden_pos)
        self.show()
        self.slide.setStartValue(self.hidden_pos)
        self.slide.setEndValue(QPoint(x, screen.bottom() - self.height()))
        self.slide.start()

    def schedule(self) -> None:
        low, high = self.config.get("interval", [1800, 3600])
        self.random_timer.start(int(random.uniform(low, high) * 1000))
    def random_visit(self) -> None:
        if self.current is None and self.config["reminders"]:
            self.show_message(random.choice(self.config["reminders"]), from_you=False)

    def show_next(self) -> None:
        if self.current is None and self.config["waiting"]:
            self.show_message(self.config["waiting"][0], from_you=True)

    def dismiss(self) -> None:
        message, from_you = self.current
        if from_you:
            self.config["waiting"].pop(0)
            self.save_config()
            seen = datetime.now().strftime("%I:%M %p")
            self.bot.send(f"Read at {seen}: {message['message']}")
        self.leaving = True
        self.slide.setStartValue(self.pos())
        self.slide.setEndValue(self.hidden_pos)
        self.slide.start()

    def after_slide(self) -> None:
        if not self.leaving:
            return
        if self.movie is not None:
            self.movie.stop()
            self.cat_label.clear()
            self.movie.deleteLater()
            self.movie = None
        self.cat_label.setPixmap(self.old_sitting_pixmap)
        self.current = None
        self.hide_pet()
        self.schedule()
        QTimer.singleShot(2000, self.show_next)

    def on_telegram(self, text: str) -> None:
        reply = actions.handle(self.config, text)
        if reply:
            self.save_config()
            self.bot.send(reply[:4000])
            if text.startswith("/interval"):
                self.schedule()
            return
        command, _, rest = text.strip().partition(" ")
        gif, _, line = rest.strip().partition(" ")
        gif, line = gif.lower(), line.strip()
        gifs = actions.names()
        lines = self.config["reminders"]

        if command == "/gifs":
            self.bot.send(", ".join(gifs))
        elif command == "/list":
            listing = "\n".join(f"{i}. [{m['gif']}] {m['message']}" for i, m in enumerate(lines, 1))
            self.bot.send(listing[:4000] or "The list is empty.")
        elif command == "/delete" and rest.isdigit() and 0 < int(rest) <= len(lines):
            self.bot.send("Deleted: " + lines.pop(int(rest) - 1)["message"])
            self.save_config()
        elif command in ("/say", "/add") and gif in gifs and line:
            if command == "/add":
                result = upsert_reminder(lines, gif, line, replace=True)
                reply = {"added": "Added.", "updated": "Updated its action.",
                         "unchanged": "Already on the list."}[result]
            else:
                self.config["waiting"].append({"gif": gif, "message": line})
                reply = "Sent."
            self.save_config()
            self.bot.send(reply)
            self.show_next()
        elif command in ("/say", "/add") and not gifs:
            self.bot.send("No GIFs yet. Send a plain message, or upload a GIF captioned with an action name.")
        elif not command.startswith("/"):
            self.config["waiting"].append({"gif": actions.action_for(self.config, text), "message": text})
            self.save_config()
            self.show_next()
        else:
            self.bot.send("Use /say <gif> <message>, /add <gif> <message>, /list, /delete <number> or /gifs")

    def hide_pet(self) -> None:
        self.showing_reminder = False
        self.message_label.hide()
        if self.play_mode:
            self.is_dismissed = False
            self.last_window_pos = None
            self._sync_play_geometry()
            self._render_play_frame()
            self.show()
        elif self.quiet_mode:
            self.hide()
        else:
            self._sync_legacy_geometry()

    def _sync_legacy_geometry(self, position_near_play: bool = False) -> None:
        """Keep the exact original 300x320 reminder layout (expanding only if text is extra large)."""
        if self.message_label.isVisible() or self.showing_reminder:
            msg_width = self.message_label.width()
            msg_height = self.message_label.height()
            win_w = max(300, msg_width + 20)
            cat_x = (win_w - 200) // 2
            cat_y = max(100, msg_height + 10)
            win_h = cat_y + 220

            x_pos = max(0, cat_x + 100 - (msg_width // 2))
            y_pos = max(0, cat_y - msg_height - 10)
            self.message_label.move(x_pos, y_pos)
        else:
            win_w, win_h = 300, 320
            cat_x, cat_y = 50, 100

        if self.width() != win_w or self.height() != win_h:
            self.resize(win_w, win_h)
        self.cat_label.setGeometry(cat_x, cat_y, 200, 200)

        if position_near_play:
            screens = self._get_screens()
            scr = screens[find_screen_index(self.engine.x, self.engine.y, screens)]
            target_x = int(round(self.engine.x - win_w / 2.0))
            target_y = int(round(self.engine.y - (cat_y + 185)))
            target_x = min(max(target_x, scr.avail_x), max(scr.avail_x, scr.avail_right - win_w))
            target_y = min(max(target_y, scr.avail_y), max(scr.avail_y, scr.avail_bottom - win_h))
            self.move(target_x, target_y)
        else:
            self.move(self.reminder_x, self.reminder_y)

    def _sync_play_geometry(self) -> None:
        pet_wx, pet_wy = self.engine.get_window_top_left()
        if self.width() != self.pet_size or self.height() != self.pet_size:
            self.resize(self.pet_size, self.pet_size)
        if (
            self.cat_label.x() != 0
            or self.cat_label.y() != 0
            or self.cat_label.width() != self.pet_size
            or self.cat_label.height() != self.pet_size
        ):
            self.cat_label.setGeometry(0, 0, self.pet_size, self.pet_size)
        new_pos = QPoint(pet_wx, pet_wy)
        if self.last_window_pos != new_pos:
            self.move(new_pos)
            self.last_window_pos = new_pos

    def _render_play_frame(self) -> None:
        state = self.anim_state
        if state == "jump":
            idx = self.engine.jump_frame_index(self.sprites.frame_count("jump"))
        elif state == "stretch":
            idx = self.engine.stretch_frame_index(self.sprites.frame_count("stretch"))
        else:
            idx = self.anim_frame_idx

        pix = self.sprites.get_frame(state, idx, self.engine.facing)
        self.cat_label.setPixmap(self.old_sitting_pixmap if pix is None else pix)

    def animate_tail(self) -> None:
        """Original 500ms tail wiggle for the old reminder character."""
        if not self._is_using_old_reminder_char():
            return
        if self.is_legacy_dragging or self.is_dismissed:
            return
        if not self.isVisible():
            return
        if not self.has_legacy_assets:
            return

        if self.is_tail_up:
            self.cat_label.setPixmap(self.old_sitting_pixmap)
        else:
            self.cat_label.setPixmap(self.old_tail_wiggle_pixmap)
        self.is_tail_up = not self.is_tail_up

    def _on_tick(self) -> None:
        dt_ms = int(self.elapsed_timer.restart())
        if dt_ms <= 0:
            dt_ms = 16

        if not self.play_mode or self.showing_reminder or self.is_legacy_dragging:
            return

        screens = self._get_screens()
        cursor_pos = QCursor.pos()
        next_state = self.engine.step(dt_ms, float(cursor_pos.x()), float(cursor_pos.y()), screens, play_mode=True)

        if next_state != self.anim_state:
            self.anim_state = next_state
            self.anim_frame_idx = 0
            self.anim_accum_ms = 0
        else:
            fps = max(1.0, self.sprites.fps(self.anim_state))
            frame_dur_ms = 1000.0 / fps
            self.anim_accum_ms += dt_ms
            while self.anim_accum_ms >= frame_dur_ms:
                self.anim_accum_ms -= frame_dur_ms
                self.anim_frame_idx += 1

        self._sync_play_geometry()
        self._render_play_frame()

    def mousePressEvent(self, event) -> None:
        if self.showing_reminder:
            if not self.leaving:
                self.dismiss()
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            if self._is_using_old_reminder_char():
                self.is_legacy_dragging = True
                if self.has_legacy_assets:
                    self.cat_label.setPixmap(self.old_hanging_pixmap)
            else:
                self.engine.start_drag()
                self.anim_state = "hang"
                self.anim_frame_idx = 0
                self.anim_accum_ms = 0
                self._render_play_frame()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            new_win_pos = event.globalPosition().toPoint() - self.drag_offset
            if self.is_legacy_dragging:
                self.move(new_win_pos)
            elif self.engine.is_dragging:
                self.move(new_win_pos)
                self.last_window_pos = new_win_pos
                self.engine.set_window_top_left(new_win_pos.x(), new_win_pos.y())
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            if self.is_legacy_dragging:
                self.is_legacy_dragging = False
                if self.has_legacy_assets:
                    self.cat_label.setPixmap(self.old_sitting_pixmap)
                    self.is_tail_up = False
                if not self.play_mode:
                    self.reminder_x = self.x() + (self.cat_label.x() - 50)
                    self.reminder_y = self.y() + (self.cat_label.y() - 100)
                    self.save_config()
            elif self.engine.is_dragging:
                screens = self._get_screens()
                self.engine.end_drag(screens, play_mode=True)
                self.anim_state = self.engine.state
                self.anim_frame_idx = 0
                self.anim_accum_ms = 0
                self.last_window_pos = None
                self._sync_play_geometry()
                self._render_play_frame()
            event.accept()


if __name__ == "__main__":
    configure_logging(LOG_PATH)
    app = QApplication(sys.argv)
    app.setApplicationName("petnotif")
    app.setApplicationVersion(__version__)
    wizard = bool({"--builder", "--wizard"} & set(sys.argv[1:]))
    try:
        if wizard or not os.path.exists(SETTINGS_PATH):
            from builder_gui import BuilderWindow
            window = BuilderWindow(DATA_DIR)
            window.show()
        else:
            app.setQuitOnLastWindowClosed(False)
            pet = DesktopPet()
    except Exception as error:
        QMessageBox.critical(None, "petnotif", str(error))
        sys.exit(1)
    sys.exit(app.exec())
