# generer_qr.py (à la racine du projet)
import os
import sys

import qrcode

# URL du site (passer en argument, via ARROSAGE_URL, ou adapter ci-dessous)
DEFAULT_URL = "https://votre-username.pythonanywhere.com/pointage/"
url = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("ARROSAGE_URL", DEFAULT_URL)

qr = qrcode.QRCode(
    version=1,
    error_correction=qrcode.constants.ERROR_CORRECT_L,
    box_size=10,
    border=4,
)

qr.add_data(url)
qr.make(fit=True)

img = qr.make_image(fill_color="black", back_color="white")
img.save("qr_code_arrosage.png")

print("✅ QR Code généré : qr_code_arrosage.png")
print(f"📱 URL : {url}")
