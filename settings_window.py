import tkinter as tk
from tkinter import messagebox
from typing import Callable

from config import AppSettings


BG = "#1E1E1E"
FG = "#DDDDDD"
ENTRY_BG = "#2B2B2B"
ACCENT = "#3A78A1"


class SettingsWindow(tk.Toplevel):
    def __init__(
        self,
        parent: tk.Misc,
        settings: AppSettings,
        on_save: Callable[[AppSettings], None],
    ) -> None:
        super().__init__(parent)
        self.title("Settings")
        self.configure(bg=BG)
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        self._on_save = on_save
        self._entries: dict[str, tk.Entry] = {}
        self._text_widgets: dict[str, tk.Text] = {}

        self._build_form(settings)
        self.protocol("WM_DELETE_WINDOW", self.destroy)

    def _build_form(self, settings: AppSettings) -> None:
        self.columnconfigure(1, weight=1)

        fields = [
            ("gemini_api_key", "Gemini API Key", settings.gemini_api_key, True),
            ("gemini_live_model", "Gemini Live Model", settings.gemini_live_model, False),
            ("gemini_answer_model", "Gemini Answer Model", settings.gemini_answer_model, False),
            ("rms_threshold", "RMS Threshold", str(settings.rms_threshold), False),
            ("debounce_ms", "Debounce MS", str(settings.debounce_ms), False),
            ("history_turns", "History Turns", str(settings.history_turns), False),
        ]

        row = 0
        for key, label_text, value, secret in fields:
            tk.Label(self, text=label_text, bg=BG, fg=FG, anchor="w").grid(
                row=row, column=0, padx=10, pady=5, sticky="w"
            )
            entry = tk.Entry(
                self,
                bg=ENTRY_BG,
                fg=FG,
                insertbackground=FG,
                relief="flat",
                show="*" if secret else "",
            )
            entry.insert(0, value)
            entry.grid(row=row, column=1, padx=10, pady=5, sticky="ew")
            self._entries[key] = entry
            row += 1

        text_fields = [
            ("system_prompt", "System Prompt", settings.system_prompt, 4),
            ("context_text", "Context Text", settings.context_text, 6),
        ]
        for key, label_text, value, height in text_fields:
            tk.Label(self, text=label_text, bg=BG, fg=FG, anchor="nw").grid(
                row=row, column=0, padx=10, pady=5, sticky="nw"
            )
            text = tk.Text(
                self,
                height=height,
                wrap="word",
                bg=ENTRY_BG,
                fg=FG,
                insertbackground=FG,
                relief="flat",
            )
            text.insert("1.0", value)
            text.grid(row=row, column=1, padx=10, pady=5, sticky="ew")
            self._text_widgets[key] = text
            row += 1

        buttons = tk.Frame(self, bg=BG)
        buttons.grid(row=row, column=0, columnspan=2, padx=10, pady=12, sticky="e")

        tk.Button(
            buttons,
            text="Save",
            command=self._save,
            bg=ACCENT,
            fg=FG,
            activebackground=ACCENT,
            activeforeground=FG,
            relief="flat",
            padx=14,
        ).pack(side="left", padx=(0, 8))
        tk.Button(
            buttons,
            text="Cancel",
            command=self.destroy,
            bg=ENTRY_BG,
            fg=FG,
            activebackground=ENTRY_BG,
            activeforeground=FG,
            relief="flat",
            padx=14,
        ).pack(side="left")

    def _save(self) -> None:
        try:
            settings = AppSettings(
                gemini_api_key=self._entries["gemini_api_key"].get().strip(),
                gemini_live_model=self._entries["gemini_live_model"].get().strip(),
                gemini_answer_model=self._entries["gemini_answer_model"].get().strip(),
                system_prompt=self._text_widgets["system_prompt"].get("1.0", "end-1c"),
                context_text=self._text_widgets["context_text"].get("1.0", "end-1c"),
                rms_threshold=float(self._entries["rms_threshold"].get()),
                debounce_ms=int(self._entries["debounce_ms"].get()),
                history_turns=int(self._entries["history_turns"].get()),
            )
            if not 0 <= settings.rms_threshold <= 1:
                raise ValueError("RMS Threshold must be between 0 and 1.")
            if settings.debounce_ms < 0 or settings.history_turns < 0:
                raise ValueError("Debounce MS and History Turns cannot be negative.")

            settings.save()
            self._on_save(settings)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Could not save settings", str(exc), parent=self)
            return

        self.destroy()