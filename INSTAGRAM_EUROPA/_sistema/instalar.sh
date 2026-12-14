#!/usr/bin/env bash
# Reinstala las dependencias si el contenedor se reinició (todo gratuito y de código abierto).
set -e
python3 -c "import cv2, pillow_heif" 2>/dev/null || pip install -q opencv-python-headless pillow-heif
python3 -c "import cv2, pillow_heif; print('OK: OpenCV', cv2.__version__, '· HEIC', pillow_heif.__version__)"
