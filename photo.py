"""Local image loading, composition and screening for German portrait crops."""

from dataclasses import dataclass
from io import BytesIO
from math import atan2, degrees
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageCms, ImageOps
from pillow_heif import register_heif_opener

register_heif_opener(thumbnails=False)

MODEL = Path(__file__).with_name("assets") / "yunet.onnx"
SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
OUTPUT_SIZE = (840, 1080)  # 24 pixels/mm, exact 7:9 ratio
OUTPUT_DPI = 609.6


@dataclass(frozen=True)
class Crop:
    x: float
    y: float
    height: float

    @property
    def width(self):
        return self.height * 7 / 9

    @property
    def box(self):
        return self.x, self.y, self.x + self.width, self.y + self.height


@dataclass(frozen=True)
class Face:
    rect: tuple[float, float, float, float]
    eyes: tuple[tuple[float, float], tuple[float, float]]
    nose: tuple[float, float]
    mouth: tuple[tuple[float, float], tuple[float, float]]

    @property
    def head(self):
        x, y, w, h = self.rect
        eye_y = sum(eye[1] for eye in self.eyes) / 2
        mouth_y = sum(point[1] for point in self.mouth) / 2
        # The detector locates the face, so the crown is inferred from anatomy.
        crown = min(y, eye_y - (mouth_y - eye_y) * 1.65)
        return x + w / 2, crown, y + h


def read_photo(path):
    with Image.open(path) as source:
        if source.width * source.height > 64_000_000:
            raise ValueError("Das Foto darf bis zu 64 Megapixel groß sein.")
        image = ImageOps.exif_transpose(source)
        if "A" in image.getbands() or "transparency" in image.info:
            if image.convert("RGBA").getchannel("A").getextrema()[0] < 255:
                raise ValueError("Bitte verwende ein Foto mit deckendem Hintergrund.")
        profile = image.info.get("icc_profile")
        if profile:
            try:
                image = ImageCms.profileToProfile(
                    image, BytesIO(profile), SRGB, outputMode="RGB"
                )
            except (ImageCms.PyCMSError, OSError, ValueError):
                image = image.convert("RGB")
        image = image.convert("RGB")
        image.info.clear()
        return image


def detect_faces(image):
    small = image.copy()
    small.thumbnail((1280, 1280))
    array = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2BGR)
    # Pass bytes to OpenCV so non-ASCII installation paths work on Windows.
    detector = cv2.FaceDetectorYN.create(
        "onnx", np.frombuffer(MODEL.read_bytes(), np.uint8), np.empty(0, np.uint8),
        small.size, 0.78, 0.3, 5000
    )
    _, rows = detector.detect(array)
    sx, sy = image.width / small.width, image.height / small.height
    faces = []
    for row in rows if rows is not None else ():
        points = tuple(
            (float(row[i]) * sx, float(row[i + 1]) * sy)
            for i in range(4, 14, 2)
        )
        faces.append(Face(
            tuple(float(v) * s for v, s in zip(row[:4], (sx, sy, sx, sy))),
            tuple(sorted(points[:2])), points[2], points[3:]
        ))
    return faces


def max_height(size):
    return min(size[1], size[0] * 9 / 7)


def fit_crop(size, cx, cy, height):
    height = min(max_height(size), max(1, height))
    width = height * 7 / 9
    x = max(0, min(size[0] - width, cx - width / 2))
    y = max(0, min(size[1] - height, cy - height / 2))
    return Crop(x, y, height)


def auto_crop(size, face=None, child=False):
    if face is None:
        return fit_crop(size, size[0] / 2, size[1] / 2, max_height(size))
    x, crown, chin = face.head
    height = (chin - crown) / (0.65 if child else 0.75)
    return fit_crop(size, x, crown + height * (0.36 if child else 0.42), height)


def render_crop(image, crop, size=OUTPUT_SIZE):
    return image.resize(size, Image.Resampling.LANCZOS, box=crop.box)


def write_jpeg(image, crop, target):
    render_crop(image, crop).save(
        target, "JPEG", quality=96, subsampling=0,
        dpi=(round(OUTPUT_DPI), round(OUTPUT_DPI)), icc_profile=SRGB.tobytes()
    )


def review(image, crop, faces, child=False):
    checks = []

    def add(label, detail, warning=False):
        checks.append((label, detail, warning))

    if crop.width < 413:
        add("Auflösung", f"{round(crop.width)} px Breite im Original. Zielwert: mindestens 413 px.", True)
    else:
        add("Auflösung", f"{round(crop.width)} px Breite im Original")

    view = np.asarray(render_crop(image, crop, (280, 360)))
    patches = np.concatenate((view[8:58, 8:42].reshape(-1, 3), view[8:58, -42:-8].reshape(-1, 3)))
    spread = np.max(np.percentile(patches, 90, axis=0) - np.percentile(patches, 10, axis=0))
    if spread > 32:
        add("Hintergrund", "Obere Bildecken sind ungleichmäßig. Hintergrund prüfen.", True)
    else:
        add("Hintergrund", "Obere Bildecken wirken gleichmäßig. Schatten und Kontrast ansehen.")

    if len(faces) != 1:
        detail = "Kein Gesicht erkannt." if not faces else f"{len(faces)} Gesichter im Original erkannt."
        add("Gesichtserkennung", detail + " Ausschnitt manuell prüfen.", True)
        return checks

    face = faces[0]
    cx, top, chin = face.head
    fraction = (chin - top) / crop.height
    minimum = 0.50 if child else 0.70
    x, y, w, h = face.rect
    left, upper, right, bottom = crop.box
    inside = x >= left and x + w <= right and top >= upper and chin <= bottom
    centred = abs(cx - (left + right) / 2) <= crop.width * 0.08
    add("Kopfgröße und Position", f"Geschätzt {fraction:.0%} der Bildhöhe • Richtwert {minimum:.0%}–80 %."
        + (" Kopf kann angeschnitten sein." if not inside else "")
        + (" Kopf sitzt seitlich versetzt." if not centred else ""),
        not (minimum <= fraction <= 0.80 and inside and centred))

    eye1, eye2 = face.eyes
    eye_width = max(1, eye2[0] - eye1[0])
    tilt = abs(degrees(atan2(eye2[1] - eye1[1], eye_width)))
    side = abs(face.nose[0] - (eye1[0] + eye2[0]) / 2) / eye_width
    add("Kopfhaltung", "Marken deuten auf Neigung oder Seitendrehung." if tilt > 5 or side > 0.19
        else "Augenlinie und Nase wirken frontal. Blickrichtung ansehen.", tilt > 5 or side > 0.19)

    face_box = max(0, x), max(0, y), min(image.width, x + w), min(image.height, y + h)
    if face_box[2] > face_box[0] and face_box[3] > face_box[1]:
        detail = np.asarray(image.resize((180, 200), Image.Resampling.LANCZOS, box=face_box))
        gray = cv2.cvtColor(detail, cv2.COLOR_RGB2GRAY)
        sharpness = cv2.Laplacian(gray, cv2.CV_32F).var()
        central = gray[35:162, 25:155]
        left_light, right_light = central[:, :65].mean(), central[:, 65:].mean()
        shadows = abs(left_light - right_light) > 30
        clipping = (central < 15).mean() > 0.18 or (central > 247).mean() > 0.18
        soft = sharpness < 45
        add("Schärfe", "Gesicht wirkt weich oder unscharf." if soft
            else "Gesichtsdetails wirken scharf.", soft)
        add("Ausleuchtung", "Gesicht auf Schatten oder ausgefressene Stellen prüfen."
            if shadows or clipping else "Stichprobe ohne auffällige Helligkeitsunterschiede.", shadows or clipping)
        chroma = np.ptp(detail, axis=2)
        if np.percentile(chroma, 90) < 5:
            add("Farbe", "Gesicht wirkt monochrom. Für digitale Lichtbilder ist Farbe erforderlich.", True)
    return checks


def write_sheet(image, crop, path):
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen.canvas import Canvas

    sheet = Canvas(str(path), pagesize=(150 * mm, 100 * mm))
    sheet.setTitle("LZ Passbild · 10 × 15 cm")
    jpeg = BytesIO()
    write_jpeg(image, crop, jpeg)
    jpeg.seek(0)
    tile = ImageReader(jpeg)
    sheet.setStrokeGray(0.45)
    sheet.setLineWidth(0.12 * mm)
    for y in (3.5, 51.5):
        for x in (2, 39, 76, 113):
            sheet.drawImage(tile, x * mm, y * mm, 35 * mm, 45 * mm)
            for px, dx in ((x, -1), (x + 35, 1)):
                for py, dy in ((y, -1), (y + 45, 1)):
                    sheet.line(px * mm, py * mm, (px + 0.8 * dx) * mm, py * mm)
                    sheet.line(px * mm, py * mm, px * mm, (py + 0.8 * dy) * mm)
    sheet.save()
