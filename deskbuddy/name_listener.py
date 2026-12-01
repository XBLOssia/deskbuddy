"""Opt-in local microphone recognition. Audio and words stay in the worker."""

from dataclasses import asdict, dataclass
import json
from pathlib import Path
from queue import Empty, Full, Queue
import re
import sys
import threading
import time

from .codex_activity import write_json
from .paths import data_root


NAME_MODEL = "vosk-model-small-en-us-0.15"
DEFAULT_MICROPHONE = "System default"
MICROPHONE_TIMEOUT = 3
SILENCE_SECONDS = 3


def _tokens(text):
    return tuple(re.findall(r"[^\W_]+", text.casefold()))


@dataclass(frozen=True)
class NameAlertSettings:
    name: str = ""
    decoys: tuple[str, ...] = ()
    device: str = DEFAULT_MICROPHONE
    confidence: int = 70
    cooldown: int = 20

    def __post_init__(self):
        if not isinstance(self.name, str) or len(self.name) > 64 or (
                self.name and (not _tokens(self.name) or len(_tokens(self.name)) > 6)):
            raise ValueError("Enter a name or short phrase, up to 64 characters.")
        if (not isinstance(self.decoys, tuple) or len(self.decoys) > 12 or
                any(not isinstance(phrase, str) or len(phrase) > 80 or not _tokens(phrase) for phrase in self.decoys)):
            raise ValueError("Enter up to 12 decoy phrases, separated by commas.")
        if not isinstance(self.device, str) or not self.device or len(self.device) > 512:
            raise ValueError("Choose a microphone.")
        if type(self.confidence) is not int or not 0 <= self.confidence <= 100:
            raise ValueError("Confidence must be a whole number from 0 to 100.")
        if type(self.cooldown) is not int or not 0 <= self.cooldown <= 300:
            raise ValueError("Cooldown must be a whole number from 0 to 300 seconds.")

    @classmethod
    def read(cls, path):
        try:
            with path.open("rb") as stream:
                raw = stream.read(16_385)
        except FileNotFoundError:
            return cls()
        if len(raw) > 16_384:
            raise ValueError("Name alert settings are too large.")
        data = json.loads(raw)
        if not isinstance(data, dict) or not isinstance(data.get("decoys", []), list):
            raise ValueError("Name alert settings could not be read.")
        return cls(name=data.get("name", ""), decoys=tuple(data.get("decoys", ())),
                   device=data.get("device", DEFAULT_MICROPHONE), confidence=data.get("confidence", 70),
                   cooldown=data.get("cooldown", 20))

    def save(self, path):
        write_json(path, asdict(self))


def _local_audio_tools():
    directory = str(data_root() / ".local" / "name-alert-tools")
    if Path(directory).is_dir() and directory not in sys.path:
        sys.path.append(directory)


def _sounddevice():
    _local_audio_tools()
    import sounddevice
    return sounddevice


def input_devices(sounddevice=None):
    """Map input labels to PortAudio indices without opening a stream."""
    audio = sounddevice or _sounddevice()
    hosts = audio.query_hostapis()
    devices = {DEFAULT_MICROPHONE: None}
    for index, device in enumerate(audio.query_devices()):
        if device["max_input_channels"] < 1:
            continue
        label = f'{device["name"]} · {hosts[device["hostapi"]]["name"]}'
        if label in devices:
            label = f"{label} [{index}]"
        devices[label] = index
    return devices


class NameRecognizer:
    def __init__(self, recognizer, settings, clock=time.monotonic):
        self.recognizer = recognizer
        self.name = _tokens(settings.name)
        self.decoys = [_tokens(phrase) for phrase in settings.decoys]
        self.threshold = settings.confidence / 100
        self.cooldown = settings.cooldown
        self.clock = clock
        self.last_hit = -float("inf")

    def feed(self, audio):
        if not self.recognizer.AcceptWaveform(audio):
            return False
        data = json.loads(self.recognizer.Result())
        words = [
            (token, row.get("conf", 0))
            for row in data.get("result", [])
            for token in _tokens(row["word"])
        ]
        if not words or not self.name:
            return False
        tokens = tuple(token for token, _ in words)
        blocked = [
            (i, i + len(phrase))
            for phrase in self.decoys
            for i in range(len(tokens) - len(phrase) + 1)
            if tokens[i:i + len(phrase)] == phrase
        ]
        now = self.clock()
        if now - self.last_hit < self.cooldown:
            return False
        size = len(self.name)
        for start in range(len(tokens) - size + 1):
            end = start + size
            if (tokens[start:end] == self.name and
                    not any(start < b and a < end for a, b in blocked) and
                    all(confidence >= self.threshold for _, confidence in words[start:end])):
                self.last_hit = now
                return True
        return False


def new_recognizer(model_path, sample_rate, settings):
    _local_audio_tools()
    from vosk import KaldiRecognizer, Model, SetLogLevel

    SetLogLevel(-1)
    model = Model(model_path=str(model_path))
    recognizer = KaldiRecognizer(model, sample_rate)
    recognizer.SetWords(True)
    return NameRecognizer(recognizer, settings)


class NameListener:
    def __init__(self, settings, model_path):
        self.status = "Starting…"
        self.stopping = threading.Event()
        self.hits = Queue(maxsize=1)
        self.worker = threading.Thread(target=self._listen, args=(settings, model_path), daemon=True)
        self.worker.start()

    def take_hit(self):
        if self.stopping.is_set():
            return False
        try:
            self.hits.get_nowait()
        except Empty:
            return False
        return True

    def stop(self):
        if self.worker.is_alive():
            self.status = "Pausing…"
            self.stopping.set()

    def _listen(self, settings, model_path):
        chunk_queue = Queue(maxsize=8)
        gap = threading.Event()

        def receive(data, _frames, _time, flags):
            if self.stopping.is_set():
                return
            if flags.input_overflow:
                gap.set()
            try:
                chunk_queue.put_nowait(bytes(data))
            except Full:
                gap.set()

        try:
            if not model_path.is_dir():
                self.status = "Speech model is missing. See the name alert setup guide."
                return
            audio = _sounddevice()
            devices = input_devices(audio)
            if settings.device not in devices:
                self.status = "Selected microphone is unavailable."
                return
            device = devices[settings.device]
            sample_rate = int(audio.query_devices(device, "input")["default_samplerate"])
            detector = new_recognizer(model_path, sample_rate, settings)
            if self.stopping.is_set():
                return
            silence_limit = SILENCE_SECONDS * sample_rate * 2
            silent_bytes = 0
            with audio.RawInputStream(device=device, samplerate=sample_rate, channels=1, dtype="int16",
                                      blocksize=max(1, sample_rate // 10), callback=receive):
                if not self.stopping.is_set():
                    self.status = "Listening"
                audio_received = time.monotonic()
                while not self.stopping.is_set():
                    try:
                        chunk = chunk_queue.get(timeout=0.2)
                    except Empty:
                        if time.monotonic() - audio_received >= MICROPHONE_TIMEOUT:
                            self.status = "Microphone stopped sending audio."
                            break
                        continue
                    audio_received = time.monotonic()
                    if gap.is_set():
                        gap.clear()
                        silent_bytes = 0
                        detector.recognizer.Reset()
                        for _ in range(chunk_queue.maxsize):
                            try:
                                chunk_queue.get_nowait()
                            except Empty:
                                break
                        continue
                    if self.stopping.is_set():
                        break
                    silent_bytes = silent_bytes + len(chunk) if chunk.count(0) == len(chunk) else 0
                    self.status = "Listening · no signal" if silent_bytes >= silence_limit else "Listening"
                    if detector.feed(chunk) and not self.stopping.is_set():
                        try:
                            self.hits.put_nowait(True)
                        except Full:
                            pass
        except ImportError:
            self.status = "Recognition tools are missing. See the name alert setup guide."
        except Exception:
            self.status = "Could not use the microphone or speech model. Check the input and try again."
        finally:
            if self.stopping.is_set():
                self.status = "Paused"
