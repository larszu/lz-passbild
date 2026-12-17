"""Private studio handoff. The key travels on paper, never in the store."""
import base64
import zxingcpp
import secrets
import sqlite3
import time
from datetime import datetime
from io import BytesIO
from pathlib import Path

import cv2
import numpy as np
import qrcode
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag
from PIL import Image, ImageQt
from PySide6.QtCore import Qt, QTimer, QStandardPaths
from PySide6.QtGui import QPixmap, QImage
from PySide6.QtWidgets import (QDialog, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QComboBox, QMessageBox, QFileDialog, QInputDialog, QCheckBox)
from reportlab.pdfgen.canvas import Canvas
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader

from tether import Tether, feedback
from photo import write_jpeg, read_photo, review

PREFIX = "LZ-STUDIO-1."
NOTICE = "Studiotest · Ungültig beim Bürgeramt"


def store():
    folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder / "studio.sqlite"


def database():
    db = sqlite3.connect(store())
    db.execute("CREATE TABLE IF NOT EXISTS photos (id TEXT PRIMARY KEY, expires INTEGER, data BLOB)")
    db.execute("DELETE FROM photos WHERE expires <= ?", (int(time.time()),))
    db.commit()
    return db


def issue(jpeg, days):
    key = secrets.token_bytes(32)
    photo_id = secrets.token_hex(16)
    expires = int(time.time()) + days * 86400
    nonce = secrets.token_bytes(12)
    header = f"{photo_id}.{expires}"
    packet = nonce + AESGCM(key).encrypt(nonce, jpeg, header.encode())
    code = PREFIX + header + "." + base64.urlsafe_b64encode(key).decode()
    return code, packet


def parse(code):
    if len(code) > 120 or not code.startswith(PREFIX):
        raise ValueError("Bitte einen LZ-Studiocode verwenden.")
    photo_id, expiry, encoded = code[len(PREFIX):].split(".")
    key = base64.b64decode(encoded, altchars=b"-_", validate=True)
    if len(key) != 32 or len(photo_id) != 32 or not expiry.isdecimal():
        raise ValueError("Ungültiger Studiocode.")
    bytes.fromhex(photo_id)
    return photo_id, int(expiry), key


def retrieve(code, packet):
    photo_id, expiry, key = parse(code)
    if expiry <= time.time():
        raise ValueError("Die Abruffrist ist abgelaufen.")
    if not 28 < len(packet) < 8_000_000:
        raise ValueError("Ungültiges Bildpaket.")
    return AESGCM(key).decrypt(packet[:12], packet[12:], f"{photo_id}.{expiry}".encode())


def decode(image):
    result = zxingcpp.read_barcode(image, formats=zxingcpp.BarcodeFormat.QRCode)
    return result.text if result else ""


def qr_image(code):
    return qrcode.make(code, box_size=8, border=4).get_image().convert("RGB")


def receipt(code, target):
    photo_id, expiry, _ = parse(code)
    pdf = Canvas(str(target), pagesize=(105 * mm, 148 * mm))
    pdf.setTitle("LZ Passbild · Studiotest")
    pdf.setFont("Helvetica-Bold", 15)
    pdf.drawCentredString(52.5 * mm, 132 * mm, "LZ Passbild")
    pdf.setFont("Helvetica-Bold", 11)
    pdf.drawCentredString(52.5 * mm, 122 * mm, NOTICE)
    pdf.drawImage(ImageReader(qr_image(code)), 20 * mm, 51 * mm, 65 * mm, 65 * mm)
    pdf.setFont("Helvetica", 10)
    pdf.drawCentredString(52.5 * mm, 43 * mm, "Auftrag " + photo_id[:10])
    deadline = datetime.fromtimestamp(expiry).strftime("%d.%m.%Y um %H:%M")
    pdf.drawCentredString(52.5 * mm, 36 * mm, "Abruf bis " + deadline)
    pdf.drawCentredString(52.5 * mm, 23 * mm, "Nur im Studio mit LZ Passbild einlösbar.")
    pdf.drawCentredString(52.5 * mm, 17 * mm, "Code vertraulich aufbewahren.")
    pdf.save()


def save_as(parent, name, data):
    path, _ = QFileDialog.getSaveFileName(parent, "Speichern", name, "Datei (*" + Path(name).suffix + ")")
    if path:
        from PySide6.QtCore import QSaveFile, QIODevice
        output = QSaveFile(path)
        if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(data) != len(data) or not output.commit():
            QMessageBox.warning(parent, "Speichern", output.errorString())


class Camera(QDialog):
    def __init__(self, parent, scan=False):
        super().__init__(parent)
        self.setWindowTitle("Studiocode scannen" if scan else "Studioaufnahme")
        self.result_data = None
        self.device = None
        self.frame = None
        self.scan = scan
        layout = QVBoxLayout(self)
        self.choice = QComboBox()
        self.choice.addItems([f"Kamera {n}" for n in range(1, 6)])
        layout.addWidget(self.choice)
        self.live = QLabel("Kamera wird geöffnet …")
        self.live.setFixedSize(640, 400)
        self.live.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.live)
        self.indicator = QLabel()
        self.indicator.setWordWrap(True)
        self.indicator.setMaximumWidth(640)
        layout.addWidget(self.indicator)
        self.next_check = 0
        self.take = QPushButton("Code lesen" if scan else "Aufnehmen")
        self.take.clicked.connect(self.capture)
        layout.addWidget(self.take)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.choice.currentIndexChanged.connect(self.start)
        self.finished.connect(self.stop)
        self.start(0)

    def stop(self):
        self.timer.stop()
        if self.device is not None:
            self.device.release()

    def start(self, index):
        self.stop()
        self.frame = None
        self.take.setEnabled(False)
        self.device = cv2.VideoCapture(index)
        if not self.device.isOpened():
            self.live.setText("Kamera nicht erreichbar. Zugriff prüfen oder andere Kamera wählen.")
            return
        self.device.set(cv2.CAP_PROP_FRAME_WIDTH, 1920)
        self.device.set(cv2.CAP_PROP_FRAME_HEIGHT, 1080)
        self.timer.start(50)

    def refresh(self):
        ok, frame = self.device.read()
        if not ok:
            self.take.setEnabled(False)
            self.live.setText("Kein Kamerabild")
            return
        if not self.scan and time.monotonic() >= self.next_check:
            try:
                sample = cv2.resize(frame, (640, max(1, round(640 * frame.shape[0] / frame.shape[1]))))
                image = Image.fromarray(cv2.cvtColor(sample, cv2.COLOR_BGR2RGB))
                self.indicator.setText(feedback(image, self.parent().parent().profile.currentIndex() == 1))
            except (cv2.error, ValueError, OSError):
                self.indicator.setText("Live-Prüfung nicht verfügbar")
            self.next_check = time.monotonic() + 0.6
        self.frame = frame
        self.take.setEnabled(True)
        height, width = frame.shape[:2]
        image = QImage(frame.data, width, height, frame.strides[0], QImage.Format.Format_BGR888)
        self.live.setPixmap(QPixmap.fromImage(image).scaled(self.live.size(), Qt.AspectRatioMode.KeepAspectRatio))

    def capture(self):
        if self.scan:
            self.result_data = decode(self.frame)
            if not self.result_data:
                QMessageBox.information(self, "Scan", "Code vollständig und scharf ins Bild halten.")
                return
        else:
            self.result_data = Image.fromarray(cv2.cvtColor(self.frame, cv2.COLOR_BGR2RGB))
        self.accept()


class Studio(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("LZ Passbild · Studio")
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(NOTICE))
        layout.addWidget(QLabel("Aufnahme"))
        self.button(layout, "USB-Kamera · gPhoto2", self.tether)
        self.button(layout, "Webcam öffnen", self.shoot)
        layout.addWidget(QLabel("Verschlüsselte Ablage auf diesem Rechner"))
        self.days = QComboBox()
        for days in (1, 7, 30):
            self.days.addItem(f"{days} Tag" if days == 1 else f"{days} Tage", days)
        layout.addWidget(self.days)
        self.confirm = QCheckBox("Aufnahme, Ausschnitt und Einwilligung geprüft")
        layout.addWidget(self.confirm)
        create = self.button(layout, "Studiocode erstellen", self.create)
        create.setEnabled(False)
        if parent.image is not None and len(parent.faces) == 1:
            self.confirm.toggled.connect(create.setEnabled)
        else:
            layout.addWidget(QLabel("Für die Ausgabe ein Foto mit genau einem Gesicht öffnen."))
        layout.addWidget(QLabel("Abruf und Nachdruck"))
        self.button(layout, "Code mit Kamera lesen", self.scan)
        self.button(layout, "QR-Bild öffnen", self.open_qr)
        self.button(layout, "Code vom Handscanner eingeben", self.enter)
        with database() as db:
            count = db.execute("SELECT COUNT(*) FROM photos").fetchone()[0]
        layout.addWidget(QLabel(f"{count} lokale Aufträge · Abgelaufene Einträge werden beim Öffnen entfernt."))

    def button(self, layout, title, action):
        button = QPushButton(title)
        layout.addWidget(button)
        button.clicked.connect(lambda: self.run(action))
        return button

    def run(self, action):
        try:
            action()
        except (InvalidTag, ValueError, OSError, sqlite3.Error, cv2.error, OverflowError):
            QMessageBox.warning(self, "Studio", "Vorgang fehlgeschlagen. Code, Frist, Bildpaket und Speicherort prüfen.")

    def tether(self):
        camera = Tether(self, self.parent().profile.currentIndex() == 1)
        if camera.exec():
            self.accept()
            self.parent().start_analysis(camera.result_data, Path.home() / "Kameraaufnahme.jpg")

    def shoot(self):
        camera = Camera(self)
        if camera.exec():
            self.accept()
            self.parent().start_analysis(camera.result_data, Path.home() / "Aufnahme.jpg")

    def create(self):
        window = self.parent()
        warnings = [name for name, _, flag in review(window.image, window.crop, window.faces,
                                                     window.profile.currentIndex() == 1) if flag]
        if warnings and QMessageBox.question(self, "Bildprüfung",
            "Auffällig: " + ", ".join(warnings) + ". Trotzdem für den Studiotest speichern?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        jpeg = BytesIO()
        write_jpeg(window.image, window.crop, jpeg)
        code, packet = issue(jpeg.getvalue(), self.days.currentData())
        photo_id, expiry, _ = parse(code)
        with database() as db:
            db.execute("INSERT INTO photos VALUES (?, ?, ?)", (photo_id, expiry, packet))
        self.show_ticket(code, packet, jpeg.getvalue(), True)
        self.accept()

    def scan(self):
        camera = Camera(self, True)
        if camera.exec():
            self.lookup(camera.result_data)

    def open_qr(self):
        path, _ = QFileDialog.getOpenFileName(self, "QR-Bild öffnen", "", "Bild (*.png *.jpg *.jpeg)")
        if path:
            image = read_photo(path)
            image.thumbnail((1800, 1800))
            self.lookup(decode(np.asarray(image.convert("L"))))

    def enter(self):
        code, ok = QInputDialog.getText(self, "Handscanner", "LZ-Studiocode")
        if ok:
            self.lookup(code.strip())

    def lookup(self, code):
        photo_id, expiry, _ = parse(code)
        if expiry <= time.time():
            raise ValueError()
        with database() as db:
            row = db.execute("SELECT data FROM photos WHERE id=?", (photo_id,)).fetchone()
        if row:
            packet = row[0]
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Externes Bildpaket öffnen", "", "Studio (*.lzphoto)")
            if not path:
                return
            with open(path, "rb") as source:
                packet = source.read(8_000_000)
        self.show_ticket(code, packet, retrieve(code, packet), bool(row))
        self.accept()

    def show_ticket(self, code, packet, jpeg, local):
        photo_id, expiry, _ = parse(code)
        ticket = QDialog(self)
        ticket.setWindowTitle(NOTICE)
        layout = QVBoxLayout(ticket)
        layout.addWidget(QLabel(NOTICE))
        layout.addWidget(QLabel("Abruf bis " + datetime.fromtimestamp(expiry).strftime("%d.%m.%Y %H:%M")))
        pictures = QHBoxLayout()
        layout.addLayout(pictures)
        qr = qr_image(code)
        for image, size in [(Image.open(BytesIO(jpeg)), 210), (qr, 260)]:
            view = QLabel()
            pixmap = QPixmap.fromImage(ImageQt.ImageQt(image))
            view.setPixmap(pixmap.scaledToHeight(size))
            pictures.addWidget(view)
        layout.addWidget(QLabel("Code jetzt sichern. Der Schlüssel steht nur im QR-Code."))
        pdf = BytesIO()
        receipt(code, pdf)
        png = BytesIO()
        qr.save(png, "PNG")
        for title, suffix, data in [
            ("A6-Beleg zum Drucken", ".pdf", pdf.getvalue()),
            ("QR als PNG", ".png", png.getvalue()),
            ("Verschlüsseltes Bildpaket", ".lzphoto", packet),
            ("Foto als JPG", ".jpg", jpeg)
        ]:
            self.button(layout, title, lambda ext=suffix, payload=data:
                        save_as(ticket, "Studio-" + photo_id[:10] + ext, payload))
        if local:
            def delete():
                if QMessageBox.question(ticket, "Auftrag löschen", "Lokale Kopie endgültig löschen?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
                    with database() as db:
                        db.execute("DELETE FROM photos WHERE id=?", (photo_id,))
                    ticket.accept()
            self.button(layout, "Lokale Kopie löschen", delete)
        ticket.exec()
