# Real-Time Assistant

A Windows desktop app that transcribes system audio using Gemini Live API and streams answers using Gemini. Listening begins only when you press **Start Listening**; the status bar indicates when system audio is being sent to Gemini.

The app does not scrape websites or sessions, bypass security controls, or automatically read or send clipboard contents. Text in **Context Text** is entered explicitly in Settings. The Gemini API key is saved in `%APPDATA%\RealTimeAssistant\settings.json` as plaintext, so protect that file.

## Requirements

- Windows
- Python 3.10 or later
- A Gemini API key with access to the configured Live and answer models
- A Windows playback device

## Install and run

Open PowerShell in this folder and run:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

## Configure

1. Open **Settings**.
2. Enter your Gemini API key.
3. Set the Gemini Live and answer model names if needed.
4. Optionally edit the system prompt and provide context text.
5. Press **Save**, then **Start Listening**.

While listening, audio from the default playback device is sent to Gemini for transcription. Debounced transcript text and configured context are sent to Gemini to generate answers. Only capture and process audio when you have permission to do so.

Use **Pause** to stop audio capture temporarily, **Resume** to continue, and **Clear** to clear the display and conversation history. `Ctrl+Shift+P` toggles listening; `Ctrl+Shift+C` clears the display.