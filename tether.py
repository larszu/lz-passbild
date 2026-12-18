"""Serialized gPhoto2 controls and shared live portrait feedback."""
import os
import sys
import subprocess
import re
import shutil
import tempfile
from pathlib import Path

import cv2
from PIL import ImageQt
from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer, Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout,
    QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from photo import auto_crop, detect_faces, read_photo, review


def feedback(image, child=False):
    sample = image.copy()
    sample.thumbnail((720, 720))
    faces = detect_faces(sample)
    if len(faces) != 1:
        return "Kein Gesicht erkannt" if not faces else "Mehrere Gesichter im Bild"
    crop = auto_crop(sample.size, faces[0], child)
    warnings = [message for name, message, flag in review(sample, crop, faces, child)
                if flag and name in ("Ausleuchtung", "Hintergrund", "Kopfhaltung", "Kopfgröße und Position")]
    return " · ".join(warnings) or "Ein Gesicht · Hintergrund und Licht wirken gleichmäßig"


def camera_dir():
    base = Path(sys.executable).parent
    if sys.platform == "darwin":
        base = base.parent / "Resources"
    return base / "camera"


def executable():
    if getattr(sys, "frozen", False):
        name = "gphoto2.exe" if os.name == "nt" else "gphoto2"
        return shutil.which(str(camera_dir() / name))
    for path in (os.getenv("GPHOTO2_BIN"), "gphoto2", "/opt/homebrew/bin/gphoto2", "/usr/local/bin/gphoto2"):
        if path and shutil.which(path):
            return shutil.which(path)
    return None


def camera_environment():
    env = dict(os.environ, LC_ALL="C")
    env.pop("DYLD_LIBRARY_PATH", None)
    env.pop("LD_LIBRARY_PATH", None)
    if getattr(sys, "frozen", False):
        root = camera_dir()
        env.update(CAMLIBS=str(root / "cams"), IOLIBS=str(root / "ports"))
        if sys.platform.startswith("linux"):
            env["LD_LIBRARY_PATH"] = str(root)
        if os.name == "nt":
            env["PATH"] = str(root) + os.pathsep + str(Path(env["SystemRoot"]) / "System32")
    return env


def test_runtime():
    env = camera_environment()
    env["PATH"] = str(camera_dir())
    for flag, expected in [("--list-cameras", b"Canon"), ("--list-ports", b"ptpip:")]:
        result = subprocess.check_output([executable(), flag], env=env, timeout=40)
        if expected not in result:
            raise RuntimeError(f"gPhoto2 driver test failed: {flag}")


def devices(output):
    return re.findall(r"^(.+?)\s+((?:usb|ptpip|serial|ip):\S+)\s*$", output, re.M)


def settings(output):
    items = {}
    for block in re.split(r"(?m)^(?=/)", output):
        if not block.startswith("/"):
            continue
        key = block.splitlines()[0].strip()
        fields = dict(re.findall(r"(?m)^(\w+):[ \t]*(.*)$", block))
        fields["options"] = re.findall(r"(?m)^Choice: (\d+) (.+)$", block)
        items[key] = fields
    return items


class Tether(QDialog):
    def __init__(self, parent, child=False):
        super().__init__(parent)
        self.setWindowTitle("gPhoto2 · Studio")
        self.child = child
        self.result_data = None
        self.temp = tempfile.TemporaryDirectory()
        self.process = QProcess(self)
        env = QProcessEnvironment()
        for key, value in camera_environment().items():
            env.insert(key, value)
        self.process.setProcessEnvironment(env)
        self.process.setWorkingDirectory(self.temp.name)
        self.process.finished.connect(self.complete)
        self.process.errorOccurred.connect(self.error)
        self.timeout = QTimer(self, singleShot=True)
        self.timeout.timeout.connect(self.process.kill)
        self.poll = QTimer(self, singleShot=True)
        self.poll.timeout.connect(self.preview)
        self.active = None
        self.config = {}
        layout = QVBoxLayout(self)
        self.controls = QWidget()
        buttons = QHBoxLayout(self.controls)
        layout.addWidget(self.controls)
        self.camera = QComboBox()
        self.camera.setMinimumWidth(220)
        self.camera.currentIndexChanged.connect(self.changed)
        buttons.addWidget(self.camera)
        self.button(buttons, "Suchen", self.search)
        self.button(buttons, "Kamerainfo", lambda: self.run("info", "--summary"))
        self.button(buttons, "Einstellungen laden", lambda: self.run("config", "--list-all-config"))
        self.view = QLabel("Kamera wählen und Vorschau starten")
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view.setFixedSize(680, 370)
        layout.addWidget(self.view)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setMaximumWidth(680)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.panel = QWidget()
        row = QHBoxLayout(self.panel)
        layout.addWidget(self.panel)
        self.setting = QComboBox()
        self.setting.setFixedWidth(240)
        self.setting.currentIndexChanged.connect(self.populate)
        row.addWidget(self.setting)
        self.options = QComboBox()
        self.number = QDoubleSpinBox()
        self.number.setDecimals(6)
        self.text = QLineEdit()
        for widget in (self.options, self.number, self.text):
            row.addWidget(widget, 1)
        self.apply = self.button(row, "Übernehmen", self.write)
        self.populate()
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.live = QCheckBox("Live-Vorschau")
        self.live.toggled.connect(self.toggle)
        actions.addWidget(self.live)
        self.focus = self.button(actions, "Autofokus", self.autofocus)
        self.focus.setEnabled(False)
        self.button(actions, "Am Gehäuse auslösen (10 s)", lambda: self.capture(True))
        self.button(actions, "Aufnehmen", lambda: self.capture(False))
        self.cancel = self.button(actions, "Abbrechen", self.reject)
        self.search()

    def button(self, row, name, callback):
        button = QPushButton(name)
        button.clicked.connect(callback)
        row.addWidget(button)
        return button

    def changed(self):
        self.live.setChecked(False)
        self.config.clear()
        self.setting.clear()
        self.focus.setEnabled(False)
        self.view.setText("Vorschau starten oder direkt aufnehmen")

    def search(self):
        self.camera.clear()
        self.run("search", "--auto-detect")

    def toggle(self, enabled):
        if enabled:
            self.preview()
        else:
            self.poll.stop()

    def preview(self):
        if self.live.isChecked():
            self.run("preview", "--capture-preview", "--filename=preview.jpg", "--force-overwrite")

    def capture(self, manual):
        self.live.setChecked(False)
        if self.active == "preview":
            self.queued = manual
            return
        if self.active:
            return
        for stale in Path(self.temp.name).glob("shot-*"):
            stale.unlink()
        command = "--wait-event-and-download=10s" if manual else "--capture-image-and-download"
        self.run("capture", "--keep", "--filename=shot-%n.%C", command)

    def run(self, action, *args):
        if self.active:
            return
        binary = executable()
        if not binary:
            self.note.setText("gphoto2 fehlt. Programm installieren oder GPHOTO2_BIN setzen.")
            self.live.setChecked(False)
            return
        port = self.camera.currentData()
        if action != "search" and not port:
            self.note.setText("Keine Kamera gewählt. USB-Verbindung prüfen und erneut suchen.")
            self.live.setChecked(False)
            return
        self.poll.stop()
        self.active = action
        self.controls.setEnabled(False)
        self.panel.setEnabled(False)
        for button in self.findChildren(QPushButton):
            if button.parent() is self and button not in (self.cancel, self.focus):
                button.setEnabled(action == "preview")
        self.focus.setEnabled(False)
        if action != "preview":
            self.note.setText("Kamera wird angesprochen …")
        self.timeout.start(45000 if action == "capture" else 15000)
        prefix = ["--port", port] if port else []
        self.process.start(binary, prefix + list(args))

    def error(self, reason):
        if reason == QProcess.ProcessError.FailedToStart:
            self.complete(-1)

    def complete(self, status):
        action = self.active
        if not action:
            return
        self.active = None
        self.timeout.stop()
        self.controls.setEnabled(True)
        self.panel.setEnabled(True)
        for button in self.findChildren(QPushButton):
            if button.parent() is self:
                button.setEnabled(True)
        out = bytes(self.process.readAllStandardOutput()).decode(errors="replace")
        err = bytes(self.process.readAllStandardError()).decode(errors="replace")
        try:
            if status or self.process.exitStatus() == QProcess.ExitStatus.CrashExit:
                raise ValueError(err[:300] or "Kamera antwortet nicht. USB-Zugriff und andere Foto-Apps prüfen.")
            self.consume(action, out)
        except (ValueError, OSError, cv2.error, IndexError) as error:
            self.live.setChecked(False)
            self.note.setText(str(error))
        if self.active:
            return
        self.focus.setEnabled(bool(self.focus_key()))
        if hasattr(self, "queued"):
            manual = self.queued
            del self.queued
            self.capture(manual)
        elif self.live.isChecked():
            self.poll.start(350)

    def consume(self, action, out):
        if action == "search":
            for model, port in devices(out):
                self.camera.addItem(f"{model} · {port}", port)
            self.note.setText("Kamera auswählen" if self.camera.count() else "Keine Kamera gefunden")
        elif action == "config":
            previous = self.setting.currentData()
            self.config = settings(out)
            self.setting.clear()
            for key, fields in self.config.items():
                self.setting.addItem(fields.get("Label", key) + " · " + key.split("/")[-1], key)
            if previous in self.config:
                self.setting.setCurrentIndex(self.setting.findData(previous))
            self.note.setText(f"{len(self.config)} Kameraeinstellungen geladen")
        elif action == "write":
            self.run("config", "--list-all-config")
        elif action == "preview":
            path = Path(self.temp.name) / "preview.jpg"
            image = read_photo(path)
            path.unlink()
            image.thumbnail((680, 370))
            self.view.setPixmap(QPixmap.fromImage(ImageQt.ImageQt(image)))
            self.note.setText(feedback(image, self.child))
        elif action == "capture":
            paths = sorted(Path(self.temp.name).glob("shot-*"))
            supported = [p for p in paths if p.suffix.lower() in (".jpg", ".jpeg", ".heif", ".heic", ".png", ".tif", ".tiff")]
            if not supported:
                raise ValueError("Kein lesbares Foto empfangen. JPEG oder RAW + JPEG wählen und erneut auslösen.")
            self.result_data = read_photo(supported[-1])
            self.accept()
        else:
            self.note.setText(out[:500] or "Fertig")

    def focus_key(self):
        return next((key for key, item in self.config.items()
                     if key.endswith(("/autofocus", "/autofocusdrive")) and item.get("Readonly") == "0"), None)

    def autofocus(self):
        key = self.focus_key()
        if key:
            self.run("focus", "--set-config", key + "=1", "--set-config", key + "=0")

    def populate(self):
        key = self.setting.currentData()
        item = self.config.get(key, {})
        value = item.get("Current", "")
        self.setting.setToolTip(key or "")
        kind = item.get("Type")
        choices = item.get("options", [])
        if kind == "TOGGLE":
            choices = [("0", "0"), ("1", "1")]
        self.options.clear()
        self.options.setVisible(bool(choices))
        self.number.setVisible(kind == "RANGE")
        self.text.setVisible(not choices and kind != "RANGE")
        self.text.setText(value)
        writable = item.get("Readonly") == "0" and bool(choices or kind == "RANGE")
        self.text.setReadOnly(True)
        self.apply.setEnabled(writable)
        for index, name in choices:
            self.options.addItem(name, index)
        self.options.setCurrentIndex(self.options.findText(value))
        if kind == "RANGE":
            self.number.setRange(float(item["Bottom"]), float(item["Top"]))
            self.number.setSingleStep(float(item.get("Step", 1)))
            self.number.setValue(float(value))

    def write(self):
        key = self.setting.currentData()
        if self.config[key]["Type"] == "RANGE":
            self.run("write", "--set-config-value", f"{key}={self.number.value():g}")
        elif self.options.currentIndex() >= 0:
            flag = "--set-config" if self.config[key]["Type"] == "TOGGLE" else "--set-config-index"
            self.run("write", flag, f"{key}={self.options.currentData()}")

    def done(self, result):
        self.active = None
        self.poll.stop()
        self.timeout.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1500)
        self.temp.cleanup()
        super().done(result)
