"""QR codes: one opens a page on a phone, one lets a phone join a Wi-Fi."""
import re


def qr(text):
    """A QR code as a PNG picture."""
    import cv2
    import numpy as np
    code = cv2.QRCodeEncoder_create().encode(text)
    code = code[~np.all(code == 255, 1)][:, ~np.all(code == 255, 0)]      # without the white rows and columns around it
    code = np.pad(code, 3, constant_values=255)                              # and a white rim of three squares instead
    return cv2.imencode('.png', np.kron(code, np.ones((10, 10), np.uint8)))[1].tobytes()


def wifi_code(ssid, password):
    """What a phone camera understands as: join this Wi-Fi."""
    escaped = lambda text: re.sub(r'([\\;,:"])', r'\\\1', text)
    return f'WIFI:T:WPA;S:{escaped(ssid)};P:{escaped(password)};;'
