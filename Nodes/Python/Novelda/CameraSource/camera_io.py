# SPDX-FileCopyrightText: 2026 Vitalthings UWB AS
# SPDX-License-Identifier: MIT

"""Camera opening, used by the CameraSource node and the camera setup window."""

import sys

import cv2

# CaptureBackendAPI "" uses the camera backend of the platform
PLATFORM_BACKENDS = {"win32": "CAP_DSHOW", "linux": "CAP_V4L2", "darwin": "CAP_AVFOUNDATION"}
# other camera backends that make sense on a platform, CAP_ANY is always possible
OTHER_BACKENDS = {"win32": ("CAP_MSMF",)}


def default_backend() -> str:
    return PLATFORM_BACKENDS.get(sys.platform, "CAP_ANY")


def open_camera(device_id: int, backend: str = "", width: int = 0, height: int = 0) -> cv2.VideoCapture:
    """
    Open camera device_id with the OpenCV backend named backend ("" is the platform default).
    A width and height above 0 ask the camera for that resolution, a camera that does not
    have it gives the nearest one it has.
    """
    backend = backend or default_backend()
    api = getattr(cv2, backend, None)
    available = cv2.videoio_registry.getCameraBackends()
    if api is None or (api != cv2.CAP_ANY and api not in available):
        names = ", ".join("CAP_" + cv2.videoio_registry.getBackendName(b) for b in available)
        raise ValueError(f"CaptureBackendAPI {backend} is not available, use CAP_ANY or one of: {names}")

    cap = cv2.VideoCapture(device_id, api)
    if not cap.isOpened():
        raise RuntimeError(f"Can not open camera {device_id} with {backend}")

    if width > 0 and height > 0:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    return cap
