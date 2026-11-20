"""Best-effort ID-card quadrilateral detection and perspective correction.

No correction is applied when a conservative candidate cannot be found.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class GeometryResult:
    image: Image.Image
    corrected: bool
    note: str


# Keep a small amount of the photographed background around a card. Mapping
# the detected boundary directly to the output corners cuts off rounded card
# corners; this expansion lets the original corner radius survive the warp.
# It is deliberately small so the normalized image is still dominated by the
# document and does not turn into a general photo crop.
CARD_BORDER_EXPANSION = 0.02


def _order_points(points: np.ndarray) -> np.ndarray:
    ordered = np.zeros((4, 2), dtype="float32")
    sums = points.sum(axis=1)
    diffs = np.diff(points, axis=1).reshape(-1)
    ordered[0] = points[np.argmin(sums)]
    ordered[2] = points[np.argmax(sums)]
    ordered[1] = points[np.argmin(diffs)]
    ordered[3] = points[np.argmax(diffs)]
    return ordered


def _rectify_candidate(image: Image.Image, cv2: object) -> Image.Image | None:
    """Return a rectified card candidate or None.

    ``cv2`` is typed as object here because it is an optional runtime dependency.
    """
    rgb = np.asarray(image)
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    source_height, source_width = bgr.shape[:2]
    scale = min(1.0, 1200 / max(source_width, source_height))
    resized = cv2.resize(bgr, (round(source_width * scale), round(source_height * scale)))
    gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 120)
    edges = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, np.ones((5, 5), dtype=np.uint8))
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    min_area = resized.shape[0] * resized.shape[1] * 0.08
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:20]:
        if cv2.contourArea(contour) < min_area:
            break
        perimeter = cv2.arcLength(contour, True)
        candidate = cv2.approxPolyDP(contour, 0.03 * perimeter, True)
        if len(candidate) != 4 or not cv2.isContourConvex(candidate):
            continue
        points = _order_points(candidate.reshape(4, 2).astype("float32") / scale)
        top = np.linalg.norm(points[1] - points[0])
        bottom = np.linalg.norm(points[2] - points[3])
        left = np.linalg.norm(points[3] - points[0])
        right = np.linalg.norm(points[2] - points[1])
        width = int(max(top, bottom))
        height = int(max(left, right))
        if height <= 0 or width <= 0:
            continue
        ratio = width / height
        if not (1.35 <= ratio <= 1.85 or 1.35 <= 1 / ratio <= 1.85):
            continue
        destination = np.array(
            [[0, 0], [width - 1, 0], [width - 1, height - 1], [0, height - 1]], dtype="float32"
        )
        matrix = cv2.getPerspectiveTransform(points, destination)
        warped = cv2.warpPerspective(bgr, matrix, (width, height))
        result = Image.fromarray(cv2.cvtColor(warped, cv2.COLOR_BGR2RGB))
        if result.height > result.width:
            result = result.transpose(Image.Transpose.ROTATE_90)
        return result
    return None


def correct_card_perspective(image: Image.Image) -> GeometryResult:
    """Rectify a convex card-like quadrilateral covering at least 8% of the photo.

    The service remains usable if OpenCV is not installed or no conservative card boundary exists.
    Detect portrait/landscape candidates in a single contour pass. Text anchors in
    the orchestrator settle any 180-degree ambiguity without a second OCR call.
    """
    try:
        import cv2
    except ImportError:
        return GeometryResult(image=image, corrected=False, note="opencv_not_available")

    corrected = _rectify_candidate(image, cv2)
    if corrected is not None:
        return GeometryResult(image=corrected, corrected=True, note="card_quadrilateral_corrected")
    return GeometryResult(image=image, corrected=False, note="card_boundary_not_found")


def validate_corners(corners, width: int, height: int) -> np.ndarray:
    """Validate four normalized points (0..1), then order TL/TR/BR/BL.

    The API uses normalized coordinates after EXIF orientation, so frontends
    can supply manual corners independent of display/image dimensions.
    """
    points = np.asarray(corners, dtype=np.float32)
    if points.shape != (4, 2) or not np.isfinite(points).all():
        raise ValueError("corners 必须是四个有限数值坐标 [x,y]。")
    if np.any(points < 0) or np.any(points > 1):
        raise ValueError("corners 坐标范围必须为 0 到 1。")
    import cv2
    pixels = points * np.array([width - 1, height - 1], dtype=np.float32)
    center = pixels.mean(axis=0)
    ordered = pixels[np.argsort(np.arctan2(pixels[:, 1] - center[1], pixels[:, 0] - center[0]))]
    ordered = np.roll(ordered, -int(np.argmin(ordered.sum(axis=1))), axis=0)
    if len(np.unique(ordered, axis=0)) != 4 or not cv2.isContourConvex(ordered):
        raise ValueError("四角必须构成无重复点的凸四边形。")
    if cv2.contourArea(ordered) < width * height * 0.015:
        raise ValueError("四角区域过小，请重新定位或拍摄。")
    if min(np.linalg.norm(ordered[(i + 1) % 4] - ordered[i]) for i in range(4)) < 16:
        raise ValueError("四角边长过小。")
    return ordered.astype(np.float32)


def find_card_corners(image: Image.Image):
    """Return conservative normalized card corners, not a text bounding box."""
    import cv2
    rgb = np.asarray(image.convert("RGB"))
    h, w = rgb.shape[:2]
    scale = min(1.0, 1000 / max(w, h))
    small = cv2.resize(rgb, (round(w * scale), round(h * scale)))
    gray = cv2.cvtColor(small, cv2.COLOR_RGB2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    masks = [cv2.Canny(gray, 30, 100), cv2.Canny(gray, 70, 180)]
    _, threshold = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    masks.extend([threshold, cv2.bitwise_not(threshold)])
    saturation = cv2.cvtColor(small, cv2.COLOR_RGB2HSV)[:, :, 1]
    _, mask = cv2.threshold(saturation, 45, 255, cv2.THRESH_BINARY)
    masks.append(mask)
    candidates = []
    edge_distance = cv2.distanceTransform(255 - cv2.Canny(gray, 25, 90), cv2.DIST_L2, 3)
    area = small.shape[0] * small.shape[1]
    for mask in masks:
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        contours = sorted(contours, key=cv2.contourArea, reverse=True)[:25]
        contours = [item for contour in contours for item in (contour, cv2.convexHull(contour))]
        for contour in contours:
            fraction = cv2.contourArea(contour) / area
            if not 0.04 <= fraction <= 0.96:
                continue
            for epsilon in (0.015, 0.025, 0.04):
                poly = cv2.approxPolyDP(contour, epsilon * cv2.arcLength(contour, True), True)
                if len(poly) != 4 or not cv2.isContourConvex(poly):
                    continue
                pts = _order_points(poly.reshape(4, 2).astype(np.float32))
                if len(np.unique(pts, axis=0)) != 4:
                    continue
                a, b, c, d = [np.linalg.norm(pts[(i+1)%4]-pts[i]) for i in range(4)]
                ratio = max(a, c) / max(b, d, 1)
                ratio = max(ratio, 1 / max(ratio, 0.01))
                if not 1.35 <= ratio <= 1.95 or min(a, b, c, d) < 25:
                    continue
                if max(a,c)/min(a,c)>1.7 or max(b,d)/min(b,d)>1.7:
                    continue
                # Reject surrounding photo/page edges and thin internal graphics.
                border = (pts[:,0] <= 2) | (pts[:,1] <= 2) | (pts[:,0] >= small.shape[1]-3) | (pts[:,1] >= small.shape[0]-3)
                if border.sum() >= 3:
                    continue
                supports = []
                for i in range(4):
                    samples = pts[i][None,:] * (1-np.linspace(.12,.88,40)[:,None]) + pts[(i+1)%4][None,:] * np.linspace(.12,.88,40)[:,None]
                    xx = np.clip(samples[:,0].astype(int),0,small.shape[1]-1)
                    yy = np.clip(samples[:,1].astype(int),0,small.shape[0]-1)
                    supports.append(float(np.mean(edge_distance[yy,xx] < max(4, min(a,b,c,d) * .035))))
                if min(supports) < .35 or np.mean(supports) < .65:
                    continue
                score = fraction * np.mean(supports) / (1 + 12 * abs(ratio - 1.586))
                normalized = pts / np.array([small.shape[1]-1, small.shape[0]-1], dtype=np.float32)
                candidates.append((score, normalized.tolist()))
    return max(candidates, key=lambda x: x[0])[1] if candidates else None


def normalize_card_image(image: Image.Image, *, corners=None, print_mode=False):
    """Locate four corners, rectify to standard card ratio, and optionally lighten.

    No border -> explicit failure. Never return an uncropped photo labelled as a
    normalized card. Output is 1011x638, with 300-DPI metadata set by the encoder.
    """
    import cv2
    supplied = corners is not None
    corners = corners if supplied else find_card_corners(image)
    if corners is None:
        raise ValueError("card_boundary_not_found: 未可靠定位四角，请传入 corners 或重新拍摄。")
    pts = validate_corners(corners, image.width, image.height)
    horizontal = max(np.linalg.norm(pts[1]-pts[0]), np.linalg.norm(pts[2]-pts[3]))
    vertical = max(np.linalg.norm(pts[3]-pts[0]), np.linalg.norm(pts[2]-pts[1]))
    width, height = (1011,638) if horizontal >= vertical else (638,1011)

    # The detector returns the document boundary, not the mathematical center
    # of its rounded corner radius. Expand around the quadrilateral center and
    # use that expanded quad for the homography. The original boundary then
    # lands roughly 2% inside the output, preserving the four photographed
    # corners instead of cutting them to square output corners. Clipping keeps
    # the operation safe when a user supplied corner is close to the photo edge.
    center = pts.mean(axis=0)
    expanded = center + (pts - center) * (1.0 + 2.0 * CARD_BORDER_EXPANSION)
    expanded[:, 0] = np.clip(expanded[:, 0], 0, image.width - 1)
    expanded[:, 1] = np.clip(expanded[:, 1], 0, image.height - 1)
    dest = np.array([[0,0],[width-1,0],[width-1,height-1],[0,height-1]],dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(expanded.astype(np.float32), dest)
    warped = cv2.warpPerspective(np.asarray(image.convert('RGB')), matrix, (width,height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    output = Image.fromarray(warped)
    if height > width:
        output = output.transpose(Image.Transpose.ROTATE_90)
    if print_mode:
        from jev_workspace.core.vision.image_preprocess import print_image
        output = print_image(output)
    expanded_normalized = (expanded / np.array([image.width - 1, image.height - 1], dtype=np.float32)).tolist()
    return output, {
        "corners": corners,
        "expanded_corners": expanded_normalized,
        "border_expansion": CARD_BORDER_EXPANSION,
        "method":"manual_four_corners" if supplied else "detected_four_corners",
        "width":1011, "height":638, "dpi":300, "print_mode":print_mode,
    }
