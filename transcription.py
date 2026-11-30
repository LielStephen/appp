import asyncio
import threading
from typing import Callable

from google import genai
from google.genai import types


class TranscriptionService:
    """Streams 16 kHz mono PCM to Gemini Live API transcription."""

    def __init__(
        self,
        api_key: str,
        model: str,
        on_partial: Callable[[str], None],
        on_final: Callable[[str], None],
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.on_partial = on_partial
        self.on_final = on_final
        self.on_error = on_error

        self._stop_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._audio_queue: asyncio.Queue[bytes] | None = None
        self._startup_error: Exception | None = None
        self._current_text = ""
        self._lock = threading.Lock()

    def start(self, timeout: float = 20.0) -> None:
        if self._thread is not None and self._thread.is_alive():
            return

        self._stop_event.clear()
        self._ready_event.clear()
        self._startup_error = None
        self._current_text = ""
        self._thread = threading.Thread(
            target=self._run_thread,
            name="GeminiTranscriptionWorker",
            daemon=True,
        )
        self._thread.start()

        if not self._ready_event.wait(timeout):
            self.stop()
            raise TimeoutError("Timed out while connecting to Gemini Live API.")

        if self._startup_error is not None:
            cause = self._startup_error
            raise RuntimeError(
                f"Could not start Gemini transcription "
                f"({type(cause).__name__}): {cause}"
            ) from cause

    def write_audio(self, pcm_bytes: bytes) -> None:
        with self._lock:
            loop = self._loop
            audio_queue = self._audio_queue

        if loop is None or audio_queue is None or loop.is_closed():
            raise RuntimeError("Gemini transcription is not running.")

        loop.call_soon_threadsafe(audio_queue.put_nowait, pcm_bytes)

    def stop(self) -> None:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join()
        self._thread = None

    def _run_thread(self) -> None:
        try:
            asyncio.run(self._run_session())
        except Exception as exc:
            if not self._ready_event.is_set():
                self._startup_error = exc
                self._ready_event.set()
            elif self.on_error is not None:
                self.on_error(exc)
        finally:
            with self._lock:
                self._loop = None
                self._audio_queue = None
            self._ready_event.set()

    async def _run_session(self) -> None:
        loop = asyncio.get_running_loop()
        audio_queue: asyncio.Queue[bytes] = asyncio.Queue()

        with self._lock:
            self._loop = loop
            self._audio_queue = audio_queue

        client = genai.Client(
            api_key=self.api_key,
            http_options=types.HttpOptions(api_version="v1beta"),
        )
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.TEXT],
            input_audio_transcription=types.AudioTranscriptionConfig(),
        )

        async with client.aio.live.connect(
            model=self.model,
            config=config,
        ) as session:
            self._ready_event.set()
            sender = asyncio.create_task(self._send_audio(session, audio_queue))
            receiver = asyncio.create_task(self._receive_transcripts(session))
            stopper = asyncio.create_task(self._wait_for_stop())

            await stopper
            sender.cancel()
            receiver.cancel()
            await asyncio.gather(sender, receiver, return_exceptions=True)

    async def _send_audio(
        self,
        session,
        audio_queue: asyncio.Queue[bytes],
    ) -> None:
        while True:
            pcm_bytes = await audio_queue.get()
            await session.send_realtime_input(
                audio=types.Blob(
                    data=pcm_bytes,
                    mime_type="audio/pcm;rate=16000",
                )
            )

    async def _receive_transcripts(self, session) -> None:
        async for response in session.receive():
            content = response.server_content
            if content is None:
                continue

            transcription = content.input_transcription
            if transcription is not None and transcription.text:
                self._current_text += transcription.text
                self.on_partial(self._current_text)

            if content.turn_complete and self._current_text.strip():
                final_text = self._current_text.strip()
                self._current_text = ""
                self.on_final(final_text)

    async def _wait_for_stop(self) -> None:
        while not self._stop_event.is_set():
            await asyncio.sleep(0.1)