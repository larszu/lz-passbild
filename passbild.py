"""LZ Passbild desktop application."""

import sys
import tempfile
from math import log
from pathlib import Path

from PIL import Image, ImageQt
from PySide6.QtCore import QPointF, QRectF, QRunnable, Qt, QThreadPool, QTimer, Signal, QObject
from PySide6.QtGui import (
    QAction, QColor, QIcon, QKeySequence, QPainter, QPainterPath, QPen, QPixmap
)
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QMainWindow, QMessageBox, QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget
)

from studio import Studio
from photo import (
    auto_crop, detect_faces, fit_crop, max_height, read_photo, render_crop, review, write_jpeg, write_sheet
)


STYLE = """
QMainWindow, QWidget#page { background: #10171d; color: #e8f0f3; }
QWidget { color: #e8f0f3; font-size: 13px; }
QLabel { background: transparent; }
QLabel#title { font-size: 28px; font-weight: 700; }
QLabel#section { font-size: 17px; font-weight: 650; }
QLabel#secondary { color: #a6bac5; }
QLabel#warning { color: #ffd18a; }
QLabel#positive { color: #90e0bf; }
QFrame#card, QScrollArea { background: #172229; border: 1px solid #293943; border-radius: 12px; }
QWidget#checkBody { background: #172229; }
QPushButton, QComboBox {
    background: #263640; border: 1px solid #3a515e; border-radius: 7px;
    min-height: 28px; padding: 4px 12px;
}
QPushButton:hover, QComboBox:hover { background: #304651; }
QPushButton:focus, QComboBox:focus, QCheckBox:focus { border: 1px solid #80d7c2; }
QPushButton#primary { background: #8de0c8; color: #102721; border-color: #8de0c8; font-weight: 700; }
QPushButton#primary:hover { background: #b0f4e0; }
QPushButton:disabled, QComboBox:disabled, QCheckBox:disabled, QPushButton#primary:disabled {
    color: #8a9ca5; background: #222c33; border-color: #2f3c45;
}
QComboBox QAbstractItemView { color: #e8f0f3; background: #263640; selection-background-color: #37594f; }
QSlider::groove:horizontal { height: 4px; background: #48606e; border-radius: 2px; }
QSlider::handle:horizontal { width: 14px; margin: -5px 0; background: #8de0c8; border-radius: 7px; }
"""


def label(text="", name="", wrap=False):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


class Canvas(QWidget):
    moved = Signal(float, float)
    zoomed = Signal(int)
    open_requested = Signal()

    def __init__(self):
        super().__init__()
        self.setMinimumSize(360, 300)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Fotoausschnitt. Pfeiltasten zum Verschieben, Mausrad zum Zoomen.")
        self.pixmap = QPixmap()
        self.source_size = None
        self.crop = None
        self.face = None
        self.guides = True
        self.drag_at = None
        self.scale = 1.0

    def set_photo(self, image):
        preview = image.copy()
        preview.thumbnail((1600, 1600))
        self.pixmap = QPixmap.fromImage(ImageQt.ImageQt(preview))
        self.source_size = image.size
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor("#293943"), 1))
        painter.setBrush(QColor("#0c1217"))
        painter.drawRoundedRect(area, 12, 12)
        if self.crop is None:
            painter.setPen(QColor("#a6bac5"))
            font = painter.font()
            font.setPointSize(15)
            painter.setFont(font)
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, "Foto hier ablegen oder doppelklicken")
            return

        frame = area.adjusted(20, 20, -20, -20)
        iw, ih = self.source_size
        self.scale = min(frame.width() / iw, frame.height() / ih)
        width, height = iw * self.scale, ih * self.scale
        rect = QRectF(frame.center().x() - width / 2, frame.center().y() - height / 2, width, height)
        painter.drawPixmap(rect, self.pixmap, QRectF(self.pixmap.rect()))
        crop = self.crop
        selection = QRectF(rect.x() + crop.x * self.scale, rect.y() + crop.y * self.scale,
                           crop.width * self.scale, crop.height * self.scale)
        outside = QPainterPath()
        outside.addRect(rect)
        outside.addRect(selection)
        painter.fillPath(outside, QColor(5, 11, 17, 165))
        painter.setPen(QPen(QColor("#8de0c8"), 2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(selection)

        if self.guides:
            painter.save()
            painter.setClipRect(selection)
            painter.setPen(QPen(QColor(241, 252, 249, 160), 1, Qt.PenStyle.DashLine))
            center = selection.center().x()
            painter.drawLine(QPointF(center, selection.top()), QPointF(center, selection.bottom()))
            if self.face:
                _, crown, chin = self.face.head
                eye = sum(point[1] for point in self.face.eyes) / 2
                for level in (crown, eye, chin):
                    y = rect.y() + level * self.scale
                    painter.drawLine(QPointF(selection.left(), y), QPointF(selection.right(), y))
            painter.restore()

    def mouseDoubleClickEvent(self, event):
        if self.crop is None:
            self.open_requested.emit()

    def mousePressEvent(self, event):
        if self.crop and event.button() == Qt.MouseButton.LeftButton:
            self.drag_at = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.drag_at is not None:
            delta = event.position() - self.drag_at
            self.drag_at = event.position()
            self.moved.emit(delta.x() / self.scale, delta.y() / self.scale)

    def mouseReleaseEvent(self, event):
        if self.drag_at is not None and event.button() == Qt.MouseButton.LeftButton:
            self.drag_at = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def wheelEvent(self, event):
        if self.crop:
            angle = event.angleDelta().y()
            if angle:
                self.zoomed.emit(1 if angle > 0 else -1)
            event.accept()

    def keyPressEvent(self, event):
        offsets = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
                   Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if self.crop and event.key() in offsets:
            x, y = offsets[event.key()]
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            self.moved.emit(x * step, y * step)
            event.accept()
        else:
            super().keyPressEvent(event)


class AnalysisSignals(QObject):
    done = Signal(object)
    failed = Signal(str)


class Analysis(QRunnable):
    def __init__(self, path_or_image):
        super().__init__()
        self.source = path_or_image
        self.signals = AnalysisSignals()

    def run(self):
        try:
            image = self.source if isinstance(self.source, Image.Image) else read_photo(self.source)
        except Exception as error:
            self.signals.failed.emit(str(error))
            return
        try:
            faces = detect_faces(image)
        except Exception:
            self.signals.done.emit((image, [], "Gesichtserkennung nicht verfügbar. Der Ausschnitt lässt sich manuell setzen."))
        else:
            self.signals.done.emit((image, faces, ""))


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LZ Passbild")
        self.resize(1100, 785)
        self.setMinimumSize(820, 645)
        self.setAcceptDrops(True)
        self.image = self.crop = None
        self.faces = []
        self.pending = None
        self.source_path = None
        self.detector_message = ""

        page = QWidget(objectName="page")
        self.setCentralWidget(page)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        heading.addWidget(label("LZ Passbild", "title"))
        heading.addWidget(label("Deutschland  ·  35 × 45 mm", "secondary"))
        header.addLayout(heading, 1)
        self.open_button = QPushButton("Foto öffnen …", objectName="primary")
        self.open_button.clicked.connect(self.choose)
        self.studio = QPushButton("Studio …")
        self.studio.clicked.connect(self.open_studio)
        header.addWidget(self.studio)
        header.addWidget(self.open_button)
        layout.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(14)
        edit = QVBoxLayout()
        self.canvas = Canvas()
        self.canvas.moved.connect(self.move_crop)
        self.canvas.zoomed.connect(lambda steps: self.zoom.setValue(self.zoom.value() + 35 * steps))
        self.canvas.open_requested.connect(self.choose)
        edit.addWidget(self.canvas, 1)
        self.file_label = label("JPG, PNG, TIFF, WebP oder HEIC", "secondary")
        self.file_label.setWordWrap(True)
        edit.addWidget(self.file_label)
        controls = QHBoxLayout()
        self.profile = QComboBox()
        self.profile.setAccessibleName("Passbildprofil")
        self.profile.addItems(["Erwachsene / ab 10", "Kinder unter 10"])
        self.profile.currentIndexChanged.connect(self.reset_crop)
        self.rotate = QPushButton("90° drehen")
        self.rotate.clicked.connect(self.rotate_image)
        self.reset = QPushButton("Auto-Zuschnitt")
        self.reset.clicked.connect(self.reset_crop)
        self.guides = QCheckBox("Hilfslinien")
        self.guides.setChecked(True)
        self.guides.toggled.connect(self.toggle_guides)
        for widget in (self.profile, self.rotate, self.reset, self.guides):
            controls.addWidget(widget)
        edit.addLayout(controls)
        zoom_row = QHBoxLayout()
        zoom_row.addWidget(label("Zoom"))
        self.zoom = QSlider(Qt.Orientation.Horizontal)
        self.zoom.setAccessibleName("Ausschnitt vergrößern")
        self.zoom.setRange(0, 1000)
        self.zoom.valueChanged.connect(self.apply_zoom)
        zoom_row.addWidget(self.zoom, 1)
        edit.addLayout(zoom_row)
        body.addLayout(edit, 1)

        side = QVBoxLayout()
        part = QFrame(objectName="card")
        part.setFixedWidth(315)
        preview = QHBoxLayout(part)
        preview.setContentsMargins(13, 11, 13, 11)
        self.preview = label()
        self.preview.setFixedSize(84, 108)
        self.preview.setStyleSheet("background: #0c1217; border-radius: 4px;")
        preview.addWidget(self.preview)
        actions = QVBoxLayout()
        actions.addWidget(label("Ausgabe", "section"))
        self.jpg = QPushButton("JPG speichern …")
        self.pdf = QPushButton("Druckbogen als PDF …")
        self.jpg.clicked.connect(self.save_jpg)
        self.pdf.clicked.connect(self.save_pdf)
        actions.addWidget(self.jpg)
        actions.addWidget(self.pdf)
        preview.addLayout(actions, 1)
        side.addWidget(part)

        side.addWidget(label("Bildprüfung", "section"))
        scroll = QScrollArea()
        scroll.setFixedWidth(315)
        scroll.setWidgetResizable(True)
        self.check_body = QWidget(objectName="checkBody")
        self.checks = QVBoxLayout(self.check_body)
        self.checks.setContentsMargins(13, 11, 13, 11)
        self.checks.setSpacing(8)
        scroll.setWidget(self.check_body)
        side.addWidget(scroll, 1)
        body.addLayout(side)
        layout.addLayout(body, 1)

        notice = label("Echtheit aus einer Datei nicht prüfbar. Für Reisepass und Personalausweis in Deutschland "
                       "ist eine digitale Aufnahme bei der Behörde oder über einen angebundenen Fotodienst nötig.",
                       "secondary", wrap=True)
        layout.addWidget(notice)
        self.review_timer = QTimer(self, singleShot=True, interval=130)
        self.review_timer.timeout.connect(self.update_review)
        self.ensure_controls()
        self.update_review()

        menu = self.menuBar().addMenu("Datei")
        for title, shortcut, callback in (
            ("Foto öffnen …", QKeySequence.StandardKey.Open, self.choose),
            ("JPG speichern …", QKeySequence.StandardKey.Save, self.save_jpg),
            ("Druckbogen als PDF …", QKeySequence.StandardKey.Print, self.save_pdf),
        ):
            action = QAction(title, self, shortcut=QKeySequence(shortcut))
            action.triggered.connect(callback)
            menu.addAction(action)

    def open_studio(self):
        import sqlite3
        try:
            dialog = Studio(self)
            dialog.exec()
            dialog.deleteLater()
        except (OSError, sqlite3.Error):
            QMessageBox.warning(self, "Studio", "Lokale Ablage nicht verfügbar.")

    def ensure_controls(self):
        busy = self.pending is not None
        self.open_button.setEnabled(not busy)
        self.studio.setEnabled(not busy)
        for item in (self.profile, self.reset, self.rotate, self.guides, self.zoom, self.jpg, self.pdf):
            item.setEnabled(self.image is not None and not busy)
        self.canvas.setEnabled(not busy)

    def choose(self):
        if self.pending:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Porträt öffnen", "",
            "Fotos (*.jpg *.jpeg *.png *.tif *.tiff *.webp *.heic *.heif *.bmp);;Alle Dateien (*)")
        if path:
            self.load(Path(path))

    def dragEnterEvent(self, event):
        urls = event.mimeData().urls()
        if not self.pending and len(urls) == 1 and urls[0].isLocalFile():
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.pending:
            self.load(Path(event.mimeData().urls()[0].toLocalFile()))
            event.acceptProposedAction()

    def load(self, path):
        self.start_analysis(path, path)

    def rotate_image(self):
        if self.image is not None and not self.pending:
            self.start_analysis(self.image.transpose(Image.Transpose.ROTATE_270), self.source_path)

    def start_analysis(self, item, path):
        if self.pending:
            return
        self.pending = Analysis(item)
        self.pending.signals.done.connect(self.finish_analysis)
        self.pending.signals.failed.connect(self.analysis_failed)
        self.pending_path = path
        self.file_label.setText("Foto wird lokal analysiert …")
        self.ensure_controls()
        QThreadPool.globalInstance().start(self.pending)

    def finish_analysis(self, result):
        self.image, self.faces, self.detector_message = result
        self.source_path = self.pending_path
        self.pending = None
        self.canvas.set_photo(self.image)
        self.file_label.setText(self.description())
        self.ensure_controls()
        self.reset_crop()

    def description(self):
        if self.image is None:
            return "JPG, PNG, TIFF, WebP oder HEIC"
        return f"{self.source_path.name}  ·  {self.image.width} × {self.image.height} px"

    def analysis_failed(self, error):
        self.pending = None
        self.ensure_controls()
        self.file_label.setText(self.description())
        QMessageBox.warning(self, "Foto konnte nicht geöffnet werden", error)

    def reset_crop(self):
        if self.image is None:
            return
        face = self.faces[0] if len(self.faces) == 1 else None
        crop = auto_crop(self.image.size, face, self.profile.currentIndex() == 1)
        maximum = max_height(self.image.size)
        self.minimum_crop_height = min(90, crop.height)
        factor = maximum / self.minimum_crop_height
        fraction = log(maximum / crop.height) / log(factor) if factor > 1 else 0
        self.zoom.blockSignals(True)
        self.zoom.setValue(round(fraction * self.zoom.maximum()))
        self.zoom.blockSignals(False)
        self.canvas.face = face
        self.set_crop(crop)

    def set_crop(self, crop):
        self.crop = self.canvas.crop = crop
        self.canvas.update()
        miniature = render_crop(self.image, crop, (84, 108))
        self.preview.setPixmap(QPixmap.fromImage(ImageQt.ImageQt(miniature)))
        self.review_timer.start()

    def move_crop(self, dx, dy):
        crop = self.crop
        self.set_crop(fit_crop(self.image.size, crop.x + crop.width / 2 + dx,
                               crop.y + crop.height / 2 + dy, crop.height))

    def apply_zoom(self, amount):
        if self.crop is None:
            return
        maximum = max_height(self.image.size)
        factor = self.minimum_crop_height / maximum
        height = maximum * factor ** (amount / self.zoom.maximum())
        crop = self.crop
        self.set_crop(fit_crop(self.image.size, crop.x + crop.width / 2, crop.y + crop.height / 2, height))

    def toggle_guides(self, enabled):
        self.canvas.guides = enabled
        self.canvas.update()

    def update_review(self):
        while self.checks.count():
            entry = self.checks.takeAt(0)
            if entry.widget():
                entry.widget().hide()
                entry.widget().deleteLater()
        if self.image is None:
            self.checks.addWidget(label("Öffne ein Porträt für den automatischen Zuschnitt.", "secondary", wrap=True))
        else:
            if self.detector_message:
                self.checks.addWidget(label(self.detector_message, "warning", wrap=True))
            for title, detail, warning in review(self.image, self.crop, self.faces, self.profile.currentIndex() == 1):
                self.checks.addWidget(label(("Prüfen · " if warning else "") + title,
                                            "warning" if warning else "positive", wrap=True))
                self.checks.addWidget(label(detail, "secondary", wrap=True))
            self.checks.addWidget(label("Sichtprüfung", "section"))
            self.checks.addWidget(label("Neutraler Ausdruck, Mund geschlossen, Blick in die Kamera, Augen sichtbar, "
                                        "Kopf vollständig, Hintergrund einfarbig und schattenfrei.",
                                        "secondary", wrap=True))
        self.checks.addStretch(1)

    def save_jpg(self):
        self.export(".jpg", "JPEG (*.jpg)", write_jpeg)

    def save_pdf(self):
        self.export(".pdf", "PDF · 10 × 15 cm (*.pdf)", write_sheet)

    def export(self, suffix, file_filter, writer):
        if self.crop is None or self.pending:
            return
        suggested = self.source_path.with_name(self.source_path.stem + "-passbild" + suffix)
        name, _ = QFileDialog.getSaveFileName(self, "Passbild speichern", str(suggested), file_filter)
        if not name:
            return
        target = Path(name)
        if target.suffix.lower() not in ({".jpg", ".jpeg"} if suffix == ".jpg" else {suffix}):
            target = target.with_name(target.name + suffix)
            if target.exists() and QMessageBox.question(
                self, "Datei ersetzen?", f"„{target.name}“ ist bereits vorhanden. Ersetzen?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            ) != QMessageBox.StandardButton.Yes:
                return
        if target.resolve() == self.source_path.resolve():
            QMessageBox.warning(self, "Original behalten", "Bitte wähle für den Export einen neuen Dateinamen.")
            return
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, suffix=suffix, delete=False) as handle:
                temporary = Path(handle.name)
            try:
                writer(self.image, self.crop, temporary)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        except (ValueError, OSError) as error:
            QMessageBox.warning(self, "Speichern fehlgeschlagen", str(error))
            return
        message = f"Gespeichert: {target.name}"
        if suffix == ".pdf":
            message += " · Beim Drucken „Tatsächliche Größe“ bzw. 100 % auswählen."
        self.statusBar().showMessage(message, 9000)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LZ Passbild")
    app.setWindowIcon(QIcon(str(Path(__file__).with_name("assets") / "icon.png")))
    app.setStyleSheet(STYLE)
    if sys.argv[1:] == ["--self-test"]:
        from tether import test_runtime
        if getattr(sys, "frozen", False):
            test_runtime()
        with tempfile.TemporaryDirectory() as folder:
            image = Image.new("RGB", (630, 810), "#e8e8e8")
            crop = auto_crop(image.size)
            if detect_faces(image):
                raise RuntimeError("Das Testbild ohne Gesicht wurde falsch erkannt.")
            write_jpeg(image, crop, Path(folder) / "photo.jpg")
            write_sheet(image, crop, Path(folder) / "sheet.pdf")
        return
    window = Window()
    window.show()
    if len(sys.argv) > 1:
        window.load(Path(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    if sys.argv[1:] == ["--self-test"]:
        try:
            main()
        except Exception:
            import traceback
            Path("self-test-error.log").write_text(traceback.format_exc(), encoding="utf-8")
            sys.exit(1)
    else:
        main()
