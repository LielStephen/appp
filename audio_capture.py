import queue
import threading
import time
from math import gcd
from typing import Callable

import numpy as np
import pyaudiowpatch as pyaudio
from scipy.signal import resample_poly


class AudioCaptureService:
    """Captures microphone and WASAPI loopback audio as 16 kHz mono PCM."""

    TARGET_RATE = 16_000
    FRAME_SECONDS = 0.02
    SILENCE_HANGOVER_SECONDS = 0.8

    def __init__(
        self,
        rms_threshold: float,
        on_audio: Callable[[bytes], None],
        on_rms: Callable[[float], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self.rms_threshold = rms_threshold
        self.on_audio = on_audio
        self.on_rms = on_rms
        self.on_error = on_error

        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._audio: pyaudio.PyAudio | None = None
        self._streams: list = []
        self._queues: dict[str, queue.Queue[tuple[np.ndarray, float]]] = {
            "system": queue.Queue(maxsize=32),
            "microphone": queue.Queue(maxsize=32),
        }
        self._last_voice_time = 0.0
        self._callback_error: Exception | None = None
        self._lock = threading.Lock()
        self.dropped_frames = 0

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return

        self._stop_event.clear()
        self._callback_error = None
        self._last_voice_time = 0.0
        self._queues = {
            "system": queue.Queue(maxsize=32),
            "microphone": queue.Queue(maxsize=32),
        }

        try:
            self._audio = pyaudio.PyAudio()

            loopback = self._audio.get_default_wasapi_loopback()
            if loopback is None:
                raise RuntimeError("No default WASAPI loopback device was found.")

            microphone = self._audio.get_default_input_device_info()
            if microphone is None:
                raise RuntimeError("No default microphone input device was found.")

            self._open_source("system", loopback)
            self._open_source("microphone", microphone)

            self._worker = threading.Thread(
                target=self._mix_audio,
                name="AudioMixerWorker",
                daemon=True,
            )
            self._worker.start()

            for stream in self._streams:
                stream.start_stream()

        except Exception:
            self.stop()
            raise

    def _open_source(self, source: str, device: dict) -> None:
        if self._audio is None:
            raise RuntimeError("Audio device is not initialized.")

        sample_rate = int(device["defaultSampleRate"])
        max_channels = int(device.get("maxInputChannels", 0))
        channels = min(max_channels, 2)

        if sample_rate <= 0 or channels < 1:
            raise RuntimeError(f"Invalid {source} audio device configuration.")

        frames_per_buffer = max(256, round(sample_rate * self.FRAME_SECONDS))

        stream = self._audio.open(
            format=pyaudio.paInt16,
            channels=channels,
            rate=sample_rate,
            input=True,
            input_device_index=int(device["index"]),
            frames_per_buffer=frames_per_buffer,
            stream_callback=self._make_callback(source, sample_rate, channels),
        )
        self._streams.append(stream)

    def _make_callback(self, source: str, sample_rate: int, channels: int):
        def callback(in_data, frame_count, time_info, status_flags):
            if self._stop_event.is_set():
                return (None, pyaudio.paComplete)

            try:
                samples = np.frombuffer(in_data, dtype=np.int16)
                if samples.size % channels:
                    raise ValueError(
                        f"{source} audio frame does not match its channel count."
                    )

                channel_data = samples.reshape(-1, channels)
                mono = channel_data.astype(np.float32).mean(axis=1) / 32768.0
                rms = (
                    float(np.sqrt(np.mean(np.square(mono))))
                    if mono.size
                    else 0.0
                )

                divisor = gcd(sample_rate, self.TARGET_RATE)
                resampled = resample_poly(
                    mono,
                    self.TARGET_RATE // divisor,
                    sample_rate // divisor,
                ).astype(np.float32)

                try:
                    self._queues[source].put_nowait((resampled, rms))
                except queue.Full:
                    with self._lock:
                        self.dropped_frames += 1

                return (None, pyaudio.paContinue)

            except Exception as exc:
                with self._lock:
                    self._callback_error = exc
                self._stop_event.set()
                return (None, pyaudio.paAbort)

        return callback

    def _next_frame(
        self,
        source: str,
    ) -> tuple[np.ndarray, float]:
        expected_samples = round(self.TARGET_RATE * self.FRAME_SECONDS)

        try:
            samples, rms = self._queues[source].get(timeout=0.03)
        except queue.Empty:
            return np.zeros(expected_samples, dtype=np.float32), 0.0

        if samples.size < expected_samples:
            samples = np.pad(samples, (0, expected_samples - samples.size))
        elif samples.size > expected_samples:
            samples = samples[:expected_samples]

        return samples, rms

    def _mix_audio(self) -> None:
        expected_samples = round(self.TARGET_RATE * self.FRAME_SECONDS)

        while not self._stop_event.is_set():
            system_audio, system_rms = self._next_frame("system")
            microphone_audio, microphone_rms = self._next_frame("microphone")

            system_active = system_rms >= self.rms_threshold
            microphone_active = microphone_rms >= self.rms_threshold

            if system_active and microphone_active:
                mixed = (system_audio + microphone_audio) * 0.5
            elif system_active:
                mixed = system_audio
            elif microphone_active:
                mixed = microphone_audio
            else:
                mixed = np.zeros(expected_samples, dtype=np.float32)

            rms = (
                float(np.sqrt(np.mean(np.square(mixed))))
                if mixed.size
                else 0.0
            )
            now = time.monotonic()

            if rms >= self.rms_threshold:
                self._last_voice_time = now
                audio_to_send = mixed
            elif (
                self._last_voice_time
                and now - self._last_voice_time <= self.SILENCE_HANGOVER_SECONDS
            ):
                # Send silence briefly so Gemini can detect the end of speech.
                audio_to_send = np.zeros(expected_samples, dtype=np.float32)
            else:
                audio_to_send = None

            try:
                if self.on_rms is not None:
                    self.on_rms(rms)

                if audio_to_send is not None:
                    pcm = np.clip(
                        np.rint(audio_to_send * 32768.0),
                        -32768,
                        32767,
                    ).astype(np.int16)
                    self.on_audio(pcm.tobytes())

            except Exception as exc:
                self._stop_event.set()
                if self.on_error is not None:
                    self.on_error(exc)
                return

        with self._lock:
            callback_error = self._callback_error

        if callback_error is not None and self.on_error is not None:
            self.on_error(callback_error)

    def stop(self) -> None:
        self._stop_event.set()

        streams, self._streams = self._streams, []
        for stream in streams:
            try:
                if stream.is_active():
                    stream.stop_stream()
                stream.close()
            except Exception as exc:
                if self.on_error is not None:
                    self.on_error(exc)

        audio, self._audio = self._audio, None
        if audio is not None:
            audio.terminate()

        worker, self._worker = self._worker, None
        if worker is not None and worker is not threading.current_thread():
            worker.join()