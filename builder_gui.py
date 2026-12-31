from __future__ import annotations
import functools
import os
import sys
from pathlib import Path
from PyQt6.QtCore import QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
    QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QMessageBox,
    QProgressBar, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
    QTabWidget, QVBoxLayout, QWidget,
)
import builder_credentials
import telegram_api
from packager import compile_profiles
from profile_store import SPRITE_SLOTS, ProfileStore
from security import action_key, redact, validate_bot_api, validate_user_id


def guarded(method):
    @functools.wraps(method)
    def wrapper(self, *_):
        try:
            method(self)
        except Exception as error:
            QMessageBox.warning(self, "petnotif", redact(f"{type(error).__name__}: {error}"))
    return wrapper


def button_row(layout, *buttons):
    row = QHBoxLayout()
    for text, slot in buttons:
        button = QPushButton(text)
        button.clicked.connect(slot)
        row.addWidget(button)
    layout.addLayout(row)


def make_table(*headers):
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


def fill_table(table, rows):
    table.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, value in enumerate(row):
            table.setItem(r, c, QTableWidgetItem(value))


def table_rows(table):
    # Moving focus commits a cell that is still being edited.
    table.setFocus()
    rows = []
    for r in range(table.rowCount()):
        row = [table.item(r, c).text().strip() if table.item(r, c) else ""
               for c in range(table.columnCount())]
        if any(row):
            rows.append(row)
    return rows


class Worker(QThread):
    status = pyqtSignal(str)
    progress = pyqtSignal(int, int)
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.job = job

    def run(self):
        try:
            self.succeeded.emit(self.job(self))
        except Exception as error:
            self.failed.emit(redact(f"{type(error).__name__}: {error}"))


class ContentEditor(QWidget):
    def __init__(self, store, owner=None, parent=None):
        super().__init__(parent)
        self.store, self.owner = store, owner
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)

        def page(title):
            widget = QWidget()
            tabs.addTab(widget, title)
            return QVBoxLayout(widget)

        actions_page = page("Actions")
        self.action_list = QListWidget()
        actions_page.addWidget(self.action_list)
        button_row(actions_page, ("New action...", self.new_action),
                   ("Add GIFs to selected...", self.add_to_selected),
                   ("Delete action", self.delete_action))

        phrases_page = page("Phrases")
        self.phrases = make_table("Message", "Action")
        phrases_page.addWidget(self.phrases)
        button_row(phrases_page, ("Add row", lambda: self.phrases.insertRow(self.phrases.rowCount())),
                   ("Delete row", lambda: self.phrases.removeRow(self.phrases.currentRow())))

        messages_page = page("Automated messages")
        self.reminders = make_table("Action", "Message")
        messages_page.addWidget(self.reminders)
        button_row(messages_page, ("Add row", lambda: self.reminders.insertRow(self.reminders.rowCount())),
                   ("Delete row", lambda: self.reminders.removeRow(self.reminders.currentRow())))

        general = page("General && sprites")
        general.addWidget(QLabel("Default action:"))
        self.default = QComboBox()
        self.default.setEditable(True)
        general.addWidget(self.default)
        self.custom_interval = QCheckBox("Set random interval (seconds: low, high)")
        general.addWidget(self.custom_interval)
        interval_row = QHBoxLayout()
        self.low, self.high = QSpinBox(), QSpinBox()
        for spin in (self.low, self.high):
            spin.setRange(5, 86400)
            interval_row.addWidget(spin)
        general.addLayout(interval_row)
        self.sprite_label = QLabel()
        self.sprite_label.setWordWrap(True)
        general.addWidget(self.sprite_label)
        button_row(general, *[(f"Set {slot}...", functools.partial(self.pick_sprite, slot))
                              for slot in SPRITE_SLOTS])
        button_row(general, ("Import animation pack folder...", self.import_pack),
                   ("Clear sprites", self.clear_sprites))
        general.addStretch()
        self.reload_media()
        self.reload_automations()

    def reload_media(self):
        current = self.default.currentText()
        gifs = self.store.gifs(self.owner)
        self.action_list.clear()
        self.action_list.addItems([f"{name} ({len(files)})" for name, files in gifs.items()])
        self.default.clear()
        self.default.addItems(["", *gifs])
        self.default.setCurrentText(current)
        names = ", ".join(self.store.sprites(self.owner)) or "none (placeholder)"
        self.sprite_label.setText(f"Sprites: {names}")

    def reload_automations(self):
        data = self.store.automations(self.owner)
        fill_table(self.phrases, list(data["phrases"].items()))
        fill_table(self.reminders, [(r["gif"], r["message"]) for r in data["reminders"]])
        self.default.setCurrentText(data["default"] or "")
        low, high = data["interval"] or [1800, 3600]
        self.custom_interval.setChecked(data["interval"] is not None)
        self.low.setValue(low)
        self.high.setValue(high)

    def save(self):
        interval = [self.low.value(), self.high.value()] if self.custom_interval.isChecked() else None
        self.store.set_automations(self.owner, {
            "default": self.default.currentText().strip() or None,
            "interval": interval,
            "reminders": [{"gif": a, "message": m} for a, m in table_rows(self.reminders)],
            "phrases": dict(table_rows(self.phrases)),
        })
        self.reload_automations()

    def _selected_action(self):
        item = self.action_list.currentItem()
        return item.text().rsplit(" (", 1)[0] if item else None

    def _import_gifs(self, action):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose GIFs", "", "GIF files (*.gif)")
        for path in paths:
            self.store.add_gif(self.owner, action, path)
        self.reload_media()

    @guarded
    def new_action(self):
        name, ok = QInputDialog.getText(self, "New action", "Action name:")
        if ok:
            self._import_gifs(action_key(name))

    @guarded
    def add_to_selected(self):
        action = self._selected_action()
        if action:
            self._import_gifs(action)

    @guarded
    def delete_action(self):
        action = self._selected_action()
        if action and QMessageBox.question(self, "Delete", f"Delete '{action}' and its GIFs?") \
                == QMessageBox.StandardButton.Yes:
            self.store.remove_action(self.owner, action)
            self.reload_media()

    def pick_sprite(self, slot, *_):
        path, _ = QFileDialog.getOpenFileName(self, f"Choose {slot}", "", "PNG files (*.png)")
        if not path:
            return
        try:
            self.store.set_sprite(self.owner, slot, path)
            self.reload_media()
        except Exception as error:
            QMessageBox.warning(self, "petnotif", redact(str(error)))

    @guarded
    def import_pack(self):
        folder = QFileDialog.getExistingDirectory(self, "Folder containing manifest.json")
        if folder:
            self.store.import_sprite_pack(self.owner, folder)
            self.reload_media()

    @guarded
    def clear_sprites(self):
        self.store.clear_sprites(self.owner)
        self.reload_media()


class ProfileDialog(QDialog):
    def __init__(self, store, name, parent=None):
        super().__init__(parent)
        self.store, self.name = store, name
        self.setWindowTitle(f"Profile: {name}")
        self.resize(640, 480)
        layout = QVBoxLayout(self)
        self.ignore = QCheckBox("Ignore Global (skip when applying Global defaults)")
        self.ignore.setChecked(store.get_profile(name)["ignore_global"])
        layout.addWidget(self.ignore)
        self.editor = ContentEditor(store, name)
        layout.addWidget(self.editor)
        button_row(layout, ("Save && Close", self.save), ("Cancel", self.reject))

    @guarded
    def save(self):
        self.editor.save()
        self.store.set_ignore_global(self.name, self.ignore.isChecked())
        self.accept()


class BuilderWindow(QWidget):
    def __init__(self, data_dir):
        super().__init__()
        self.store = ProfileStore(Path(data_dir))
        self.output = Path(data_dir) / "bundles"
        self.worker = None
        self.setWindowTitle("petnotif Setup & Bundle Builder")
        self.resize(720, 600)
        layout = QVBoxLayout(self)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        self._build_telegram_tab()
        self._build_global_tab()
        self._build_profiles_tab()
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._load_credentials()

    def _page(self, title):
        widget = QWidget()
        self.tabs.addTab(widget, title)
        return QVBoxLayout(widget)

    def _build_telegram_tab(self):
        layout = self._page("1. Telegram")
        layout.addWidget(QLabel("Bot token from @BotFather:"))
        self.token = QLineEdit()
        self.token.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(self.token)
        button_row(layout, ("Verify Bot", self.verify))
        layout.addWidget(QLabel("Your user ID. Message the bot first, then Detect, or type it. "
                                "Close any running pet that uses this bot."))
        self.user_id = QLineEdit()
        layout.addWidget(self.user_id)
        button_row(layout, ("Detect User ID", self.detect), ("Save credentials", self.save_credentials))
        layout.addStretch()

    def _build_global_tab(self):
        layout = self._page("2. Global defaults")
        self.global_editor = ContentEditor(self.store)
        layout.addWidget(self.global_editor)
        button_row(layout, ("Save Global", self.save_global), ("Apply Global", self.apply_global))

    def _build_profiles_tab(self):
        layout = self._page("3. Profiles && compile")
        self.profiles = QListWidget()
        self.profiles.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.profiles.itemDoubleClicked.connect(self.edit_profile)
        layout.addWidget(self.profiles)
        button_row(layout, ("New...", self.new_profile), ("Edit...", self.edit_profile),
                   ("Delete", self.delete_profiles))
        self.shared = QCheckBox("Recipients share this bot")
        self.shared.setChecked(True)
        layout.addWidget(self.shared)
        button_row(layout, ("Compile Selected", self.compile_selected),
                   ("Compile All", self.compile_all), ("Open Output Folder", self.open_output))
        self._reload_profiles()

    def _reload_profiles(self):
        self.profiles.clear()
        self.profiles.addItems(self.store.profile_names())

    def _run(self, job, on_success):
        if self.worker is not None:
            return
        self.worker = Worker(job, self)
        self.worker.status.connect(self.status.setText)
        self.worker.progress.connect(self._on_progress)
        self.worker.succeeded.connect(on_success)
        self.worker.failed.connect(self._on_failed)
        self.worker.finished.connect(self._on_finished)
        self.tabs.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker.start()

    def _on_progress(self, done, total):
        self.progress.setRange(0, total)
        self.progress.setValue(done)

    def _on_failed(self, message):
        self.status.setText(message)
        QMessageBox.warning(self, "petnotif", message)

    def _on_finished(self):
        self.worker.deleteLater()
        self.worker = None
        self.tabs.setEnabled(True)
        self.progress.hide()

    def closeEvent(self, event):
        if self.worker is not None:
            self.status.setText("Please wait for the current task to finish.")
            event.ignore()
        else:
            event.accept()

    @guarded
    def _load_credentials(self):
        saved = builder_credentials.load_credentials()
        if saved:
            self.token.setText(saved[0])
            self.user_id.setText(str(saved[1]))

    @guarded
    def verify(self):
        token = validate_bot_api(self.token.text())
        self._run(lambda w: telegram_api.get_me(token),
                  lambda me: self.status.setText(f"Bot verified: @{me.get('username', '?')}"))

    @guarded
    def detect(self):
        token = validate_bot_api(self.token.text())
        self._run(lambda w: telegram_api.discover_user_ids(token), self._on_users)

    def _on_users(self, found):
        if not found:
            self.status.setText("No private messages found. Send your bot a message and retry.")
            return
        choices = [f"{uid}  {name}" for uid, name in found.items()]
        choice, ok = QInputDialog.getItem(self, "Detect User ID", "Which one is you?", choices, 0, False)
        if ok:
            self.user_id.setText(choice.split()[0])

    @guarded
    def save_credentials(self):
        builder_credentials.save_credentials(self.token.text(), self.user_id.text())
        self.status.setText("Credentials saved.")

    @guarded
    def save_global(self):
        self.global_editor.save()
        self.status.setText("Global defaults saved.")

    @guarded
    def apply_global(self):
        self.global_editor.save()
        if not self.store.profile_names():
            self.status.setText("Saved. There are no profiles to apply it to.")
            return
        box = QMessageBox(QMessageBox.Icon.Question, "Apply Global",
                          "How should existing profiles be updated?", parent=self)
        choices = {box.addButton(mode.title(), QMessageBox.ButtonRole.AcceptRole): mode
                   for mode in ("merge", "override", "ignore")}
        cancel = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setEscapeButton(cancel)
        box.exec()
        mode = choices.get(box.clickedButton())
        if mode:
            report = self.store.apply_global(mode)
            QMessageBox.information(self, "Apply Global",
                                    "\n".join(f"{n}: {r}" for n, r in report.items()))

    @guarded
    def new_profile(self):
        name, ok = QInputDialog.getText(self, "New profile", "target_username:")
        if not ok:
            return
        self.global_editor.save()
        buttons = QMessageBox.StandardButton
        answer = QMessageBox.question(self, "New profile", "Include current Global defaults?",
                                      buttons.Yes | buttons.No | buttons.Cancel, buttons.Yes)
        if answer == buttons.Cancel:
            return
        name = self.store.create_profile(name.strip(), include_global=answer == buttons.Yes)
        self._reload_profiles()
        ProfileDialog(self.store, name, self).exec()

    @guarded
    def edit_profile(self):
        item = self.profiles.currentItem()
        if item:
            ProfileDialog(self.store, item.text(), self).exec()

    @guarded
    def delete_profiles(self):
        names = [item.text() for item in self.profiles.selectedItems()]
        if names and QMessageBox.question(self, "Delete", f"Delete {', '.join(names)}?") \
                == QMessageBox.StandardButton.Yes:
            for name in names:
                self.store.delete_profile(name)
            self._reload_profiles()

    @guarded
    def compile_selected(self):
        names = [item.text() for item in self.profiles.selectedItems()]
        if names:
            self._compile(names)
        else:
            self.status.setText("Select at least one profile.")

    @guarded
    def compile_all(self):
        if self.store.profile_names():
            self._compile(None)
        else:
            self.status.setText("Create a profile first.")

    def _compile(self, names):
        token = validate_bot_api(self.token.text())
        user_id = validate_user_id(self.user_id.text())
        shared = self.shared.isChecked()
        exe = sys.executable if getattr(sys, "frozen", False) else None

        def job(worker):
            return compile_profiles(
                names, store=self.store, bot_api=token, user_id=user_id, exe_path=exe,
                output_dir=self.output, shared_bot=shared,
                on_status=worker.status.emit, on_progress=worker.progress.emit)

        self._run(job, self._on_compiled)

    def _on_compiled(self, results):
        lines = []
        for r in results:
            lines.append(f"{r.target_username}: {'OK' if r.ok else r.error}")
            lines.extend(f"  warning: {w}" for w in r.warnings)
        self.status.setText(f"Built {sum(r.ok for r in results)} of {len(results)} bundle(s).")
        QMessageBox.information(self, "Compile", "\n".join(lines))

    @guarded
    def open_output(self):
        os.makedirs(self.output, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output)))
