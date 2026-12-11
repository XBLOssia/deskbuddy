"""Local Windows CPU and GPU counters and sustained-load indicators."""

from collections import defaultdict, deque
import ctypes
import math
import re
import sys
import threading
import time


CPU_BUSY = 1
CORE_BUSY = 2
GPU_BUSY = 4
LOAD_MASK = CPU_BUSY | CORE_BUSY | GPU_BUSY
POLL_SECONDS = 2
HISTORY_SECONDS = 120
HISTORY_POINTS = HISTORY_SECONDS // POLL_SECONDS + 1
TRIGGER_SECONDS = 10
RELEASE_SECONDS = 5


class LoadChannel:
    def __init__(self, high, low):
        self.high = high
        self.low = low
        self.active = False
        self.since = None

    def update(self, value, now):
        if value is None:
            self.active = False
            self.since = None
            return False
        wanted = value > self.low if self.active else value >= self.high
        if wanted == self.active:
            self.since = None
        elif self.since is None:
            self.since = now
        elif now - self.since >= (TRIGGER_SECONDS if wanted else RELEASE_SECONDS):
            self.active = wanted
            self.since = None
        return self.active


class LoadDetector:
    def __init__(self):
        self.cpu = LoadChannel(90, 80)
        self.gpu = LoadChannel(90, 80)
        self.cores = {}
        self.last_sample = None

    def update(self, cpu, cores, gpu, now):
        if self.last_sample is not None and now - self.last_sample > POLL_SECONDS * 2:
            # Time without samples, including system sleep, is not sustained load.
            self.cpu.update(None, now)
            self.gpu.update(None, now)
            self.cores.clear()
        self.last_sample = now
        self.cores = {name: self.cores[name] if name in self.cores else LoadChannel(95, 85) for name in cores}
        flags = CPU_BUSY if self.cpu.update(cpu, now) else 0
        for name, channel in self.cores.items():
            if channel.update(cores[name], now):
                flags |= CORE_BUSY
        return flags | (GPU_BUSY if self.gpu.update(gpu, now) else 0)


# GPU Engine reports one instance per process and engine. Sum only instances
# on the same engine, then take the busiest engine across physical adapters.
GPU_ENGINE = re.compile(r"pid_\d+_(luid_0x[0-9a-f]+_0x[0-9a-f]+_phys_\d+_eng_\d+)_engtype_.+", re.I)


def gpu_utilization(instances):
    engines = defaultdict(float)
    for name, value in instances.items():
        engine = GPU_ENGINE.fullmatch(name.split("#", 1)[0])
        if engine:
            engines[engine[1].lower()] += max(0, value)
    return min(100, max(engines.values())) if engines else None


class CounterValue(ctypes.Structure):
    # PDH_FMT_DOUBLE uses the double member of PDH_FMT_COUNTERVALUE's union.
    _fields_ = [("status", ctypes.c_uint32), ("value", ctypes.c_double)]


class CounterItem(ctypes.Structure):
    _fields_ = [("name", ctypes.c_wchar_p), ("counter", CounterValue)]


class WindowsCounters:
    def __init__(self):
        self.pdh = ctypes.windll.pdh
        self.query = ctypes.c_void_p()
        if self.pdh.PdhOpenQueryW(None, ctypes.c_size_t(0), ctypes.byref(self.query)) != 0:
            raise OSError("Could not open the Windows performance query")
        self.cpu = self.add(r"\Processor Information(*)\% Processor Time")
        self.gpu = self.add(r"\GPU Engine(*)\Utilization Percentage")

    def add(self, path):
        counter = ctypes.c_void_p()
        status = self.pdh.PdhAddEnglishCounterW(self.query, ctypes.c_wchar_p(path), ctypes.c_size_t(0),
                                                ctypes.byref(counter))
        return counter if status == 0 else None

    def values(self, counter):
        if counter is None:
            return {}
        size, count = ctypes.c_uint32(), ctypes.c_uint32()
        formatted_double, more_data = 0x200, 0x800007D2
        read = self.pdh.PdhGetFormattedCounterArrayW
        status = read(counter, formatted_double, ctypes.byref(size), ctypes.byref(count), None)
        if status & 0xFFFFFFFF != more_data or not size.value:
            return {}
        buffer = ctypes.create_string_buffer(size.value)
        if read(counter, formatted_double, ctypes.byref(size), ctypes.byref(count), buffer) != 0:
            return {}
        items = ctypes.cast(buffer, ctypes.POINTER(CounterItem))
        return {item.name: item.counter.value for item in items[:count.value]
                if item.name and item.counter.status in (0, 1) and math.isfinite(item.counter.value)}

    def sample(self):
        if self.pdh.PdhCollectQueryData(self.query) != 0:
            return None, {}, None
        cpu = self.values(self.cpu)
        cores = {name: value for name, value in cpu.items() if re.fullmatch(r"\d+,\d+", name)}
        return cpu.get("_Total"), cores, gpu_utilization(self.values(self.gpu))

    def close(self):
        self.pdh.PdhCloseQuery(self.query)


class LoadHistory:
    def __init__(self):
        self.samples = deque(maxlen=HISTORY_POINTS)
        self.lock = threading.Lock()

    def record(self, cpu, gpu, now):
        bucket = int(now // POLL_SECONDS)
        with self.lock:
            self.samples.append((bucket, cpu, gpu))

    def snapshot(self, now):
        end = int(now // POLL_SECONDS)
        with self.lock:
            values = {bucket: (cpu, gpu) for bucket, cpu, gpu in self.samples}
        return tuple(values.get(bucket, (None, None)) for bucket in range(end - HISTORY_POINTS + 1, end + 1))


class LoadMonitor:
    def __init__(self):
        self.flags = 0
        self.history = LoadHistory()
        self.stop = threading.Event()
        if sys.platform == "win32":
            threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        try:
            counters = WindowsCounters()
        except OSError:
            return
        detector = LoadDetector()
        try:
            while not self.stop.is_set():
                cpu, cores, gpu = counters.sample()
                now = time.monotonic()
                self.history.record(cpu, gpu, now)
                self.flags = detector.update(cpu, cores, gpu, now)
                self.stop.wait(POLL_SECONDS - now % POLL_SECONDS)
        finally:
            counters.close()
            self.flags = 0

    def close(self):
        self.stop.set()
