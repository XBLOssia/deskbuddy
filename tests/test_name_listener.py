import json
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, Mock, patch

from deskbuddy.name_listener import NameAlertSettings, NameListener, NameRecognizer


class NameListenerTest(unittest.TestCase):
    def test_only_final_whole_phrase_with_confidence_and_outside_decoy(self):
        now = [0]
        backend = Mock()
        settings = NameAlertSettings(name="Alex Kim", decoys=("Ask Alex Kim",), cooldown=20)
        detector = NameRecognizer(backend, settings, clock=lambda: now[0])

        def feed(text, confidence=0.95, final=True):
            backend.AcceptWaveform.return_value = final
            backend.Result.return_value = json.dumps(
                {"result": [{"word": word, "conf": confidence} for word in text.split()]}
            )
            return detector.feed(b"fake audio")

        self.assertFalse(feed("alex kim", final=False))
        backend.Result.assert_not_called()
        self.assertFalse(feed("alexis kim"))
        self.assertFalse(feed("alex kim", confidence=0.69))
        self.assertFalse(feed("ask alex kim"))
        self.assertTrue(feed("ask alex kim hello alex kim"))
        now[0] = 19
        self.assertFalse(feed("alex kim"))
        now[0] = 20
        self.assertTrue(feed("alex kim"))

    def test_settings_round_trip_and_do_not_persist_listening(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "name-alert.json"
            self.assertEqual(NameAlertSettings.read(path).name, "")
            settings = NameAlertSettings(name="Alex", decoys=("All acts",), confidence=75, cooldown=0)
            settings.save(path)
            self.assertEqual(NameAlertSettings.read(path), settings)
            self.assertEqual(set(json.loads(path.read_bytes())),
                             {"name", "decoys", "device", "confidence", "cooldown"})

    def test_pause_releases_stream_and_discards_unhandled_hit(self):
        fed = Event()
        released = Event()
        audio = Mock()
        audio.query_devices.side_effect = lambda *args: {"default_samplerate": 16000} if args else []
        detector = Mock()

        def feed(chunk):
            fed.set()
            return True

        detector.feed.side_effect = feed

        class Stream:
            def __init__(self, callback, **_):
                self.callback = callback

            def __enter__(self):
                self.callback(b"\0\0", 1, None, SimpleNamespace(input_overflow=False))
                return self

            def __exit__(self, *_):
                released.set()

        audio.RawInputStream.side_effect = Stream
        with TemporaryDirectory() as directory, patch(
                "deskbuddy.name_listener._sounddevice", return_value=audio), patch(
                "deskbuddy.name_listener.new_recognizer", return_value=detector):
            listener = NameListener(NameAlertSettings(name="Alex"), Path(directory))
            try:
                self.assertTrue(fed.wait(timeout=2))
                self.assertEqual(listener.status, "Listening")
            finally:
                listener.stop()
                listener.worker.join(timeout=2)
            self.assertTrue(released.is_set())
            self.assertFalse(listener.worker.is_alive())
            self.assertEqual(listener.status, "Paused")
            self.assertFalse(listener.take_hit())

    def test_digital_silence_is_reported_and_listening_recovers(self):
        callbacks = Queue()
        processed = Queue()
        audio = MagicMock()
        audio.query_devices.side_effect = lambda *args: {"default_samplerate": 10} if args else []
        stream = audio.RawInputStream.return_value
        stream.__enter__.side_effect = lambda: callbacks.put(audio.RawInputStream.call_args.kwargs["callback"])
        detector = Mock()
        detector.feed.side_effect = lambda chunk: processed.put(chunk) or False
        flags = SimpleNamespace(input_overflow=False)
        with TemporaryDirectory() as directory, patch(
                "deskbuddy.name_listener._sounddevice", return_value=audio), patch(
                "deskbuddy.name_listener.new_recognizer", return_value=detector):
            listener = NameListener(NameAlertSettings(name="Alex"), Path(directory))
            try:
                receive = callbacks.get(timeout=2)
                for chunk, status in (
                    (bytes(58), "Listening"),
                    (bytes(2), "Listening · no signal"),
                    (b"\0\1", "Listening"),
                    (bytes(2), "Listening"),
                ):
                    receive(chunk, len(chunk) // 2, None, flags)
                    self.assertEqual(processed.get(timeout=2), chunk)
                    self.assertEqual(listener.status, status)
                self.assertFalse(listener.take_hit())
            finally:
                listener.stop()
                listener.worker.join(timeout=2)

    def test_stalled_microphone_closes_without_automatically_reopening(self):
        audio = MagicMock()
        audio.query_devices.side_effect = lambda *args: {"default_samplerate": 16000} if args else []
        detector = Mock()
        with TemporaryDirectory() as directory, patch(
                "deskbuddy.name_listener._sounddevice", return_value=audio), patch(
                "deskbuddy.name_listener.new_recognizer", return_value=detector), patch(
                "deskbuddy.name_listener.MICROPHONE_TIMEOUT", 0):
            listener = NameListener(NameAlertSettings(name="Alex"), Path(directory))
            try:
                listener.worker.join(timeout=2)
                self.assertFalse(listener.worker.is_alive())
                self.assertEqual(listener.status, "Microphone stopped sending audio.")
                self.assertFalse(listener.take_hit())
                audio.RawInputStream.assert_called_once()
                audio.RawInputStream.return_value.__exit__.assert_called_once()
                detector.feed.assert_not_called()
            finally:
                listener.stop()
                listener.worker.join(timeout=2)
