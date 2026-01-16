# jarvis.py  -- Full backend with non-blocking queued TTS, display callback, and command queue
import speech_recognition as sr
import pyttsx3
import datetime
import webbrowser
import wikipedia
import os
import subprocess
import pyjokes
import pyautogui
import time
import threading
from urllib.parse import quote_plus

# Gemini (google.generativeai)
import google.generativeai as genai

# Multilingual TTS dependencies
from gtts import gTTS
import tempfile
from langdetect import detect, DetectorFactory

# Robust playback backend
import queue
# pygame import is optional — if unavailable, playback falls back to playsound
try:
    import pygame
    _PYGAME_AVAILABLE = True
except Exception:
    _PYGAME_AVAILABLE = False

# Make langdetect deterministic
DetectorFactory.seed = 0

# ---------------- GEMINI SETUP ----------------
GEMINI_API_KEY = "AIzaSyBbfkmA0EbnyFVct0qpYF_ZHKXPuupWQ1c"  # <- put your real key here
try:
    genai.configure(api_key=GEMINI_API_KEY)
    model = genai.GenerativeModel("models/gemini-2.5-flash")
except Exception as e:
    print("Warning: Gemini init failed:", e)
    model = None

# ---------------- MULTI-LANGUAGE CONFIG ----------------
LANG_MAP = {
    "english": "en-IN",
    "en": "en-IN",
    "english-us": "en-US",
    "hindi": "hi-IN",
    "hi": "hi-IN",
    "kannada": "kn-IN",
    "kn": "kn-IN",
}
CURRENT_LANG = "en-IN"

def set_language(name: str) -> bool:
    global CURRENT_LANG
    if not name:
        return False
    key = name.strip().lower()
    if key in LANG_MAP:
        CURRENT_LANG = LANG_MAP[key]
        return True
    if '-' in key and len(key) >= 4:
        CURRENT_LANG = key
        return True
    return False

def get_current_language() -> str:
    return CURRENT_LANG

def _short_from_code(lang_code: str) -> str:
    if not lang_code:
        return "en"
    return lang_code.split('-')[0].lower()

# ---------------- VOICE ENGINE (pyttsx3 fallback) ----------------
engine = pyttsx3.init()
voices = engine.getProperty('voices')
if len(voices) > 1:
    try:
        engine.setProperty('voice', voices[1].id)  # often female on Windows
    except Exception:
        pass
engine.setProperty('rate', 185)
engine.setProperty('volume', 1.0)

# global TTS lock (prevents overlapping speech synthesis)
_tts_lock = threading.Lock()

# ---------------- pygame mixer init and TTS queue ----------------
if _PYGAME_AVAILABLE:
    try:
        pygame.mixer.init(frequency=22050, size=-16, channels=2)
    except Exception as e:
        print("Warning: pygame.mixer.init() failed:", e)
        _PYGAME_AVAILABLE = False

_tts_play_queue = queue.Queue()

def _play_mp3(path: str):
    """
    Play mp3 with pygame if available; otherwise fallback to playsound.
    Blocking only inside worker thread.
    """
    try:
        if _PYGAME_AVAILABLE:
            pygame.mixer.music.load(path)
            pygame.mixer.music.play()
            while pygame.mixer.music.get_busy():
                time.sleep(0.05)
        else:
            from playsound import playsound as _ps
            _ps(path)
    except Exception as e:
        print("Playback failed:", e)
    finally:
        try:
            if os.path.exists(path):
                os.remove(path)
        except Exception:
            pass

def speak(text: str, lang: str = None):
    """
    Non-blocking speak(): enqueue text and let a worker thread synthesize & play sequentially.
    """
    def _tts_worker(text_inner: str, lang_inner: str):
        short = _short_from_code(lang_inner or get_current_language())
        _tts_play_queue.put((text_inner, short))

        # Only the first enqueuer drains the queue (ensures one consumer)
        if _tts_play_queue.qsize() == 1:
            while not _tts_play_queue.empty():
                t, s = _tts_play_queue.get()
                with _tts_lock:
                    fd = None
                    path = None
                    try:
                        # create temp file for gTTS output
                        try:
                            fd, path = tempfile.mkstemp(suffix=".mp3")
                            os.close(fd)
                            fd = None
                            # try gTTS first (requires internet)
                            try:
                                tts = gTTS(text=t, lang=s)
                                tts.save(path)
                                _play_mp3(path)
                                continue  # go to next queue item
                            except Exception as eg:
                                # gTTS failed; cleanup and fallback
                                print("gTTS failed or offline:", eg)
                                try:
                                    if path and os.path.exists(path):
                                        os.remove(path)
                                except Exception:
                                    pass
                                path = None
                        except Exception as e_create:
                            print("Temp file creation failed for TTS:", e_create)
                            if fd:
                                try:
                                    os.close(fd)
                                except Exception:
                                    pass
                            if path and os.path.exists(path):
                                try:
                                    os.remove(path)
                                except Exception:
                                    pass
                            path = None

                        # fallback to pyttsx3 (synchronous inside this worker)
                        try:
                            voices_local = engine.getProperty('voices')
                            selected_local = None
                            for v in voices_local:
                                try:
                                    if v and (s in str(getattr(v, "id", "")).lower() or
                                              s in str(getattr(v, "name", "")).lower() or
                                              s in str(getattr(v, "languages", "")).lower()):
                                        selected_local = v.id
                                        break
                                except Exception:
                                    continue
                            if selected_local:
                                engine.setProperty('voice', selected_local)
                            engine.say(t)
                            engine.runAndWait()
                        except Exception as e_local:
                            print("pyttsx3 fallback failed:", e_local)
                            print("TTS text:", t)
                    finally:
                        try:
                            if path and os.path.exists(path):
                                os.remove(path)
                        except Exception:
                            pass

    try:
        threading.Thread(target=_tts_worker, args=(text, lang), daemon=True).start()
    except Exception as e:
        print("Failed to spawn TTS thread, performing blocking speak():", e)
        try:
            engine.say(text)
            engine.runAndWait()
        except Exception as e_final:
            print("Blocking fallback TTS also failed:", e_final)
            print(text)

def stop_speaking():
    """Stop any current playback and stop pyttsx3."""
    try:
        if _PYGAME_AVAILABLE:
            pygame.mixer.music.stop()
    except Exception:
        pass
    try:
        engine.stop()
    except Exception:
        pass

# ---------------- LISTEN & RECOGNIZE (tuned timeouts) ----------------
def listen(callback=None, timeout=7, phrase_time_limit=10) -> str:
    """
    Listen to user and return recognized text (lowercased).
    Tuned timeouts and ambient duration for responsiveness.
    """
    r = sr.Recognizer()
    try:
        r.dynamic_energy_threshold = True
        r.energy_threshold = 300
    except Exception:
        pass

    with sr.Microphone() as source:
        if callback:
            callback("🎤 Listening...")
        print("🎤 Listening...")
        r.pause_threshold = 0.5
        try:
            r.adjust_for_ambient_noise(source, duration=0.25)
        except Exception:
            pass
        try:
            audio = r.listen(source, timeout=timeout, phrase_time_limit=phrase_time_limit)
        except sr.WaitTimeoutError:
            if callback:
                callback("⏱️ Timeout — no speech detected.")
            return ""
        except Exception as e:
            if callback:
                callback(f"⚠️ Microphone error: {e}")
            print("Microphone listen error:", e)
            return ""
    try:
        if callback:
            callback("🤖 Recognizing...")
        print("🤖 Recognizing...")
        query = r.recognize_google(audio, language=get_current_language())
        print(f"🧠 You said: {query}\n")
        if callback:
            callback(f"🧠 You said: {query}")
        # optional: detect language and switch among supported ones
        try:
            detected = detect(query)
            if detected and detected != get_current_language().split('-')[0]:
                short = detected.lower()
                if short in ["en", "hi", "kn"]:
                    set_language(f"{short}-IN")
                    print(f"🔁 Auto-switched CURRENT_LANG to {get_current_language()}")
        except Exception:
            pass
        return query.lower()
    except sr.UnknownValueError:
        if callback:
            callback("❌ Sorry, I couldn’t understand that.")
        speak_text = {
            "hi": "मुझे क्षमा करें, मैं समझ नहीं पाया।",
            "kn": "ಕ್ಷಮಿಸಿ, ನಾನು ಅರ್ಥಮಾಡಿಕೊಳ್ಳಲಿಲ್ಲ.",
        }.get(get_current_language().split('-')[0], "Sorry, I didn’t catch that.")
        speak(speak_text)
        return ""
    except sr.RequestError:
        if callback:
            callback("⚠️ Speech service is unavailable.")
        speak_text = {
            "hi": "स्पीच सर्विस उपलब्ध नहीं है।",
            "kn": "ಸ್ಪೀಚ್ ಸೇವೆ ಲಭ್ಯವಿಲ್ಲ.",
        }.get(get_current_language().split('-')[0], "Speech recognition service is unavailable.")
        speak(speak_text)
        return ""

# ---------------- DISPLAY CALLBACK (frontend registers) ----------------
_DISPLAY_CALLBACK = None

def register_display_callback(fn):
    """
    Frontend should register a callable(fn) that accepts a single text argument.
    Example (frontend): jarvis.register_display_callback(lambda txt: show_output(txt, 'nova'))
    """
    global _DISPLAY_CALLBACK
    _DISPLAY_CALLBACK = fn

# ---------------- GEMINI HELPERS (sync and async) ----------------
def _ask_gemini_sync(question: str) -> str:
    """Blocking Gemini call (returns final text). Also posts to display callback."""
    try:
        if model is None:
            raise RuntimeError("Gemini not initialized.")
        response = model.generate_content(question)
        answer = (response.text or "").strip()
        if not answer:
            answer = "Sorry, I couldn't find an answer."
    except Exception as e:
        print("Gemini sync error:", e)
        answer = "Sorry, I couldn't get an answer right now."

    # send to GUI if registered
    if _DISPLAY_CALLBACK:
        try:
            _DISPLAY_CALLBACK(answer)
        except Exception as e:
            print("Display callback error (gemini sync):", e)
    return answer

def ask_gemini_async(question: str, callback_speak=True, callback_display=None):
    """
    Call Gemini asynchronously and optionally speak/display the answer when ready.
    If callback_display is None the global UI callback registered by register_display_callback()
    will be used (if present).
    """
    def _worker(q):
        try:
            if model is None:
                raise RuntimeError("Gemini model not initialized.")
            response = model.generate_content(q)
            answer = (response.text or "").strip()
            if not answer:
                answer = "Sorry, I couldn't find an answer."
        except Exception as e:
            print("Gemini async error:", e)
            answer = "Sorry, I couldn't get an answer right now."

        disp_cb = callback_display or _DISPLAY_CALLBACK
        if disp_cb:
            try:
                disp_cb(answer)
            except Exception as e:
                print("Display callback error (gemini async):", e)

        if callback_speak:
            speak(answer)
    threading.Thread(target=_worker, args=(question,), daemon=True).start()

# ---------------- BASIC FEATURES ----------------
NOTES = []
REMINDERS = []
ACTIVE_TIMERS = []
ACTIVE_ALARMS = []

def tell_time():
    now = datetime.datetime.now().strftime("%I:%M %p")
    return f"The time is {now}"

def tell_date():
    today = datetime.date.today()
    return f"Today's date is {today.strftime('%B %d, %Y')}"

def search_wikipedia(query):
    try:
        result = wikipedia.summary(query, sentences=2)
        # show full wiki text to GUI if possible
        if _DISPLAY_CALLBACK:
            try:
                _DISPLAY_CALLBACK(result)
            except Exception:
                pass
        return result
    except Exception:
        # fallback to Gemini sync if wikipedia fails
        return _ask_gemini_sync(query) if model else "I couldn't fetch Wikipedia right now."

def open_website(url, name):
    try:
        webbrowser.open_new_tab(url)
        return f"Opening {name}..."
    except Exception:
        return f"Could not open {name}."

def tell_joke():
    try:
        joke = pyjokes.get_joke()
        if _DISPLAY_CALLBACK:
            try:
                _DISPLAY_CALLBACK(joke)
            except Exception:
                pass
        return joke
    except Exception:
        return "I couldn't fetch a joke right now."

def take_screenshot():
    try:
        image = pyautogui.screenshot()
        path = os.path.expanduser("~/Pictures/screenshot.png")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        image.save(path)
        return "Screenshot saved in Pictures folder."
    except Exception as e:
        return f"Screenshot failed: {e}"

def open_app(name):
    name = name.lower()
    try:
        if "notepad" in name:
            os.system("notepad")
            return "Opening Notepad."
        elif "calculator" in name:
            subprocess.Popen("calc.exe")
            return "Opening Calculator."
        elif "command prompt" in name or "cmd" in name:
            os.system("start cmd")
            return "Opening Command Prompt."
        elif "camera" in name:
            subprocess.run("start microsoft.windows.camera:", shell=True)
            return "Opening Camera."
        else:
            return "Sorry, I don’t know that app yet."
    except Exception as e:
        return f"Failed to open app: {e}"

def google_search(term: str):
    term = term.strip()
    if not term:
        return "What should I search on Google?"
    url = f"https://www.google.com/search?q={quote_plus(term)}"
    webbrowser.open_new_tab(url)
    return f"Searching Google for {term}."

def youtube_search(term: str):
    term = term.strip()
    if not term:
        return "What should I search on YouTube?"
    url = f"https://www.youtube.com/results?search_query={quote_plus(term)}"
    webbrowser.open_new_tab(url)
    return f"Searching YouTube for {term}."

# Media & system controls (simple wrappers)
def volume_up():
    pyautogui.press("volumeup")
    return "Increasing volume."

def volume_down():
    pyautogui.press("volumedown")
    return "Decreasing volume."

def volume_mute():
    pyautogui.press("volumemute")
    return "Toggling mute."

def media_play_pause():
    pyautogui.press("playpause")
    return "Toggling play or pause."

def media_next():
    pyautogui.press("nexttrack")
    return "Playing next track."

def media_previous():
    pyautogui.press("prevtrack")
    return "Playing previous track."

def shutdown_pc():
    try:
        os.system("shutdown /s /t 0")
        return "Shutting down the system."
    except Exception as e:
        return f"Shutdown failed: {e}"

def restart_pc():
    try:
        os.system("shutdown /r /t 0")
        return "Restarting the system."
    except Exception as e:
        return f"Restart failed: {e}"

def open_folder(name: str):
    name = name.lower()
    user = os.path.expanduser("~")
    if "downloads" in name:
        path = os.path.join(user, "Downloads")
    elif "documents" in name:
        path = os.path.join(user, "Documents")
    elif "pictures" in name or "photos" in name:
        path = os.path.join(user, "Pictures")
    elif "desktop" in name:
        path = os.path.join(user, "Desktop")
    else:
        return "I don't know that folder."
    if os.path.exists(path):
        try:
            os.startfile(path)
            return f"Opening {os.path.basename(path)} folder."
        except Exception as e:
            return f"Failed to open folder: {e}"
    else:
        return "That folder does not seem to exist."

# Notes & reminders
def add_note(text: str):
    text = text.strip()
    if not text:
        return "What should I note down?"
    NOTES.append(text)
    return f"Noted: {text}"

def list_notes():
    if not NOTES:
        return "You don't have any notes."
    joined = "; ".join(f"{i+1}. {note}" for i, note in enumerate(NOTES))
    return "Here are your notes: " + joined

def clear_notes():
    NOTES.clear()
    return "All notes cleared."

def add_reminder(text: str):
    text = text.strip()
    if not text:
        return "What should I remind you about?"
    REMINDERS.append(text)
    return f"Okay, I'll remember that: {text}"

def list_reminders():
    if not REMINDERS:
        return "You don't have any saved reminders."
    joined = "; ".join(f"{i+1}. {r}" for i, r in enumerate(REMINDERS))
    return "Here are your reminders: " + joined

def clear_reminders():
    REMINDERS.clear()
    return "All reminders cleared."

# Timers & alarms
def _timer_thread(duration_sec: int, label: str):
    finish_time = time.time() + duration_sec
    ACTIVE_TIMERS.append((label, finish_time))
    time.sleep(duration_sec)
    # display and speak
    if _DISPLAY_CALLBACK:
        try:
            _DISPLAY_CALLBACK(f"Timer finished: {label}")
        except Exception:
            pass
    speak(f"Timer finished: {label}")
    try:
        ACTIVE_TIMERS.remove((label, finish_time))
    except ValueError:
        pass

def set_timer_from_text(query: str):
    words = query.split()
    seconds = 0
    for i, w in enumerate(words):
        if w.isdigit() and i + 1 < len(words):
            unit = words[i+1]
            n = int(w)
            if "second" in unit:
                seconds += n
            elif "minute" in unit:
                seconds += n * 60
            elif "hour" in unit:
                seconds += n * 3600
    if seconds <= 0:
        return "I couldn't understand the duration for the timer."
    label = f"{seconds} seconds"
    threading.Thread(target=_timer_thread, args=(seconds, label), daemon=True).start()
    return f"Timer set for {seconds} seconds."

def list_timers():
    if not ACTIVE_TIMERS:
        return "You don't have any running timers."
    parts = []
    now = time.time()
    for label, finish in ACTIVE_TIMERS:
        remaining = int(max(0, finish - now))
        parts.append(f"{label}, {remaining} seconds remaining")
    return "Active timers: " + "; ".join(parts)

def _alarm_thread(alarm_time_str: str):
    try:
        target = datetime.datetime.strptime(alarm_time_str, "%H:%M").time()
    except ValueError:
        return
    while True:
        now = datetime.datetime.now().time()
        if now.hour == target.hour and now.minute == target.minute:
            if _DISPLAY_CALLBACK:
                try:
                    _DISPLAY_CALLBACK(f"Alarm ringing for {alarm_time_str}.")
                except Exception:
                    pass
            speak(f"Alarm ringing for {alarm_time_str}.")
            break
        time.sleep(10)

def set_alarm_from_text(query: str):
    for part in query.replace(".", " ").split():
        if ":" in part:
            pieces = part.split(":")
            if len(pieces) == 2 and all(p.isdigit() for p in pieces):
                h, m = pieces
                try:
                    h = int(h)
                    m = int(m)
                    if 0 <= h <= 23 and 0 <= m <= 59:
                        alarm_time_str = f"{h:02d}:{m:02d}"
                        threading.Thread(target=_alarm_thread, args=(alarm_time_str,), daemon=True).start()
                        ACTIVE_ALARMS.append(alarm_time_str)
                        return f"Alarm set for {alarm_time_str}."
                except ValueError:
                    pass
    return "I couldn't understand the alarm time. Please say something like set alarm for 7:30."

def list_alarms():
    if not ACTIVE_ALARMS:
        return "You don't have any alarms set."
    return "Your alarms are set for: " + ", ".join(ACTIVE_ALARMS)

# ---------------- COMMAND QUEUE (sequential processing) ----------
_COMMAND_QUEUE = queue.Queue()
_COMMAND_WORKER_STARTED = False

def _command_worker():
    """Background worker that processes queued commands one-by-one."""
    while True:
        try:
            item = _COMMAND_QUEUE.get()
            if item is None:
                break
            query = item
            try:
                # process synchronously so Gemini sync occurs inside worker
                result_text = process_command(query, use_async_gemini=False)
                # process_command already calls display callback for sync branches and gemini sync helper does too
                # speak() is called inside process_command; if not, ensure we speak here:
                # (some branches may have returned after speaking already) - to be safe, speak if text returned
                # but avoid double-speak: assume process_command already called speak(response)
            except Exception as e:
                print("Error processing queued command:", e)
            finally:
                _COMMAND_QUEUE.task_done()
        except Exception as e:
            print("Command worker loop error:", e)
            time.sleep(0.5)

def enqueue_command(query: str):
    """
    Public function: add a command to the queue for sequential processing.
    """
    global _COMMAND_WORKER_STARTED
    if not _COMMAND_WORKER_STARTED:
        threading.Thread(target=_command_worker, daemon=True).start()
        _COMMAND_WORKER_STARTED = True
    _COMMAND_QUEUE.put(query)
    return True

# ---------------- PROCESS COMMAND ----------------
def ask_gemini(question):
    # synchronous convenience wrapper (keeps compatibility)
    return _ask_gemini_sync(question)

def process_command(query, use_async_gemini=True):
    """
    Main command processor.
    set use_async_gemini=False when called from the queue worker so Gemini runs synchronously
    and the command fully completes before the next queued command starts.
    """
    if not query:
        return "I didn’t catch that."

    q = query.lower().strip()

    def strip_words(text, words):
        for w in words:
            text = text.replace(w, " ")
        return " ".join(text.split())

    # Small talk / identity
    if "hello" in q or "hey" in q or q.startswith("hi "):
        response = {
            "hi-IN": "नमस्ते! मैं आपकी कैसे मदद करूँ?",
            "kn-IN": "ನಮಸ್ಕಾರ! ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಬಹುದು?",
        }.get(get_current_language(), "Hello! How can I help you?")
    elif "how are you" in q:
        response = "I’m doing great, thank you for asking!"
    elif "your name" in q:
        response = "I am Nova."
    elif "who made you" in q:
        response = "I was created by Vivek, my developer."
    elif "thank you" in q:
        response = "You're welcome!"

    # Time & Date
    elif "time" in q:
        response = tell_time()
    elif "date" in q or "today's date" in q:
        response = tell_date()

    # Screenshot & Jokes
    elif "screenshot" in q:
        response = take_screenshot()
    elif "joke" in q:
        response = tell_joke()

    # Timers & Alarms
    elif "set a timer" in q or ("timer" in q and "set" in q):
        response = set_timer_from_text(q)
    elif "show my timers" in q or "list timers" in q:
        response = list_timers()
    elif "set alarm" in q:
        response = set_alarm_from_text(q)
    elif "show my alarms" in q or "list alarms" in q:
        response = list_alarms()

    # Notes & Reminders
    elif "take a note" in q or "note this" in q or "remember this" in q:
        text = strip_words(q, ["take a note", "note this", "remember this", "nova", "please"])
        response = add_note(text)
    elif "show my notes" in q or "list my notes" in q:
        response = list_notes()
    elif "clear my notes" in q or "delete all notes" in q:
        response = clear_notes()
    elif "remind me" in q or "remember that" in q:
        text = strip_words(q, ["remind me to", "remind me", "remember that", "nova", "please"])
        response = add_reminder(text)
    elif "show my reminders" in q or "list my reminders" in q:
        response = list_reminders()
    elif "clear my reminders" in q or "delete all reminders" in q:
        response = clear_reminders()

    # Google Search
    elif ("search" in q and "google" in q) or q.startswith("google "):
        term = strip_words(q, ["search", "on google", "in google", "google", "for", "about", "please"])
        response = google_search(term)
    elif q.startswith("search "):
        term = strip_words(q, ["search", "on google", "in google", "for", "about", "please"])
        response = google_search(term)

    # YouTube
    elif "youtube" in q and ("search" in q or "play" in q):
        term = strip_words(q, ["search", "on youtube", "in youtube", "youtube", "play", "song", "video", "please"])
        response = youtube_search(term)
    elif "open youtube" in q:
        response = open_website("https://youtube.com", "YouTube")

    # Web Shortcuts
    elif "open google" in q:
        response = open_website("https://google.com", "Google")
    elif "open gmail" in q or "open email" in q:
        response = open_website("https://mail.google.com", "Gmail")
    elif "open maps" in q or "open google maps" in q:
        response = open_website("https://maps.google.com", "Google Maps")
    elif "open drive" in q or "open google drive" in q:
        response = open_website("https://drive.google.com", "Google Drive")
    elif "open stackoverflow" in q or "open stack overflow" in q:
        response = open_website("https://stackoverflow.com", "Stack Overflow")

    # Open Apps & Folders
    elif "open notepad" in q:
        response = open_app("notepad")
    elif "open calculator" in q:
        response = open_app("calculator")
    elif "open command prompt" in q or "open cmd" in q:
        response = open_app("cmd")
    elif "open camera" in q:
        response = open_app("camera")
    elif "open downloads" in q:
        response = open_folder("downloads")
    elif "open documents" in q:
        response = open_folder("documents")
    elif "open pictures" in q or "open photos" in q:
        response = open_folder("pictures")
    elif "open desktop" in q:
        response = open_folder("desktop")

    # Media & Volume
    elif "volume up" in q or "increase volume" in q:
        response = volume_up()
    elif "volume down" in q or "decrease volume" in q:
        response = volume_down()
    elif "mute" in q or "unmute" in q:
        response = volume_mute()
    elif "pause music" in q or "play music" in q or "resume music" in q:
        response = media_play_pause()
    elif "next song" in q or "next track" in q:
        response = media_next()
    elif "previous song" in q or "previous track" in q:
        response = media_previous()

    # Shutdown / Restart
    elif "shutdown" in q and "computer" in q:
        response = "Shutting down the system."
        # display before performing shutdown
        if _DISPLAY_CALLBACK:
            try:
                _DISPLAY_CALLBACK(response)
            except Exception:
                pass
        speak(response)
        shutdown_pc()
        return response
    elif "restart" in q and "computer" in q:
        response = "Restarting the system."
        if _DISPLAY_CALLBACK:
            try:
                _DISPLAY_CALLBACK(response)
            except Exception:
                pass
        speak(response)
        restart_pc()
        return response

    # Wikipedia / General QA
    elif "wikipedia" in q:
        term = q.replace("wikipedia", "").replace("on", "").strip()
        if not term:
            term = "Wikipedia"
        response = search_wikipedia(term)

    # Language controls
    elif q.startswith("language ") or "set language to" in q:
        term = strip_words(q, ["language", "set", "to", "set language to", "please"])
        if set_language(term):
            response = f"Language set to {get_current_language()}."
        else:
            response = "I couldn't set that language. Try English, Hindi, or Kannada."
    elif "what language" in q or "current language" in q:
        response = f"My current language is {get_current_language()}."

    # Exit
    elif "exit" in q or "quit" in q or "stop" in q:
        response = {
            "hi-IN": "ठीक है, ऑफ़लाइन जा रहा हूँ। आपका दिन शुभ हो!",
            "kn-IN": "ಸರಿ, ಆನ್‌ಲೈನ್ ನಿಂತೇನೆ. ನಿಮಗೆ ಶುಭವಾಗಲಿ!",
        }.get(get_current_language(), "Okay, going offline. Have a nice day!")
        if _DISPLAY_CALLBACK:
            try:
                _DISPLAY_CALLBACK(response)
            except Exception:
                pass
        speak(response)
        os._exit(0)

    # Fallback to Gemini
    else:
        if use_async_gemini:
            ask_gemini_async(q, callback_speak=True)
            response = {
                "hi-IN": "ठीक है, मैं देख रहा हूँ।",
                "kn-IN": "ಸರಿ, ನಾನು ಪರಿಶೀಲಿಸುತ್ತಿದ್ದೇನೆ.",
            }.get(get_current_language(), "Let me check that for you. I'll say when I have an answer.")
        else:
            # synchronous Gemini (worker mode) — returns final answer and displays it
            response = _ask_gemini_sync(q)

    # For synchronous branches, display full text in GUI if available
    if _DISPLAY_CALLBACK:
        try:
            _DISPLAY_CALLBACK(response)
        except Exception as e:
            print("Display callback error (sync):", e)

    # Speak quick responses (non-blocking)
    try:
        speak(response)
    except Exception as e:
        print("speak() error:", e)
    return response
