from collections import deque
from threading import Lock
from typing import Callable

from google import genai
from google.genai import types


class AnswerEngine:
    """Streams Gemini responses and retains the most recent conversation turns."""

    def __init__(
        self,
        api_key: str,
        model: str,
        system_prompt: str,
        context_text: str,
        history_turns: int,
    ) -> None:
        if history_turns < 0:
            raise ValueError("history_turns cannot be negative.")

        self.client = genai.Client(api_key=api_key)
        self.model = model
        self.system_prompt = system_prompt
        self.context_text = context_text
        self._history: deque[tuple[str, str]] = deque(maxlen=history_turns)
        self._lock = Lock()

    def stream_answer(self, query: str, on_token: Callable[[str], None]) -> str:
        """Stream response tokens through on_token and return the complete answer."""
        query = query.strip()
        if not query:
            return ""

        with self._lock:
            contents: list[types.Content] = []
            for user_turn, assistant_turn in self._history:
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part(text=user_turn)],
                    )
                )
                contents.append(
                    types.Content(
                        role="model",
                        parts=[types.Part(text=assistant_turn)],
                    )
                )

            prompt = query
            if self.context_text.strip():
                prompt = f"User-provided context:\n{self.context_text}\n\nQuestion:\n{query}"

            contents.append(
                types.Content(role="user", parts=[types.Part(text=prompt)])
            )

            parts: list[str] = []
            stream = self.client.models.generate_content_stream(
                model=self.model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=self.system_prompt
                ),
            )

            for chunk in stream:
                token = chunk.text
                if token:
                    parts.append(token)
                    on_token(token)

            answer = "".join(parts)
            self._history.append((query, answer))
            return answer

    def clear_history(self) -> None:
        with self._lock:
            self._history.clear()