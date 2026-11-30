import threading
import time
import tkinter as tk
from tkinter import messagebox, scrolledtext, ttk

from answer_engine import AnswerEngine
from audio_capture import AudioCaptureService
from config import AppSettings
from settings_window import SettingsWindow
from transcription import TranscriptionService


BG = "#10131F"
PANEL = "#191E2E"
PANEL_LIGHT = "#222940"
TEXT = "#F2F4FF"
MUTED = "#9AA4BD"
PURPLE = "#9B7BFF"
CYAN = "#50D6D0"
GREEN = "#62D99A"
RED = "#FF7185"
AMBER = "#FFCE6A"
ENTRY = "#131827"
QUERY_PLACEHOLDER = "Type a question for Gemini..."


class AssistantApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Gemini Desktop Assistant")
        self.root.geometry("940x760")
        self.root.minsize(760, 600)
        self.root.configure(bg=BG)
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.98)

        self.settings = AppSettings.load()
        self.answer_engine = self._make_answer_engine()
        self.transcriber: TranscriptionService | None = None
        self.audio_capture: AudioCaptureService | None = None

        self._capturing = False
        self._starting = False
        self._closing = False
        self._debounce_id: str | None = None
        self._audio_monitor_id: str | None = None
        self._pending_query: list[str] = []
        self._answer_generation = 0
        self._last_audio_update = 0.0
        self._activity_running = False

        self._setup_style()
        self._build_ui()

        self.root.bind("<Control-Shift-P>", self._toggle_listening)
        self.root.bind("<Control-Shift-C>", self._clear)
        self.root.protocol("WM_DELETE_WINDOW", self._close)

    def _setup_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            "Audio.Horizontal.TProgressbar",
            troughcolor=PANEL_LIGHT,
            background=CYAN,
            bordercolor=PANEL_LIGHT,
            lightcolor=CYAN,
            darkcolor=CYAN,
        )

    def _build_ui(self) -> None:
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(2, weight=1)
        self.root.rowconfigure(4, weight=1)

        header = tk.Frame(self.root, bg=BG)
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(20, 12))
        header.columnconfigure(0, weight=1)

        tk.Label(
            header,
            text="Gemini Assistant",
            bg=BG,
            fg=TEXT,
            font=("Segoe UI", 22, "bold"),
        ).grid(row=0, column=0, sticky="w")

        tk.Label(
            header,
            text="Live system-audio transcription and AI answers",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 10),
        ).grid(row=1, column=0, sticky="w", pady=(3, 0))

        self.status_badge = tk.Label(
            header,
            text="●  READY",
            bg=PANEL,
            fg=CYAN,
            font=("Segoe UI", 9, "bold"),
            padx=13,
            pady=8,
        )
        self.status_badge.grid(row=0, column=1, rowspan=2, sticky="e")

        toolbar = tk.Frame(self.root, bg=PANEL, padx=14, pady=12)
        toolbar.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 14))
        toolbar.columnconfigure(4, weight=1)

        self.listen_button = tk.Button(
            toolbar,
            text="▶  Start listening",
            command=self._toggle_listening,
            bg=PURPLE,
            fg="#FFFFFF",
            activebackground="#8866F0",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=16,
            pady=9,
            font=("Segoe UI", 10, "bold"),
            cursor="hand2",
        )
        self.listen_button.grid(row=0, column=0, padx=(0, 8))

        self._toolbar_button(toolbar, "Clear", self._clear).grid(
            row=0, column=1, padx=4
        )
        self._toolbar_button(toolbar, "Settings", self._open_settings).grid(
            row=0, column=2, padx=4
        )

        self.level_label = tk.Label(
            toolbar,
            text="AUDIO  0.00000",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        )
        self.level_label.grid(row=0, column=3, padx=(18, 8))

        self.rms_meter = ttk.Progressbar(
            toolbar,
            style="Audio.Horizontal.TProgressbar",
            maximum=0.08,
            length=120,
        )
        self.rms_meter.grid(row=0, column=4, sticky="e")

        self.processing_label = tk.Label(
            toolbar,
            text="IDLE",
            bg=PANEL,
            fg=MUTED,
            font=("Segoe UI", 8, "bold"),
        )
        self.processing_label.grid(row=0, column=5, padx=(14, 6))

        self.activity_bar = ttk.Progressbar(
            toolbar,
            style="Audio.Horizontal.TProgressbar",
            mode="indeterminate",
            length=80,
        )
        self.activity_bar.grid(row=0, column=6, padx=(0, 4))

        self.transcript_text = self._text_card(
            row=2,
            title="LIVE TRANSCRIPT",
            accent=CYAN,
            placeholder="Your transcript will appear here when listening starts.",
        )
        self.answer_text = self._text_card(
            row=4,
            title="GEMINI ANSWER",
            accent=PURPLE,
            placeholder="Answers based on the transcript will appear here.",
        )

        composer = tk.Frame(self.root, bg=PANEL, padx=12, pady=10)
        composer.grid(row=5, column=0, sticky="ew", padx=24, pady=(0, 10))
        composer.columnconfigure(0, weight=1)

        self.query_entry = tk.Entry(
            composer,
            bg=ENTRY,
            fg=MUTED,
            insertbackground=TEXT,
            relief="flat",
            font=("Segoe UI", 10),
        )
        self.query_entry.grid(
            row=0,
            column=0,
            sticky="ew",
            ipady=10,
            padx=(0, 8),
        )
        self.query_entry.insert(0, QUERY_PLACEHOLDER)
        self.query_entry.bind("<FocusIn>", self._query_focus_in)
        self.query_entry.bind("<Return>", self._submit_manual_query)

        tk.Button(
            composer,
            text="Submit  ➤",
            command=self._submit_manual_query,
            bg=PURPLE,
            fg="#FFFFFF",
            activebackground="#8866F0",
            activeforeground="#FFFFFF",
            relief="flat",
            bd=0,
            padx=18,
            pady=9,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        ).grid(row=0, column=1)

        tk.Label(
            self.root,
            text=(
                "Audio is sent to Gemini only while listening is active  ·  "
                "Ctrl+Shift+P to pause/resume"
            ),
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 8),
        ).grid(row=6, column=0, sticky="w", padx=26, pady=(4, 14))

    def _toolbar_button(
        self,
        parent: tk.Widget,
        text: str,
        command,
    ) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            bg=PANEL_LIGHT,
            fg=TEXT,
            activebackground="#303A57",
            activeforeground=TEXT,
            relief="flat",
            bd=0,
            padx=13,
            pady=9,
            font=("Segoe UI", 9),
            cursor="hand2",
        )

    def _text_card(
        self,
        row: int,
        title: str,
        accent: str,
        placeholder: str,
    ) -> scrolledtext.ScrolledText:
        card = tk.Frame(self.root, bg=PANEL, padx=14, pady=12)
        card.grid(row=row, column=0, sticky="nsew", padx=24, pady=(0, 12))
        card.rowconfigure(1, weight=1)
        card.columnconfigure(0, weight=1)

        tk.Label(
            card,
            text=title,
            bg=PANEL,
            fg=accent,
            font=("Segoe UI", 9, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 8))

        text = scrolledtext.ScrolledText(
            card,
            wrap="word",
            bg=ENTRY,
            fg=TEXT,
            insertbackground=TEXT,
            selectbackground="#394566",
            relief="flat",
            bd=0,
            padx=12,
            pady=10,
            font=("Segoe UI", 10),
        )
        text.grid(row=1, column=0, sticky="nsew")
        text.insert("1.0", placeholder)
        text.configure(fg=MUTED)
        text.placeholder = placeholder
        text.has_content = False
        return text

    def _make_answer_engine(self) -> AnswerEngine | None:
        if not self.settings.gemini_api_key:
            return None

        return AnswerEngine(
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_answer_model,
            system_prompt=self.settings.system_prompt,
            context_text=self.settings.context_text,
            history_turns=self.settings.history_turns,
        )

    def _toggle_listening(self, event=None) -> None:
        if self._closing or self._starting:
            return

        if self.audio_capture is None:
            self._start_listening()
        elif self._capturing:
            self._pause_listening()
        else:
            self._resume_listening()

    def _start_listening(self) -> None:
        if not self.settings.gemini_api_key:
            messagebox.showerror(
                "Gemini API key required",
                "Add your Gemini API key in Settings before listening.",
                parent=self.root,
            )
            return

        transcriber = TranscriptionService(
            api_key=self.settings.gemini_api_key,
            model=self.settings.gemini_live_model,
            on_partial=lambda text: self._post_to_ui(self._show_partial, text),
            on_final=lambda text: self._post_to_ui(self._show_final, text),
            on_error=lambda exc: self._post_to_ui(self._show_error, exc),
        )
        capture = AudioCaptureService(
            rms_threshold=self.settings.rms_threshold,
            on_audio=transcriber.write_audio,
            on_rms=lambda rms: self._post_to_ui(self._update_rms, rms),
            on_error=lambda exc: self._post_to_ui(self._show_error, exc),
        )

        self.transcriber = transcriber
        self.audio_capture = capture
        self._starting = True
        self.listen_button.configure(state="disabled", text="Connecting…")
        self._set_status("CONNECTING TO GEMINI", PURPLE)

        threading.Thread(
            target=self._start_services,
            args=(transcriber, capture),
            name="AssistantStartup",
            daemon=True,
        ).start()

    def _start_services(
        self,
        transcriber: TranscriptionService,
        capture: AudioCaptureService,
    ) -> None:
        try:
            transcriber.start()
            capture.start()
        except Exception as exc:
            capture.stop()
            transcriber.stop()
            self._post_to_ui(self._startup_failed, exc)
            return

        self._post_to_ui(self._startup_succeeded)

    def _startup_succeeded(self) -> None:
        self._starting = False
        self._capturing = True
        self.listen_button.configure(state="normal", text="Ⅱ  Pause")
        self._set_status("WAITING FOR SYSTEM AUDIO", MUTED)
        self._set_processing(True)
        self._start_audio_monitor()

    def _startup_failed(self, exc: Exception) -> None:
        self._starting = False
        self._capturing = False
        self.audio_capture = None
        self.transcriber = None
        self._set_processing(False)
        self.listen_button.configure(
            state="normal",
            text="▶  Start listening",
        )
        self._set_status("STARTUP FAILED", RED)
        self._show_error(exc)

    def _pause_listening(self) -> None:
        if self.audio_capture is not None:
            self.audio_capture.stop()

        self._capturing = False
        self._cancel_audio_monitor()
        self._set_processing(False)
        self.listen_button.configure(text="▶  Resume")
        self._set_status("PAUSED", MUTED)

    def _resume_listening(self) -> None:
        if self.audio_capture is None:
            self._start_listening()
            return

        try:
            self.audio_capture.start()
        except Exception as exc:
            self._show_error(exc)
            self._stop_services()
            return

        self._capturing = True
        self.listen_button.configure(text="Ⅱ  Pause")
        self._set_status("WAITING FOR SYSTEM AUDIO", MUTED)
        self._set_processing(True)
        self._start_audio_monitor()

    def _stop_services(self) -> None:
        capture, self.audio_capture = self.audio_capture, None
        transcriber, self.transcriber = self.transcriber, None
        self._capturing = False

        self._cancel_audio_monitor()
        self._set_processing(False)

        if capture is not None:
            capture.stop()
        if transcriber is not None:
            transcriber.stop()

        if not self._closing:
            self.listen_button.configure(
                text="▶  Start listening",
                state="normal",
            )
            self._set_status("READY", CYAN)

    def _show_partial(self, text: str) -> None:
        self._prepare_text(self.transcript_text)
        self.transcript_text.delete("partial_start", "end-1c")
        self.transcript_text.mark_set("partial_start", "end-1c")
        self.transcript_text.insert("end-1c", text, "partial")
        self.transcript_text.see("end")

    def _show_final(self, text: str) -> None:
        text = text.strip()
        if not text:
            return

        self._prepare_text(self.transcript_text)
        self.transcript_text.delete("partial_start", "end-1c")
        self.transcript_text.mark_set("partial_start", "end-1c")
        self.transcript_text.insert("end-1c", f"{text}\n", "final")
        self.transcript_text.see("end")

        self._pending_query.append(text)
        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)

        self._debounce_id = self.root.after(
            self.settings.debounce_ms,
            self._submit_pending_query,
        )

    def _prepare_text(self, widget: scrolledtext.ScrolledText) -> None:
        if widget.has_content:
            return

        widget.delete("1.0", "end")
        widget.configure(fg=TEXT)
        widget.has_content = True
        widget.mark_set("partial_start", "end-1c")
        widget.mark_gravity("partial_start", "left")
        widget.tag_configure("partial", foreground=MUTED)
        widget.tag_configure("final", foreground=TEXT)

    def _submit_pending_query(self) -> None:
        self._debounce_id = None
        query = " ".join(self._pending_query).strip()
        self._pending_query.clear()

        if query:
            self._submit_query(query)

    def _query_focus_in(self, event=None) -> None:
        if self.query_entry.get() == QUERY_PLACEHOLDER:
            self.query_entry.delete(0, "end")
            self.query_entry.configure(fg=TEXT)

    def _submit_manual_query(self, event=None) -> str:
        query = self.query_entry.get().strip()
        if not query or query == QUERY_PLACEHOLDER:
            return "break"

        self.query_entry.delete(0, "end")
        self._submit_query(query)
        return "break"

    def _submit_query(self, query: str) -> None:
        if self.answer_engine is None:
            self.answer_engine = self._make_answer_engine()

        if self.answer_engine is None:
            self._show_error(
                RuntimeError("Add your Gemini API key in Settings to get answers.")
            )
            return

        self._answer_generation += 1
        generation = self._answer_generation
        engine = self.answer_engine

        self._prepare_text(self.answer_text)
        self.answer_text.insert("end", f"YOU  ·  {query}\n", "question")
        self.answer_text.insert("end", "GEMINI  ·  ", "answer_label")
        self.answer_text.tag_configure("question", foreground=CYAN, spacing1=8)
        self.answer_text.tag_configure(
            "answer_label",
            foreground=PURPLE,
            spacing1=6,
        )
        self.answer_text.see("end")
        self._set_status("THINKING", PURPLE)

        threading.Thread(
            target=self._request_answer,
            args=(generation, query, engine),
            name="AnswerWorker",
            daemon=True,
        ).start()

    def _request_answer(
        self,
        generation: int,
        query: str,
        engine: AnswerEngine,
    ) -> None:
        try:
            engine.stream_answer(
                query,
                lambda token: self._post_to_ui(
                    self._append_answer_token,
                    generation,
                    token,
                ),
            )
            self._post_to_ui(self._answer_finished, generation)
        except Exception as exc:
            self._post_to_ui(self._answer_failed, generation, exc)

    def _append_answer_token(self, generation: int, token: str) -> None:
        if generation != self._answer_generation:
            return

        self._prepare_text(self.answer_text)
        self.answer_text.insert("end", token)
        self.answer_text.see("end")

    def _answer_finished(self, generation: int) -> None:
        if generation != self._answer_generation:
            return

        self.answer_text.insert("end", "\n\n")
        self.answer_text.see("end")
        self._set_status("READY", CYAN)

    def _answer_failed(self, generation: int, exc: Exception) -> None:
        if generation != self._answer_generation:
            return

        self.answer_text.insert("end", f"\nAnswer error: {exc}\n\n")
        self.answer_text.see("end")
        self._set_status("ANSWER ERROR", RED)

    def _update_rms(self, rms: float) -> None:
        self._last_audio_update = time.monotonic()
        self.rms_meter["value"] = min(max(rms, 0.0), 0.08)
        self.level_label.configure(text=f"AUDIO  {rms:.5f}")

        if rms >= self.settings.rms_threshold:
            self._set_status("CAPTURING AUDIO", GREEN)
        else:
            self._set_status("SIGNAL BELOW GATE", AMBER)

    def _set_status(self, text: str, color: str) -> None:
        self.status_badge.configure(text=f"●  {text}", fg=color)

    def _set_processing(self, active: bool) -> None:
        if active and not self._activity_running:
            self.activity_bar.start(12)
            self._activity_running = True
            self.processing_label.configure(text="ACTIVE", fg=GREEN)
        elif not active and self._activity_running:
            self.activity_bar.stop()
            self._activity_running = False
            self.processing_label.configure(text="IDLE", fg=MUTED)

    def _start_audio_monitor(self) -> None:
        self._last_audio_update = time.monotonic()
        self._cancel_audio_monitor()
        self._audio_monitor_id = self.root.after(
            1500,
            self._check_audio_activity,
        )

    def _check_audio_activity(self) -> None:
        self._audio_monitor_id = None
        if self._closing or not self._capturing:
            return

        if time.monotonic() - self._last_audio_update > 3:
            self._set_status("NO AUDIO DATA — CHECK OUTPUT", RED)

        self._audio_monitor_id = self.root.after(
            1500,
            self._check_audio_activity,
        )

    def _cancel_audio_monitor(self) -> None:
        if self._audio_monitor_id is not None:
            self.root.after_cancel(self._audio_monitor_id)
            self._audio_monitor_id = None

    def _show_error(self, exc: Exception) -> None:
        if self._closing:
            return

        self._set_status("ERROR", RED)
        messagebox.showerror("Assistant error", str(exc), parent=self.root)

    def _clear(self, event=None) -> None:
        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)
            self._debounce_id = None

        self._pending_query.clear()
        self._answer_generation += 1

        for widget in (self.transcript_text, self.answer_text):
            widget.delete("1.0", "end")
            widget.insert("1.0", widget.placeholder)
            widget.configure(fg=MUTED)
            widget.has_content = False

        if self.answer_engine is not None:
            self.answer_engine.clear_history()

        if self.query_entry.get() != QUERY_PLACEHOLDER:
            self.query_entry.delete(0, "end")
            self.query_entry.insert(0, QUERY_PLACEHOLDER)
            self.query_entry.configure(fg=MUTED)

    def _open_settings(self) -> None:
        SettingsWindow(self.root, self.settings, self._apply_settings)

    def _apply_settings(self, settings: AppSettings) -> None:
        self._stop_services()
        self.settings = settings
        self.answer_engine = self._make_answer_engine()
        self._set_status("SETTINGS SAVED", CYAN)

    def _post_to_ui(self, callback, *args) -> None:
        if self._closing:
            return

        try:
            self.root.after(0, callback, *args)
        except tk.TclError:
            pass

    def _close(self) -> None:
        if self._closing:
            return

        self._closing = True

        if self._debounce_id is not None:
            self.root.after_cancel(self._debounce_id)
            self._debounce_id = None

        self._cancel_audio_monitor()
        self._set_processing(False)

        threading.Thread(
            target=self._shutdown_then_destroy,
            name="AssistantShutdown",
            daemon=True,
        ).start()

    def _shutdown_then_destroy(self) -> None:
        capture, self.audio_capture = self.audio_capture, None
        transcriber, self.transcriber = self.transcriber, None

        if capture is not None:
            capture.stop()
        if transcriber is not None:
            transcriber.stop()

        try:
            self.root.after(0, self.root.destroy)
        except tk.TclError:
            pass


def main() -> None:
    root = tk.Tk()
    AssistantApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()