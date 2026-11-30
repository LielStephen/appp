import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any


_APPDATA = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
SETTINGS_PATH = _APPDATA / "RealTimeAssistant" / "settings.json"


@dataclass
class AppSettings:
    gemini_api_key: str = ""
    gemini_live_model: str = "gemini-3.8-live"
    gemini_answer_model: str = "gemini-2.5-flash"

    system_prompt: str = "Answer questions based on the provided transcript and context."
    context_text: str = ""

    rms_threshold: float = 0.015
    debounce_ms: int = 1200
    history_turns: int = 4

    @classmethod
    def load(cls, path: Path = SETTINGS_PATH) -> "AppSettings":
        if not path.exists():
            return cls()

        with path.open("r", encoding="utf-8") as settings_file:
            data: Any = json.load(settings_file)

        if not isinstance(data, dict):
            raise ValueError(f"Settings file must contain a JSON object: {path}")

        valid_fields = {field.name for field in fields(cls)}
        values = {key: value for key, value in data.items() if key in valid_fields}
        return cls(**values)

    def save(self, path: Path = SETTINGS_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as settings_file:
            json.dump(asdict(self), settings_file, indent=2, ensure_ascii=False)
            settings_file.write("\n")