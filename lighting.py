"""Empirical preview indicators for 280×360 crops and 180×200 faces."""
import cv2
import numpy as np


def background(view, face, crop):
    yy, xx = np.indices(view.shape[:2])
    # Ignore shoulders and screen the margins outside the estimated head.
    mask = (yy < 236) & ((xx < 48) | (xx >= 232) | (yy < 16))
    if face:
        x, y, w, h = face.rect
        cx, top, chin = face.head
        scale = 360 / crop.height
        dx = (xx - (cx - crop.x) * scale) / (0.65 * w * scale)
        dy = (yy - ((top + chin) / 2 - crop.y) * scale) / (0.59 * (chin - top) * scale)
        mask &= (dx ** 2 + dy ** 2 > 1) & (yy < (chin - crop.y) * scale)
    if min(mask[:, :48].sum(), mask[:, -48:].sum()) < 800:
        return "Für die Prüfung mehr Hintergrund neben dem Kopf zeigen.", True
    blurred = cv2.GaussianBlur(view, (5, 5), 1)
    values = blurred[mask]
    spread = np.ptp(np.percentile(values, [5, 95], axis=0), axis=0).max()
    edges = cv2.Canny(cv2.cvtColor(blurred, cv2.COLOR_RGB2GRAY), 35, 85)
    if (edges[mask] > 0).mean() > 0.012:
        return "Konturen oder Muster im Hintergrund. Freie Fläche wählen.", True
    if spread > 35:
        return "Farb- oder Helligkeitsverlauf. Schatten neben dem Kopf prüfen.", True
    return "Randbereiche wirken einfarbig und gleichmäßig.", False


def lighting(gray):
    # Compare corresponding cheek and forehead regions, excluding eyes and mouth.
    skin = np.concatenate([gray[30:52, 33:147], gray[95:128, 33:147]])
    dark = (skin < 16).mean()
    bright = (skin > 246).mean()
    messages = []
    if bright > 0.045:
        messages.append("Überstrahlung oder Reflexe. Licht reduzieren.")
    if dark > 0.08:
        messages.append("Tiefe Schatten. Gesicht aufhellen.")
    for band in (skin[22:], skin[:22]):
        left = np.median(band[:, :42])
        right = np.median(band[:, -42:])
        if abs(left - right) > max(25, 0.22 * max(left, right)):
            side = "links" if left < right else "rechts"
            messages.append(f"Im Bild {side} dunkler. Dort aufhellen.")
            break
    return " ".join(messages) or "Stirn und Wangen wirken gleichmäßig beleuchtet.", bool(messages)
