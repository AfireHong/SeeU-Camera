"""Linux procfs, sampled independently of clients and video frames."""

import os
import shutil
import time
from pathlib import Path


class Metrics:
    def __init__(self, directory):
        self.directory = directory
        self.prev = None
        self.child = (None, 0)
        self.data = {}

    def sample(self, pid=None):
        total, used, free = shutil.disk_usage(self.directory)
        data = dict(
            disk=[used, total], free=free, load=round(os.getloadavg()[0], 2), cores=os.cpu_count()
        )
        if Path("/proc/stat").exists():
            ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
            cpu = sum(ticks)
            idle = ticks[3] + ticks[4]
            now = time.monotonic()
            process = time.process_time()
            child_cpu = child_rss = 0
            if pid:
                try:
                    # Include the encoder, even while no browser is open.
                    fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
                    child_cpu = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
                    child_rss = int(fields[21]) * os.sysconf("SC_PAGE_SIZE")
                except (OSError, ValueError, IndexError):
                    pid = None  # A segment just finished.
            if self.prev:
                a, b, c, d = self.prev
                delta = process - d
                if pid and pid == self.child[0]:
                    delta += max(0, child_cpu - self.child[1])
                data.update(
                    cpu=round(100 * (1 - (idle - b) / max(1, cpu - a)), 1),
                    render=round(100 * delta / max(0.001, now - c) / os.cpu_count(), 1),
                )
            self.child = pid, child_cpu
            self.prev = cpu, idle, now, process
            mem = {
                line.split(":")[0]: int(line.split()[1]) * 1024
                for line in Path("/proc/meminfo").read_text().splitlines()
            }
            data.update(
                memory=[mem["MemTotal"] - mem["MemAvailable"], mem["MemTotal"]],
                rss=child_rss
                + int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE"),
                uptime=int(float(Path("/proc/uptime").read_text().split()[0])),
            )
            try:
                data["temp"] = round(
                    int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000,
                    1,
                )
            except (ValueError, OSError):
                pass
        self.data = data
        return data
