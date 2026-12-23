"""NanoDet CPU adapter. No camera access, model loads only on demand."""

import time
from pathlib import Path

import cv2
import numpy as np

MODEL = Path(__file__).parent / "models" / "nanodet.onnx"
LABELS = {0: "person", 15: "cat", 16: "dog"}
SIZE = 416
MEAN = np.array([103.53, 116.28, 123.675], np.float32)
STD = np.array([57.375, 57.12, 58.395], np.float32)


def appearance(img, kind, bbox):
    """Maintain compatibility with the existing 56-bin HSV profiles."""
    h, w = img.shape[:2]
    x1, y1, x2, y2 = np.rint(np.array(bbox) * (w, h, w, h)).astype(int)
    bw, bh = x2 - x1, y2 - y1
    if min(bw, bh) < 6:
        return []
    left, top, bottom = (0.22, 0.16, 0.62) if kind == "person" else (0.15, 0.15, 0.85)
    crop = img[
        y1 + int(top * bh) : y1 + int(bottom * bh),
        x1 + int(left * bw) : x1 + int((1 - left) * bw),
    ]
    hsv = cv2.cvtColor(cv2.resize(crop, (32, 32), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    hs = cv2.calcHist([hsv], [0, 1], None, [12, 4], [0, 180, 0, 256]).flatten()
    v = cv2.calcHist([hsv], [2], None, [8], [0, 256]).flatten()
    vec = np.concatenate((hs, v * 6))
    return (vec / np.linalg.norm(vec)).tolist()


def decode(data, reduced=True):
    img = cv2.imdecode(
        np.frombuffer(data, np.uint8),
        cv2.IMREAD_REDUCED_COLOR_2 if reduced else cv2.IMREAD_COLOR,
    )
    if img is None:
        raise ValueError("Invalid JPEG")
    return img


def thumbnail(img):
    h, w = img.shape[:2]
    small = cv2.resize(img, (640, round(640 * h / w)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 79])
    return bytes(buf) if ok else None


class Detector:
    def __init__(self, threads=2):
        cv2.setNumThreads(threads)
        self.net = cv2.dnn.readNet(str(MODEL))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)
        self.net.setPreferableTarget(cv2.dnn.DNN_TARGET_CPU)
        self.names = self.net.getUnconnectedOutLayersNames()

    def detect(self, img, threshold=0.45, kinds=("person", "cat", "dog")):
        h, w = img.shape[:2]
        scale = SIZE / max(h, w)
        nw, nh = round(w * scale), round(h * scale)
        x, y = (SIZE - nw) // 2, (SIZE - nh) // 2
        canvas = np.zeros((SIZE, SIZE, 3), np.uint8)
        canvas[y : y + nh, x : x + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
        self.net.setInput(cv2.dnn.blobFromImage((canvas.astype(np.float32) - MEAN) / STD))
        start = time.monotonic()
        outputs = self.net.forward(self.names)
        elapsed = round((time.monotonic() - start) * 1000, 1)
        # 4.x interleaves classification and regression. 5.x may group by head.
        heads = {o.shape[-2:]: o.reshape(o.shape[-2:]) for o in outputs}
        proposals = {k: [] for k in LABELS if LABELS[k] in kinds}
        for stride in (8, 16, 32):
            side = SIZE // stride
            scores = heads[side * side, 80]
            # Only decode boxes above threshold. One class per anchor.
            axis = scores.argmax(axis=1)
            for cid, items in proposals.items():
                indexes = np.flatnonzero((axis == cid) & (scores[:, cid] >= threshold))
                if not len(indexes):
                    continue
                logits = heads[side * side, 32][indexes].reshape(-1, 4, 8)
                prob = np.exp(logits - logits.max(axis=2, keepdims=True))
                distances = (prob @ np.arange(8, dtype=np.float32)) / prob.sum(axis=2) * stride
                centers = (
                    np.stack((indexes % side, indexes // side), axis=1) * stride
                    + (stride - 1) * 0.5
                )
                boxes = np.concatenate(
                    [centers - distances[:, :2], centers + distances[:, 2:]], axis=1
                )
                boxes = np.clip((boxes - (x, y, x, y)) / (nw, nh, nw, nh), 0, 1)
                for box, score in zip(boxes, scores[indexes, cid]):
                    a, b, c, d = box.tolist()
                    if c > a and d > b:
                        items.append(([a, b, c - a, d - b], float(score), box.tolist()))
        detections = []
        for cid, items in proposals.items():
            if not items:
                continue
            rects, scores, boxes = zip(*items)
            for i in np.asarray(cv2.dnn.NMSBoxes(rects, scores, threshold, 0.55)).reshape(-1):
                kind = LABELS[cid]
                detections.append(
                    (
                        kind,
                        boxes[i],
                        round(scores[i], 3),
                        appearance(img, kind, boxes[i]),
                    )
                )
        return detections, elapsed
