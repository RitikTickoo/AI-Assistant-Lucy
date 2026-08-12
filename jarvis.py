
import os
import asyncio
import tempfile
import uuid
import base64
import io
import json
import ctypes
import queue
import threading
import re
import time
import webbrowser
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus
import urllib.request
import urllib.error
from difflib import SequenceMatcher

import speech_recognition as sr
import pyttsx3
import pyautogui


try:
    import websocket
except ImportError:
    websocket = None

try:
    import pyaudio
except ImportError:
    pyaudio = None

try:
    import openai as openai_pkg
    from openai import OpenAI, AsyncOpenAI
except ImportError:
    openai_pkg = None
    OpenAI = None
    AsyncOpenAI = None


WAKE_WORD = "lucy"
WAKE_ALIASES = {"lucy", "lucie", "luci", "luc", "loosey", "lussy"}
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1-mini")
LUCY_STT_MODEL = os.environ.get("LUCY_STT_MODEL", "gpt-4o-transcribe")
LUCY_REALTIME_MODEL = os.environ.get("LUCY_REALTIME_MODEL", "gpt-realtime-2.1")
LUCY_REALTIME_VOICE = os.environ.get("LUCY_REALTIME_VOICE", "marin")
LUCY_REALTIME_SPEED = float(os.environ.get("LUCY_REALTIME_SPEED", "1.00"))
LUCY_DEEP_MODEL = os.environ.get("LUCY_DEEP_MODEL", "gpt-5.6-sol")
LUCY_LIVE_MODEL_NAME = "GPT-Realtime-2.1"
LUCY_DEEP_MODEL_NAME = "GPT-5.6 Sol"
BACKGROUND_RESULTS = queue.Queue()
BACKGROUND_STATE = {"running": False, "topic": "", "started_at": None}
BACKGROUND_LOCK = threading.Lock()

engine = pyttsx3.init()
engine.setProperty("rate", 185)

def choose_female_voice():
    """Prefer a female Windows voice if one is installed."""
    voices = engine.getProperty("voices") or []

    preferred_keywords = (
        "zira", "aria", "jenny", "hazel", "susan",
        "female", "samantha", "victoria"
    )

    # First try well-known female voice names/labels.
    for keyword in preferred_keywords:
        for voice in voices:
            identity = f"{getattr(voice, 'name', '')} {getattr(voice, 'id', '')}".lower()
            if keyword in identity:
                engine.setProperty("voice", voice.id)
                print(f"LUCY FALLBACK VOICE: {getattr(voice, 'name', voice.id)}")
                return

    # Windows commonly lists another voice after the default one.
    # Use it as a fallback only when no labelled female voice was found.
    if len(voices) > 1:
        engine.setProperty("voice", voices[1].id)
        print(f"LUCY FALLBACK VOICE: {getattr(voices[1], 'name', voices[1].id)}")
    elif voices:
        print(f"LUCY FALLBACK VOICE: {getattr(voices[0], 'name', voices[0].id)}")
        print("No separate female voice was detected; using the installed default.")

choose_female_voice()

recognizer = sr.Recognizer()
recognizer.dynamic_energy_threshold = False
recognizer.dynamic_energy_adjustment_damping = 0.15
recognizer.dynamic_energy_ratio = 1.35
recognizer.pause_threshold = 0.80
recognizer.phrase_threshold = 0.30
recognizer.non_speaking_duration = 0.45

MIC_MISS_COUNT = 0
CONVERSATION_ACTIVE = False


def recalibrate_microphone(duration=0.7):
    """Recalibrate without allowing Lucy to become too sensitive or too deaf."""
    global MIC_MISS_COUNT

    try:
        with sr.Microphone() as source:
            print("MIC: recalibrating...")
            recognizer.adjust_for_ambient_noise(source, duration=duration)

        # Keep a narrow, practical range for this laptop.
        recognizer.energy_threshold = min(
            max(145, recognizer.energy_threshold),
            260
        )
        recognizer.dynamic_energy_threshold = False
        MIC_MISS_COUNT = 0
        print(f"MIC ENERGY THRESHOLD: {recognizer.energy_threshold:.0f}")
    except Exception as exc:
        print("MIC RECALIBRATION ERROR:", repr(exc))




def play_mp3_native(mp3_path: Path):
    """
    Play an MP3 using Windows MCI (winmm.dll).

    No PowerShell MediaPlayer, no external player, no notification beep,
    and no extra Python package is required.
    """
    winmm = ctypes.windll.winmm
    alias = f"lucy_{uuid.uuid4().hex[:10]}"

    def mci(command: str, return_chars: int = 512):
        buffer = ctypes.create_unicode_buffer(return_chars)
        error = winmm.mciSendStringW(command, buffer, return_chars, 0)

        if error:
            error_text = ctypes.create_unicode_buffer(512)
            winmm.mciGetErrorStringW(error, error_text, 512)
            raise RuntimeError(
                f"MCI error {error}: {error_text.value} | command={command}"
            )

        return buffer.value.strip()

    # MCI is happiest with an absolute Windows path.
    path = str(Path(mp3_path).resolve())

    try:
        # mpegvideo is the Windows MCI device commonly used for MP3 playback.
        mci(f'open "{path}" type mpegvideo alias {alias}')
        mci(f"setaudio {alias} volume to 1000")
        mci(f"play {alias}")

        # Poll instead of using "play ... wait". This keeps Python responsive
        # to Ctrl+C while still preventing Lucy from listening to herself.
        started = time.perf_counter()

        while True:
            mode = mci(f"status {alias} mode").lower()

            if mode not in {"playing", "seeking"}:
                break

            if time.perf_counter() - started > 90:
                raise TimeoutError("Native MP3 playback exceeded 90 seconds.")

            time.sleep(0.05)

    finally:
        try:
            winmm.mciSendStringW(f"stop {alias}", None, 0, 0)
        except Exception:
            pass

        try:
            winmm.mciSendStringW(f"close {alias}", None, 0, 0)
        except Exception:
            pass


def speak(text: str):
    """
    Lucy's voice.

    Primary:
      OpenAI gpt-4o-mini-tts -> Marin -> MP3 -> Windows MCI.

    Fallback:
      Native Windows female voice.
    """
    text = str(text).strip()
    if not text:
        return

    print(f"LUCY: {text}")
    started = time.perf_counter()
    api_key = os.environ.get("OPENAI_API_KEY")

    if api_key:
        speech_path = Path(tempfile.gettempdir()) / (
            f"lucy_{uuid.uuid4().hex}.mp3"
        )

        try:
            payload = {
                "model": "gpt-4o-mini-tts",
                "voice": "marin",
                "input": text,
                "instructions": (
                    "Speak as Lucy, an adult woman with a warm, feminine, mature, "
                    "natural and attractive voice. Sound relaxed, confident, personable, "
                    "and subtly playful. Use natural rhythm, realistic pauses and emotional "
                    "variation. Never sound robotic, theatrical, breathy, or like customer service."
                ),
                "response_format": "mp3",
                "speed": 0.98,
            }

            req = urllib.request.Request(
                "https://api.openai.com/v1/audio/speech",
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "audio/mpeg",
                },
                method="POST",
            )

            with urllib.request.urlopen(req, timeout=45) as response:
                audio_bytes = response.read()

            print(f"TTS MP3 BYTES: {len(audio_bytes)}")

            if len(audio_bytes) < 1000:
                raise RuntimeError("OpenAI returned an unexpectedly small MP3.")

            looks_like_mp3 = (
                audio_bytes[:3] == b"ID3"
                or (
                    len(audio_bytes) >= 2
                    and audio_bytes[0] == 0xFF
                    and (audio_bytes[1] & 0xE0) == 0xE0
                )
            )

            if not looks_like_mp3:
                raise RuntimeError(
                    "OpenAI response does not look like an MP3. "
                    f"First bytes: {audio_bytes[:16]!r}"
                )

            speech_path.write_bytes(audio_bytes)

            # Native Windows playback; no PowerShell MediaPlayer.
            play_mp3_native(speech_path)

            print(
                f"VOICE TIME: {time.perf_counter() - started:.2f}s "
                "[OpenAI Marin / native MP3]"
            )
            return

        except KeyboardInterrupt:
            print("VOICE: playback interrupted.")
            raise

        except Exception as exc:
            print("OPENAI NATURAL VOICE ERROR:", repr(exc))

        finally:
            try:
                speech_path.unlink(missing_ok=True)
            except Exception:
                pass

    # -------------------------------------------------
    # Windows female fallback
    # -------------------------------------------------
    print("VOICE: using Windows female fallback.")

    env = os.environ.copy()
    env["LUCY_SPEECH_TEXT"] = text

    ps_script = r"""
Add-Type -AssemblyName System.Speech
$speaker = New-Object System.Speech.Synthesis.SpeechSynthesizer
$speaker.Volume = 100
$speaker.Rate = 1

$voices = $speaker.GetInstalledVoices()

$zira = $voices |
    Where-Object { $_.VoiceInfo.Name -match 'Zira' } |
    Select-Object -First 1

if ($zira) {
    $speaker.SelectVoice($zira.VoiceInfo.Name)
}
else {
    $female = $voices |
        Where-Object { $_.VoiceInfo.Gender -eq 'Female' } |
        Select-Object -First 1

    if ($female) {
        $speaker.SelectVoice($female.VoiceInfo.Name)
    }
}

$speaker.Speak($env:LUCY_SPEECH_TEXT)
$speaker.Dispose()
"""

    try:
        encoded = base64.b64encode(
            ps_script.encode("utf-16le")
        ).decode("ascii")

        result = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy", "Bypass",
                "-EncodedCommand", encoded,
            ],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60,
        )

        if result.returncode != 0:
            print("WINDOWS VOICE ERROR:", result.stderr.strip())

        print(
            f"VOICE TIME: {time.perf_counter() - started:.2f}s "
            "[Windows fallback]"
        )

    except KeyboardInterrupt:
        print("VOICE: fallback interrupted.")
        raise

    except Exception as exc:
        print("WINDOWS VOICE ERROR:", repr(exc))



def wake_token_match(token: str) -> bool:
    token = re.sub(r"[^a-z]", "", token.lower())
    if not token:
        return False
    if token in WAKE_ALIASES:
        return True
    # Allow mild speech-to-text misspellings such as "luci" / "lucie".
    return SequenceMatcher(None, token, WAKE_WORD).ratio() >= 0.72


def contains_wake_word(text: str) -> bool:
    return any(wake_token_match(tok) for tok in text.lower().split())


def remove_wake_word(text: str) -> str:
    tokens = text.strip().split()
    cleaned = []
    removed = False

    for tok in tokens:
        if not removed and wake_token_match(tok):
            removed = True
            continue
        cleaned.append(tok)

    return " ".join(cleaned).strip(" ,.!?:;-")

def clean_command(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"^hey[\s,.:;-]+", "", text).strip()
    text = remove_wake_word(text)
    text = re.sub(r"^(can you|could you|would you|will you)\s+", "", text).strip()
    text = re.sub(r"\s+(for me|please|pls)$", "", text).strip()
    text = re.sub(r"\s+please$", "", text).strip()
    return text


def ai_is_ready():
    return OpenAI is not None and bool(os.environ.get("OPENAI_API_KEY"))


_AI_CLIENT = None

def get_ai_client():
    global _AI_CLIENT
    if _AI_CLIENT is None:
        _AI_CLIENT = OpenAI(timeout=20.0)
    return _AI_CLIENT


def get_ai_reply(user_text: str, history: list):
    """
    Fast classic-conversation brain.

    Realtime mode is still preferred. This function is optimized for the
    fallback/classic mode so normal spoken turns begin faster.
    """
    if OpenAI is None:
        return "My OpenAI package is not installed."

    if not os.environ.get("OPENAI_API_KEY"):
        return "My AI conversation mode is not configured yet."

    recent = history[-6:]

    input_messages = [
        {
            "role": "developer",
            "content": (
                "You are Lucy, a natural female Windows voice assistant speaking directly "
                "with the user. This is a live spoken conversation, so respond quickly and "
                "conversationally. For ordinary turns, answer in one or two short sentences. "
                "Do not give bullet lists, long preambles, summaries, or multiple follow-up "
                "questions unless the user explicitly asks for detail. If explaining a technical "
                "topic, give the core idea first in plain language, then pause rather than giving "
                "a lecture. Use contractions and natural reactions. Be warm, confident and "
                "subtly playful, not robotic or customer-service-like. If a user utterance reached "
                "you, Lucy's microphone successfully heard it. Never tell them to enable a mic "
                "or voice button unless the local program reports an actual error. Never claim "
                "a laptop action happened unless the local program actually performed it. "
                "Model identity for this installed Lucy build is explicit: classic fallback chat "
                "uses gpt-4.1-mini; live speech-to-speech conversation uses GPT-Realtime-2.1; "
                "deep background reasoning uses GPT-5.6 Sol, model id gpt-5.6-sol. As of "
                "August 13, 2026, GPT-5.6 Sol is OpenAI's flagship reasoning model. Never call "
                "yourself GPT-4 or GPT-4-level. If asked which model you are using, explain the "
                "difference between the live voice model and the deep reasoning model."
            ),
        }
    ]

    input_messages.extend(recent)
    input_messages.append({
        "role": "user",
        "content": user_text
    })

    started = time.perf_counter()

    try:
        print(f"AI MODEL: {OPENAI_MODEL}")

        response = get_ai_client().responses.create(
            model=OPENAI_MODEL,
            input=input_messages,
            max_output_tokens=180,
            store=False,
        )

        reply = (
            getattr(response, "output_text", "") or ""
        ).strip()

        print(
            f"AI TIME: {time.perf_counter() - started:.2f}s "
            f"[{OPENAI_MODEL}]"
        )

        if reply:
            return reply

    except Exception as exc:
        print(
            f"AI TIME: {time.perf_counter() - started:.2f}s "
            f"[{OPENAI_MODEL} ERROR]"
        )
        print("FAST AI ERROR:", repr(exc))

    # Reliable backup only if the fast model call fails.
    try:
        fallback_started = time.perf_counter()

        fallback = get_ai_client().responses.create(
            model="gpt-4.1-nano",
            input=input_messages,
            max_output_tokens=160,
            store=False,
        )

        reply = (
            getattr(fallback, "output_text", "") or ""
        ).strip()

        print(
            f"AI FALLBACK TIME: "
            f"{time.perf_counter() - fallback_started:.2f}s "
            "[gpt-4.1-nano]"
        )

        if reply:
            return reply

    except Exception as exc:
        print("AI FALLBACK ERROR:", repr(exc))

    return "I had trouble generating that reply. Try that once more."




def deep_thought_request_text(user_text: str):
    """
    Return the deep-thinking topic if the user explicitly asks Lucy to
    think/analyse something in the background. Otherwise return None.
    """
    raw = user_text.strip()
    lower = raw.lower()

    trigger_phrases = (
        "think deeply about ",
        "think about this in the background",
        "think about it in the background",
        "think about ",
        "work on this in the background",
        "work on it in the background",
        "analyse this in the background",
        "analyze this in the background",
        "analyse deeply ",
        "analyze deeply ",
        "deep think about ",
    )

    # Strong explicit background phrases.
    if "in the background" in lower:
        cleaned = re.sub(
            r"(?i)\b(?:lucy[,\s]*)?"
            r"(?:think|work|analyse|analyze)(?: deeply)?(?: about| on)?\b",
            "",
            raw,
            count=1,
        )
        cleaned = re.sub(
            r"(?i)\bin the background\b",
            "",
            cleaned,
        ).strip(" ,.!?-")
        return cleaned or raw

    # Explicit deep-thinking phrases.
    for phrase in (
        "think deeply about ",
        "analyse deeply ",
        "analyze deeply ",
        "deep think about ",
    ):
        idx = lower.find(phrase)
        if idx != -1:
            topic = raw[idx + len(phrase):].strip(" ,.!?-")
            return topic or raw

    return None


def background_status_text():
    with BACKGROUND_LOCK:
        running = BACKGROUND_STATE["running"]
        topic = BACKGROUND_STATE["topic"]

    if running:
        if topic:
            return f"I'm still thinking about {topic} in the background."
        return "I'm still thinking about it in the background."

    if not BACKGROUND_RESULTS.empty():
        return "I've finished the background thinking and the result is ready."

    return "I'm not doing any deep background thinking right now."


def _background_deep_worker(topic: str, history_snapshot: list):
    """
    Run the stronger reasoning model on a separate Python thread.

    The foreground conversation remains free to keep listening/responding.
    """
    started = time.perf_counter()

    try:
        context = history_snapshot[-8:]

        messages = [
            {
                "role": "developer",
                "content": (
                    "You are Lucy's deep-thinking background brain. "
                    "Analyse the user's request carefully and logically. "
                    "Look for assumptions, trade-offs, risks, alternatives, and the most useful "
                    "guidance. Be practical rather than verbose. Return a result that Lucy can "
                    "explain naturally in a spoken conversation. Do not pretend you performed "
                    "actions on the user's laptop."
                ),
            }
        ]
        messages.extend(context)
        messages.append({
            "role": "user",
            "content": topic,
        })

        print(f"BACKGROUND: thinking with {LUCY_DEEP_MODEL}...")
        response = get_ai_client().responses.create(
            model=LUCY_DEEP_MODEL,
            input=messages,
            reasoning={"effort": "medium"},
            max_output_tokens=900,
            store=False,
        )

        result = (
            getattr(response, "output_text", "") or ""
        ).strip()

        elapsed = time.perf_counter() - started
        print(
            f"BACKGROUND: finished in {elapsed:.2f}s "
            f"[{LUCY_DEEP_MODEL}]"
        )

        if result:
            BACKGROUND_RESULTS.put({
                "topic": topic,
                "result": result,
            })
        else:
            BACKGROUND_RESULTS.put({
                "topic": topic,
                "result": (
                    "I finished thinking about it, but I didn't get a useful "
                    "deep result. We can try again."
                ),
            })

    except Exception as exc:
        print("BACKGROUND DEEP ERROR:", repr(exc))
        BACKGROUND_RESULTS.put({
            "topic": topic,
            "result": (
                "My deeper background analysis hit an error, but I'm still here "
                "and the normal conversation can continue."
            ),
        })

    finally:
        with BACKGROUND_LOCK:
            BACKGROUND_STATE["running"] = False
            BACKGROUND_STATE["started_at"] = None


def start_background_thinking(topic: str, history_snapshot: list):
    """
    Start one deep-thinking job without blocking foreground conversation.
    """
    with BACKGROUND_LOCK:
        if BACKGROUND_STATE["running"]:
            return False

        BACKGROUND_STATE["running"] = True
        BACKGROUND_STATE["topic"] = topic
        BACKGROUND_STATE["started_at"] = time.time()

    worker = threading.Thread(
        target=_background_deep_worker,
        args=(topic, list(history_snapshot)),
        name="LucyDeepBrain",
        daemon=True,
    )
    worker.start()
    return True


def pop_background_result():
    try:
        return BACKGROUND_RESULTS.get_nowait()
    except queue.Empty:
        return None


def open_path(path: Path):
    if path.exists():
        os.startfile(str(path))
        return True
    return False


def open_whatsapp():
    try:
        os.startfile("whatsapp:")
        speak("Opening WhatsApp.")
        return True
    except Exception:
        webbrowser.open("https://web.whatsapp.com")
        speak("Opening WhatsApp Web.")
        return True


def open_app(name: str):
    name = clean_command(name)

    app_commands = {
        "notepad": ["notepad.exe"],
        "calculator": ["calc.exe"],
        "calc": ["calc.exe"],
        "paint": ["mspaint.exe"],
        "task manager": ["taskmgr.exe"],
        "file explorer": ["explorer.exe"],
        "explorer": ["explorer.exe"],
        "powershell": ["powershell.exe"],
        "command prompt": ["cmd.exe"],
        "cmd": ["cmd.exe"],
    }

    if name in {"whatsapp", "whats app"}:
        return open_whatsapp()

    if name in app_commands:
        subprocess.Popen(app_commands[name])
        speak(f"Opening {name}.")
        return True

    if name in {"chrome", "google chrome"}:
        candidates = [
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        ]
        for c in candidates:
            if c.exists():
                subprocess.Popen([str(c)])
                speak("Opening Chrome.")
                return True

    if name in {"edge", "microsoft edge"}:
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
        ]
        for c in candidates:
            if c.exists():
                subprocess.Popen([str(c)])
                speak("Opening Microsoft Edge.")
                return True

    if name in {"vscode", "visual studio code", "code"}:
        candidates = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft VS Code/Code.exe",
        ]
        for c in candidates:
            if c.exists():
                subprocess.Popen([str(c)])
                speak("Opening Visual Studio Code.")
                return True

    return False


def capture_audio(timeout=7, phrase_time_limit=18):
    """Capture a real spoken phrase and ignore tiny noise bursts."""
    if recognizer.energy_threshold < 145 or recognizer.energy_threshold > 260:
        recognizer.energy_threshold = 165

    with sr.Microphone() as source:
        print(f"Listening... [threshold={recognizer.energy_threshold:.0f}]")
        audio = recognizer.listen(
            source,
            timeout=timeout,
            phrase_time_limit=phrase_time_limit
        )

    # Approximate captured audio duration.
    try:
        duration = len(audio.frame_data) / (
            audio.sample_rate * audio.sample_width
        )
        print(f"AUDIO LENGTH: {duration:.2f}s")

        # Most accidental clicks/noise bursts are extremely short.
        if duration < 0.45:
            print("MIC: ignored a very short noise capture.")
            return None
    except Exception:
        pass

    return audio



def transcribe_openai(audio):
    """Higher-accuracy transcription used only after Lucy wakes up."""
    started = time.perf_counter()

    if audio is None:
        return ""

    if OpenAI is None or not os.environ.get("OPENAI_API_KEY"):
        return ""

    try:
        wav_bytes = audio.get_wav_data(convert_rate=16000, convert_width=2)
        audio_file = io.BytesIO(wav_bytes)
        audio_file.name = "lucy_input.wav"

        transcript = get_ai_client().audio.transcriptions.create(
            model=LUCY_STT_MODEL,
            file=audio_file,
            language="en",
            temperature=0,
        )

        text = (transcript.text or "").lower().strip()
        print(f"STT TIME: {time.perf_counter() - started:.2f}s [OpenAI: {LUCY_STT_MODEL}]")

        # Reject obvious non-English hallucinations / tiny garbage outputs.
        if not text:
            return ""

        letters = sum(ch.isalpha() and ch.isascii() for ch in text)
        alpha = sum(ch.isalpha() for ch in text)
        if alpha and letters / alpha < 0.70:
            print("MISSED: discarded a non-English/garbled transcription.")
            return ""

        return text

    except Exception as exc:
        print("OPENAI STT ERROR:", repr(exc))
        return ""


def transcribe_google(audio):
    """Fast wake-word recognizer. Used before Lucy is awake."""
    if audio is None:
        return ""

    started = time.perf_counter()
    try:
        text = recognizer.recognize_google(audio, language="en-AU").lower().strip()
        print(f"WAKE STT: {time.perf_counter() - started:.2f}s [Google] -> {text}")
        return text
    except sr.UnknownValueError:
        return ""
    except sr.RequestError as exc:
        print("GOOGLE WAKE ERROR:", repr(exc))
        return ""


def listen_command(timeout=8, phrase_time_limit=18):
    """Listen accurately in conversation mode, with a silent retry for junk audio."""
    global MIC_MISS_COUNT

    # Two quiet attempts before Lucy says she missed you.
    for attempt in range(2):
        try:
            audio = capture_audio(
                timeout=timeout,
                phrase_time_limit=phrase_time_limit
            )
        except sr.WaitTimeoutError:
            audio = None

        if audio is None:
            MIC_MISS_COUNT += 1
            continue

        text = transcribe_openai(audio)

        if not text:
            text = transcribe_google(audio)

        if text:
            MIC_MISS_COUNT = 0
            return text

        MIC_MISS_COUNT += 1
        print(f"MIC MISS COUNT: {MIC_MISS_COUNT}")

    # Recalibrate only after repeated failures, not after ordinary silence.
    if MIC_MISS_COUNT >= 3:
        recalibrate_microphone()

    return ""



def listen_for_wake(timeout=4, phrase_time_limit=6):
    """
    Listen cheaply for Lucy. OpenAI is NOT called unless the wake word
    is detected by the wake recognizer.
    Returns (wake_detected, command_text).
    """
    try:
        audio = capture_audio(timeout=timeout, phrase_time_limit=phrase_time_limit)
    except sr.WaitTimeoutError:
        return False, ""

    wake_text = transcribe_google(audio)

    if not wake_text or not contains_wake_word(wake_text):
        return False, ""

    print(f"WAKE DETECTED: {wake_text}")

    # Re-transcribe the SAME audio with the accurate model so one-shot
    # requests such as "Lucy, open WhatsApp" still work.
    accurate = transcribe_openai(audio)
    if not accurate:
        accurate = wake_text

    # Wake has already been confirmed. Even if the accurate transcript
    # omits the word Lucy, treat it as the intended command.
    command = clean_command(accurate)

    # If accurate STT returned only the command and dropped "Lucy",
    # clean_command leaves it intact, which is exactly what we want.
    if command == accurate and contains_wake_word(wake_text):
        # If the Google transcript contains useful command words and the
        # accurate transcript is suspiciously short, prefer Google's tail.
        google_command = clean_command(wake_text)
        if len(command.split()) <= 1 and len(google_command.split()) > len(command.split()):
            command = google_command

    return True, command


def listen_once(timeout=5, phrase_time_limit=12):
    """
    Compatibility wrapper used inside conversation mode.
    At that point Lucy is already awake, so use accurate OpenAI STT.
    """
    return listen_command(timeout=timeout, phrase_time_limit=phrase_time_limit)



def is_local_action(command: str):
    c = clean_command(command)
    prefixes = (
        "open ",
        "search google for ",
        "search youtube for ",
        "search for ",
        "google ",
        "youtube ",
        "type ",
    )
    exact = {
        "time", "date", "what time is it", "what date is it",
        "what day is it", "take screenshot", "screenshot",
        "volume up", "increase volume", "volume down", "decrease volume",
        "mute", "mute volume", "unmute",
    }
    return c.startswith(prefixes) or c in exact



class LucyRealtimeConversation:
    """
    Official OpenAI Python SDK Realtime conversation.

    Uses:
    - AsyncOpenAI.realtime.connect()
    - GPT-Realtime-2.1
    - continuous 24 kHz PCM microphone streaming
    - streamed PCM speech output
    - server VAD
    - automatic barge-in / interruption
    """

    SAMPLE_RATE = 24000
    CHANNELS = 1
    CHUNK = 480  # 20 ms

    def __init__(self):
        if AsyncOpenAI is None:
            raise RuntimeError(
                "Your OpenAI Python package does not include Realtime support. "
                "Run install_realtime_sdk.bat."
            )

        if pyaudio is None:
            raise RuntimeError(
                "PyAudio is not installed. Run install_realtime_sdk.bat."
            )

        if not os.environ.get("OPENAI_API_KEY"):
            raise RuntimeError("OPENAI_API_KEY is not configured.")

        self.client = AsyncOpenAI(
            api_key=os.environ.get("OPENAI_API_KEY"),
            timeout=20.0,
            max_retries=0,
        )

        self.audio = None
        self.input_stream = None
        self.output_stream = None

        self.stop_async = None
        self.output_queue = None
        self.user_requested_exit = False
        self.last_audio_item_id = None

    async def _open_audio(self):
        self.audio = pyaudio.PyAudio()

        self.input_stream = self.audio.open(
            format=pyaudio.paInt16,
            channels=self.CHANNELS,
            rate=self.SAMPLE_RATE,
            input=True,
            frames_per_buffer=self.CHUNK,
        )

        self.output_stream = self.audio.open(
            format=pyaudio.paInt16,
            channels=self.CHANNELS,
            rate=self.SAMPLE_RATE,
            output=True,
            frames_per_buffer=self.CHUNK,
        )

    async def _close_audio(self):
        for stream in (self.input_stream, self.output_stream):
            if stream is not None:
                try:
                    stream.stop_stream()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass

        if self.audio is not None:
            try:
                self.audio.terminate()
            except Exception:
                pass

    def _clear_output_queue(self):
        if self.output_queue is None:
            return

        try:
            while True:
                self.output_queue.get_nowait()
        except asyncio.QueueEmpty:
            pass

    async def _mic_sender(self, connection):
        """
        Continuously stream 20ms microphone chunks to OpenAI.
        """
        while not self.stop_async.is_set():
            try:
                data = await asyncio.to_thread(
                    self.input_stream.read,
                    self.CHUNK,
                    False,  # exception_on_overflow
                )

                await connection.input_audio_buffer.append(
                    audio=base64.b64encode(data).decode("utf-8")
                )

                # Yield so receive/playback tasks stay highly responsive.
                await asyncio.sleep(0)

            except asyncio.CancelledError:
                raise

            except Exception as exc:
                if not self.stop_async.is_set():
                    print("REALTIME MIC ERROR:", repr(exc))
                    self.stop_async.set()
                return

    async def _speaker(self):
        """
        Play streamed PCM audio as it arrives.
        """
        while not self.stop_async.is_set():
            try:
                chunk = await asyncio.wait_for(
                    self.output_queue.get(),
                    timeout=0.1,
                )
            except asyncio.TimeoutError:
                continue

            if chunk is None:
                return

            try:
                await asyncio.to_thread(
                    self.output_stream.write,
                    chunk,
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if not self.stop_async.is_set():
                    print("REALTIME SPEAKER ERROR:", repr(exc))
                    self.stop_async.set()
                return

    async def _receiver(self, connection):
        """
        Receive Realtime server events, stream Lucy's audio immediately,
        and clear local queued speech when the user interrupts.
        """
        transcript_buffer = {}

        async for event in connection:
            if self.stop_async.is_set():
                return

            event_type = event.type

            if event_type == "session.created":
                session_id = getattr(event.session, "id", None)
                print(f"REALTIME: session created [{session_id}]")
                continue

            if event_type == "session.updated":
                print(
                    f"REALTIME: ready "
                    f"[model={LUCY_REALTIME_MODEL}, "
                    f"voice={LUCY_REALTIME_VOICE}]"
                )
                continue

            if event_type == "input_audio_buffer.speech_started":
                # OpenAI automatically cancels the current response because
                # interrupt_response=True. Clear anything Lucy has queued locally too.
                print("YOU: [speaking — interrupting Lucy]")
                self._clear_output_queue()
                continue

            if event_type == "input_audio_buffer.speech_stopped":
                print("YOU: [turn ended]")
                continue

            if event_type == "conversation.item.input_audio_transcription.completed":
                transcript = (event.transcript or "").strip()

                if transcript:
                    print(f"YOU: {transcript}")

                    normalized = clean_command(transcript)

                    if normalized in {
                        "stop talking",
                        "stop conversation",
                        "exit conversation",
                        "leave conversation mode",
                        "go back to sleep",
                        "that's all",
                        "thats all",
                    }:
                        self.user_requested_exit = True

                        try:
                            await connection.response.cancel()
                        except Exception:
                            pass

                        self._clear_output_queue()
                        self.stop_async.set()
                continue

            if event_type == "response.output_audio.delta":
                delta = getattr(event, "delta", None)

                if delta:
                    try:
                        audio_bytes = base64.b64decode(delta)
                        await self.output_queue.put(audio_bytes)
                    except Exception as exc:
                        print("REALTIME AUDIO DECODE ERROR:", repr(exc))
                continue

            if event_type == "response.output_audio_transcript.delta":
                item_id = getattr(event, "item_id", "current")
                delta = getattr(event, "delta", "") or ""
                transcript_buffer[item_id] = (
                    transcript_buffer.get(item_id, "") + delta
                )
                continue

            if event_type == "response.output_audio_transcript.done":
                item_id = getattr(event, "item_id", "current")
                transcript = (
                    getattr(event, "transcript", None)
                    or transcript_buffer.pop(item_id, "")
                ).strip()

                if transcript:
                    print(f"LUCY: {transcript}")
                continue

            if event_type == "response.done":
                response = getattr(event, "response", None)
                status = getattr(response, "status", None)

                if status not in {None, "completed", "cancelled"}:
                    print(
                        "REALTIME RESPONSE STATUS:",
                        status,
                        getattr(response, "status_details", None),
                    )
                continue

            if event_type == "error":
                error = getattr(event, "error", None)

                print("REALTIME API ERROR:")
                print("  type:", getattr(error, "type", None))
                print("  code:", getattr(error, "code", None))
                print("  message:", getattr(error, "message", error))
                # Realtime error events do not necessarily close the connection.
                continue

    async def _run_async(self):
        self.stop_async = asyncio.Event()
        self.output_queue = asyncio.Queue(maxsize=200)

        sdk_version = (
            getattr(openai_pkg, "__version__", "unknown")
            if openai_pkg is not None
            else "unknown"
        )

        print(f"OPENAI SDK VERSION: {sdk_version}")
        print(
            f"REALTIME: connecting via official OpenAI SDK "
            f"to {LUCY_REALTIME_MODEL}..."
        )

        async with self.client.realtime.connect(
            model=LUCY_REALTIME_MODEL
        ) as connection:

            await connection.session.update(
                session={
                    "type": "realtime",
                    "model": LUCY_REALTIME_MODEL,
                    "output_modalities": ["audio"],
                    "instructions": (
                        "You are Lucy, speaking directly with the user in a live "
                        "voice conversation on their Windows laptop. Speak naturally "
                        "like a real adult woman: warm, intelligent, confident, relaxed "
                        "and subtly playful. Use contractions and normal conversational "
                        "reactions. Never sound like customer service. Keep normal "
                        "replies concise. If explaining something, begin with the key "
                        "idea immediately and continue in natural spoken chunks. "
                        "If the user interrupts, stop immediately and respond to the "
                        "new thing they said. Never tell them to enable voice or mic "
                        "settings unless the local program explicitly reports an error. "
                        "Model identity for this installed Lucy build is explicit: the live "
                        "speech-to-speech model is GPT-Realtime-2.1. Lucy also has a separate "
                        "deep background reasoning model, GPT-5.6 Sol, model id gpt-5.6-sol. "
                        "As of August 13, 2026, GPT-5.6 Sol is OpenAI's flagship reasoning model. "
                        "If asked which GPT version you are using, say that live conversation "
                        "uses GPT-Realtime-2.1 and deep reasoning uses GPT-5.6 Sol. Never say "
                        "you are GPT-4, GPT-4-level, or an unspecified GPT-4 generation."
                    ),
                    "audio": {
                        "input": {
                            "format": {
                                "type": "audio/pcm",
                                "rate": self.SAMPLE_RATE,
                            },
                            "noise_reduction": {
                                "type": "far_field",
                            },
                            "transcription": {
                                "model": "gpt-4o-mini-transcribe",
                                "language": "en",
                            },
                            "turn_detection": {
                                "type": "server_vad",
                                "threshold": 0.45,
                                "prefix_padding_ms": 300,
                                "silence_duration_ms": 300,
                                "create_response": True,
                                "interrupt_response": True,
                            },
                        },
                        "output": {
                            "format": {
                                "type": "audio/pcm",
                                "rate": self.SAMPLE_RATE,
                            },
                            "voice": LUCY_REALTIME_VOICE,
                            "speed": 1.0,
                        },
                    },
                }
            )

            await self._open_audio()

            print("MODE: REALTIME CONVERSATION")
            print(
                "LUCY: Realtime is active. Talk normally — "
                "you can interrupt me while I'm speaking."
            )

            mic_task = asyncio.create_task(
                self._mic_sender(connection)
            )
            speaker_task = asyncio.create_task(
                self._speaker()
            )
            receiver_task = asyncio.create_task(
                self._receiver(connection)
            )

            try:
                await self.stop_async.wait()
            finally:
                for task in (
                    mic_task,
                    speaker_task,
                    receiver_task,
                ):
                    task.cancel()

                await asyncio.gather(
                    mic_task,
                    speaker_task,
                    receiver_task,
                    return_exceptions=True,
                )

                await self._close_audio()

    def run(self):
        """
        Synchronous wrapper used by Lucy's existing main loop.
        """
        try:
            asyncio.run(self._run_async())
        except KeyboardInterrupt:
            self.user_requested_exit = True
            print("\nLUCY: Leaving realtime conversation.")


def classic_conversation_mode():
    """
    Persistent conversation fallback.

    Used automatically when Realtime cannot start or drops.
    Wake word is NOT required while this loop is active.
    """
    global CONVERSATION_ACTIVE

    history = []
    CONVERSATION_ACTIVE = True
    print("MODE: CLASSIC CONVERSATION (NO WAKE WORD)")

    speak(
        "Conversation mode is on. Just talk normally. "
        "You don't need to say Lucy."
    )

    try:
        while True:
            try:
                # If deep thinking finished while the user was quiet, deliver it
                # before opening the microphone for the next turn.
                deep_result = pop_background_result()
                if deep_result:
                    topic = deep_result.get("topic", "")
                    result = deep_result.get("result", "")

                    print("BACKGROUND RESULT READY:", topic)
                    speak(
                        "I finished thinking about that in the background. "
                        + result
                    )

                    with BACKGROUND_LOCK:
                        BACKGROUND_STATE["topic"] = ""

                heard = listen_command(
                    timeout=8,
                    phrase_time_limit=18
                )

                if not heard:
                    continue

                print(f"YOU: {heard}")
                normalized = clean_command(heard)

                # Ask about Lucy's background thinking without blocking anything.
                background_status_phrases = (
                    "are you still thinking",
                    "are you still thinking about",
                    "is the background thinking done",
                    "is background thinking done",
                    "did you finish thinking",
                    "have you finished thinking",
                    "what are you thinking about",
                )

                if any(p in normalized for p in background_status_phrases):
                    speak(background_status_text())
                    continue

                # Explicitly send a hard question to Lucy's stronger background brain.
                deep_topic = deep_thought_request_text(heard)

                if deep_topic:
                    started = start_background_thinking(
                        deep_topic,
                        history,
                    )

                    if started:
                        speak(
                            "Yep. I'm thinking about that properly in the background. "
                            "Keep talking to me."
                        )
                    else:
                        speak(
                            "I'm already doing some deep thinking in the background. "
                            "Keep talking to me and I'll bring the result back when it's ready."
                        )

                    continue

                exit_phrases = {
                    "stop talking",
                    "stop conversation",
                    "exit conversation",
                    "leave conversation mode",
                    "go back to sleep",
                    "that's all",
                    "thats all",
                }

                if normalized in exit_phrases:
                    speak("Okay. Going back to wake mode.")
                    return

                if is_local_action(heard):
                    handle_command(
                        heard,
                        allow_conversation=False
                    )
                    continue

                reply = get_ai_reply(heard, history)
                speak(reply)

                # A background task may have completed while we were chatting.
                # Surface it only at a clean turn boundary so Lucy never talks
                # over the user or over her own foreground reply.
                deep_result = pop_background_result()
                if deep_result:
                    topic = deep_result.get("topic", "")
                    result = deep_result.get("result", "")

                    print(
                        "BACKGROUND RESULT READY:",
                        topic
                    )

                    speak(
                        "By the way, I finished thinking about that in the background. "
                        + result
                    )

                    with BACKGROUND_LOCK:
                        BACKGROUND_STATE["topic"] = ""

                history.append({
                    "role": "user",
                    "content": heard
                })
                history.append({
                    "role": "assistant",
                    "content": reply
                })

                if len(history) > 12:
                    history = history[-12:]

            except sr.WaitTimeoutError:
                continue

            except KeyboardInterrupt:
                print("\nLUCY: Leaving conversation mode.")
                return

            except Exception as exc:
                print(
                    "CLASSIC CONVERSATION ERROR:",
                    repr(exc)
                )
                time.sleep(0.25)

    finally:
        CONVERSATION_ACTIVE = False
        print("MODE: WAKE")


def conversation_mode():
    """
    Enter continuous conversation.

    Realtime is preferred. If it cannot start or disconnects,
    Lucy automatically switches to classic continuous conversation
    instead of returning to wake-word-only mode.
    """
    global CONVERSATION_ACTIVE

    if not ai_is_ready():
        speak("Conversation mode needs the AI setup first.")
        return

    if AsyncOpenAI is None or pyaudio is None:
        print(
            "REALTIME: official SDK or PyAudio missing. "
            "Using classic continuous conversation."
        )
        classic_conversation_mode()
        return

    CONVERSATION_ACTIVE = True

    try:
        print("MODE: STARTING REALTIME CONVERSATION")
        realtime = LucyRealtimeConversation()
        realtime.run()

        # If the Realtime loop ended without the user asking to leave,
        # stay conversational by switching to classic mode.
        if not getattr(realtime, "user_requested_exit", False):
            print(
                "REALTIME: session ended unexpectedly. "
                "Switching to classic conversation."
            )
            classic_conversation_mode()

    except KeyboardInterrupt:
        print("LUCY: Leaving realtime conversation.")

    except Exception as exc:
        print("REALTIME MODE ERROR:", repr(exc))
        print(
            "REALTIME: automatic fallback activated. "
            "Wake word will NOT be required."
        )
        classic_conversation_mode()

    finally:
        CONVERSATION_ACTIVE = False
        print("MODE: WAKE")

def handle_command(raw_command: str, allow_conversation=True):
    command = clean_command(raw_command)
    print(f"YOU: {command}")

    if not command:
        speak("Yes?")
        return True

    hearing_phrases = (
        "can you hear me",
        "can you hear my voice",
        "do you hear me",
        "are you hearing me",
        "can you listen to me",
        "are you listening to me",
    )

    if any(phrase in command for phrase in hearing_phrases):
        speak("Yeah, I can hear you. Go ahead.")
        return True

    if command in {
        "exit", "quit", "goodbye", "go to sleep",
        "stop", "stop lucy", "shutdown lucy"
    }:
        speak("Going offline.")
        return False

    # Conversation mode is controlled locally, never guessed by the AI.
    if allow_conversation:
        mode_status_phrases = (
            "is conversation mode on",
            "conversation mode is on",
            "am i in conversation mode",
            "are we in conversation mode",
        )

        if any(p in command for p in mode_status_phrases):
            if CONVERSATION_ACTIVE:
                speak("Yep. Conversation mode is on.")
            else:
                speak("No, I'm in wake mode right now. Say Lucy, talk to me.")
            return True

        wants_conversation = (
            command in {
                "talk to me",
                "chat with me",
                "conversation mode",
                "let's talk",
                "lets talk",
                "can we talk",
                "listen to me",
            }
            or "talk to me" in command
            or "chat with me" in command
            or "can we talk" in command
            or "listen to me" in command
            or (
                "conversation mode" in command
                and any(
                    word in command
                    for word in ("on", "start", "enable", "turn")
                )
            )
        )

        if wants_conversation:
            print("LUCY: activating continuous conversation mode...")
            conversation_mode()
            return True

    if command in {"help", "what can you do", "commands"}:
        speak(
            "I can open apps, folders and websites, search Google and YouTube, "
            "take screenshots, type text, control volume, and now I can talk with you. "
            "Say Lucy, talk to me."
        )
        return True

    if command.startswith("open "):
        target = clean_command(command[5:])

        websites = {
            "youtube": "https://www.youtube.com",
            "google": "https://www.google.com",
            "gmail": "https://mail.google.com",
            "github": "https://github.com",
            "chatgpt": "https://chatgpt.com",
            "linkedin": "https://www.linkedin.com",
            "whatsapp web": "https://web.whatsapp.com",
        }

        if target in {"whatsapp", "whats app"}:
            return open_whatsapp()

        if target in websites:
            webbrowser.open(websites[target])
            speak(f"Opening {target}.")
            return True

        home = Path.home()
        folders = {
            "downloads": home / "Downloads",
            "documents": home / "Documents",
            "desktop": home / "Desktop",
            "pictures": home / "Pictures",
        }

        if target in folders and open_path(folders[target]):
            speak(f"Opening {target}.")
            return True

        if open_app(target):
            return True

        speak(f"I could not find {target}.")
        return True

    m = re.match(r"(?:search google for|google|search for)\s+(.+)", command)
    if m:
        query = m.group(1).strip()
        webbrowser.open("https://www.google.com/search?q=" + quote_plus(query))
        speak(f"Searching Google for {query}.")
        return True

    m = re.match(r"(?:search youtube for|youtube)\s+(.+)", command)
    if m:
        query = m.group(1).strip()
        webbrowser.open(
            "https://www.youtube.com/results?search_query=" + quote_plus(query)
        )
        speak(f"Searching YouTube for {query}.")
        return True

    if "what time" in command or command == "time":
        speak(datetime.now().strftime("It is %I:%M %p."))
        return True

    if "what date" in command or "what day" in command or command == "date":
        speak(datetime.now().strftime("Today is %A, %d %B %Y."))
        return True

    if command in {"take screenshot", "screenshot"}:
        target = Path.home() / "Desktop" / (
            f"lucy_screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
        )
        pyautogui.screenshot().save(target)
        speak("Screenshot saved to your desktop.")
        return True

    if command.startswith("type "):
        # Preserve the wording after "type" as much as possible.
        text = re.sub(r"^type\s+", "", raw_command.strip(), count=1, flags=re.IGNORECASE)
        speak("Typing.")
        time.sleep(0.5)
        pyautogui.write(text, interval=0.03)
        return True

    if command in {"volume up", "increase volume"}:
        pyautogui.press("volumeup", presses=3)
        speak("Volume increased.")
        return True

    if command in {"volume down", "decrease volume"}:
        pyautogui.press("volumedown", presses=3)
        speak("Volume decreased.")
        return True

    if command in {"mute", "mute volume", "unmute"}:
        pyautogui.press("volumemute")
        speak("Toggled mute.")
        return True

    # Anything else becomes a conversational AI question instead of a Google search.
    if ai_is_ready():
        reply = get_ai_reply(command, [])
        speak(reply)
    else:
        speak(
            "I can answer that once my AI conversation mode is configured. "
            "Run configure AI key first."
        )

    return True


def main():
    print("=" * 82)
    print("LUCY WINDOWS v10.2 - REALTIME + GPT-5.6 SOL DEEP BRAIN")
    print("Conversation mode starts automatically.")
    print("Just speak normally after Lucy is ready.")
    print("Press Ctrl+C to quit.")
    print("=" * 82)

    # Keep the normal microphone calibration for wake/classic fallback features.
    with sr.Microphone() as source:
        print("Calibrating microphone for ambient noise...")
        recognizer.adjust_for_ambient_noise(source, duration=0.8)

    recognizer.energy_threshold = min(
        max(145, recognizer.energy_threshold),
        230
    )
    recognizer.dynamic_energy_threshold = False
    print(f"MIC ENERGY THRESHOLD: {recognizer.energy_threshold:.0f}")
    print(f"LIVE VOICE MODEL: {LUCY_REALTIME_MODEL} ({LUCY_LIVE_MODEL_NAME})")
    print(f"DEEP BRAIN MODEL: {LUCY_DEEP_MODEL} ({LUCY_DEEP_MODEL_NAME})")

    # Do NOT generate a separate startup TTS message here.
    # Enter conversation mode immediately so Lucy is ready sooner.
    print("LUCY: Starting conversation mode automatically...")
    print("AUTO START: CONVERSATION")

    try:
        conversation_mode()

        # If the user deliberately exits conversation mode with "stop talking",
        # keep Lucy alive in wake mode rather than closing the program.
        print("MODE: WAKE")
        print("LUCY: Conversation ended. Say Lucy to give a command, or restart Lucy to auto-chat again.")

        while True:
            try:
                woke, command = listen_for_wake()

                if not woke:
                    continue

                print("MODE: WAKE -> COMMAND")

                if not command:
                    speak("Yes?")
                    command = listen_command(
                        timeout=7,
                        phrase_time_limit=16
                    )

                    if not command:
                        continue

                print(f"YOU: {command}")

                if not handle_command(command):
                    break

            except sr.WaitTimeoutError:
                continue

    except KeyboardInterrupt:
        print("\nLUCY: Going offline.")

    except Exception as exc:
        print("MAIN ERROR:", repr(exc))
        print("LUCY: Going offline.")


if __name__ == "__main__":
    main()
