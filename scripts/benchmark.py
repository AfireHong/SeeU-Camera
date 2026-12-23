"""Run with python3 -m scripts.benchmark [path/to/image.jpg] [iterations]."""

import statistics
import sys
import time
from pathlib import Path

from seeu.vision import MODEL, Detector, decode

path = Path(sys.argv[1]) if len(sys.argv) > 1 else MODEL.parents[1] / "sample.jpg"
iterations = int(sys.argv[2]) if len(sys.argv) > 2 else 6
data = path.read_bytes()
det = Detector()
for reduced in (False, True):
    samples = []
    net = []
    for step in range(iterations + 1):
        s = time.monotonic()
        objects, ms = det.detect(decode(data, reduced))
        if step:
            samples.append((time.monotonic() - s) * 1000)
            net.append(ms)
    print(
        "half" if reduced else "full",
        "median ms",
        round(statistics.median(samples), 2),
        "DNN ms",
        round(statistics.median(net), 2),
        [(k, conf, [round(x, 3) for x in box]) for k, box, conf, _ in objects],
    )
