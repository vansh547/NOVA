# frontend.py
import tkinter as tk
from tkinter import ttk, messagebox
import threading
import time
import traceback

# try to import your backend (jarvis). If it fails we'll provide graceful errors.
try:
    import jarvis  # backend: must provide listen(), process_command(), speak(), set_language(), get_current_language(), enqueue_command(), register_display_callback(), stop_speaking()
except Exception as e:
    jarvis = None
    print("Warning: could not import jarvis backend:", e)
    print(traceback.format_exc())

# ================= THEME =================
BG_MAIN = "#020617"
BG_CARD = "#020617"
BORDER = "#1f2937"

TEXT_MAIN = "#e5e7eb"
TEXT_SUB = "#9ca3af"
TEXT_USER = "#7dd3fc"
TEXT_NOVA = "#facc15"
TEXT_SYSTEM = "#9ca3af"

ACCENT = "#38bdf8"
ACCENT_HOVER = "#0ea5e9"
STATUS_GREEN = "#22c55e"
STATUS_ORANGE = "#f97316"

FONT_TITLE = ("Segoe UI", 20, "bold")
FONT_SUBTITLE = ("Segoe UI", 10)
FONT_TEXT = ("Consolas", 12)
FONT_ENTRY = ("Segoe UI", 13)
FONT_BUTTON = ("Segoe UI", 11, "bold")

PLACEHOLDER_DEFAULT = "Say 'Hi Nova' or type your question here..."
PLACEHOLDER_HI = "कहें 'हाय नोवा' या अपना प्रश्न यहाँ टाइप करें..."
PLACEHOLDER_KN = "ಹೇಯು 'ಹಾಯ್ ನೋವಾ' ಅಥವಾ ನಿಮ್ಮ ಪ್ರಶ್ನೆಯನ್ನು ಇಲ್ಲಿ ಟೈಪ್ ಮಾಡಿ..."

# ================= ROOT WINDOW =================
root = tk.Tk()
root.title("NOVA - Gemini Voice Assistant")
root.geometry("900x560")
root.minsize(820, 520)
root.configure(bg=BG_MAIN)

# Main card (single panel)
card = tk.Frame(
    root,
    bg=BG_CARD,
    highlightbackground=BORDER,
    highlightcolor=BORDER,
    highlightthickness=1,
    bd=0,
)
card.pack(fill="both", expand=True, padx=20, pady=20)

# ================= HEADER =================
header = tk.Frame(card, bg=BG_CARD)
header.pack(fill="x", padx=18, pady=(14, 6))

title_label = tk.Label(
    header,
    text="NOVA",
    bg=BG_CARD,
    fg=TEXT_NOVA,
    font=FONT_TITLE,
)
title_label.pack(side="left")

subtitle_label = tk.Label(
    header,
    text="Gemini-powered Voice Assistant  •  Say 'Hi Nova' to activate",
    bg=BG_CARD,
    fg=TEXT_SUB,
    font=FONT_SUBTITLE,
)
subtitle_label.pack(side="left", padx=(10, 0), pady=(10, 0))

# language selector (new)
lang_frame = tk.Frame(header, bg=BG_CARD)
lang_frame.pack(side="right", padx=(0, 8), pady=(10, 0))

lang_label = tk.Label(lang_frame, text="Language:", bg=BG_CARD, fg=TEXT_SUB, font=FONT_SUBTITLE)
lang_label.pack(side="left", padx=(0,6))

lang_var = tk.StringVar(value="English")
lang_dropdown = ttk.Combobox(lang_frame, textvariable=lang_var, values=["English", "Hindi", "Kannada"], width=10, state="readonly")
lang_dropdown.pack(side="left")
lang_dropdown.set("English")

# show current language code (debug-friendly)
current_lang_label = tk.Label(lang_frame, text="(en-IN)", bg=BG_CARD, fg=TEXT_SUB, font=("Segoe UI", 9))
current_lang_label.pack(side="left", padx=(8,0))

status_label = tk.Label(
    header,
    text="● LISTENING",
    bg=BG_CARD,
    fg=STATUS_GREEN,
    font=("Segoe UI", 9, "bold"),
)
status_label.pack(side="right", padx=(0, 8), pady=(10, 0))

# Mic toggle button (ON/OFF)
mic_button = tk.Button(
    header,
    text="Mic: ON",
    font=("Segoe UI", 9, "bold"),
    bg=ACCENT,
    fg="black",
)
mic_button.pack(side="right", pady=(10, 0))

def style_button(btn):
    btn.config(
        relief="flat",
        bd=0,
        padx=14,
        pady=4,
        activeforeground="black",
    )
    def _enter(e):
        btn.config(bg=ACCENT_HOVER)
    def _leave(e):
        pass
    btn.bind("<Enter>", _enter)
    btn.bind("<Leave>", _leave)

style_button(mic_button)

# Stop button (so user can interrupt speech)
btn_stop = tk.Button(
    header,
    text="Stop",
    font=("Segoe UI", 9, "bold"),
    bg="#ef4444",
    fg="white",
    command=lambda: (jarvis.stop_speaking() if jarvis else None)
)
btn_stop.pack(side="right", padx=10)
style_button(btn_stop)

# ================= OUTPUT AREA =================
output_frame = tk.Frame(card, bg=BG_CARD)
output_frame.pack(fill="both", expand=True, padx=18, pady=(4, 8))

output_box = tk.Text(
    output_frame,
    bg="#020617",
    fg=TEXT_MAIN,
    font=FONT_TEXT,
    wrap="word",
    relief="flat",
    padx=10,
    pady=10,
    insertbackground=ACCENT,
)
output_box.pack(side="left", fill="both", expand=True)

scroll = tk.Scrollbar(output_frame, command=output_box.yview)
scroll.pack(side="right", fill="y")
output_box.configure(yscrollcommand=scroll.set)

# Tags for different speakers
output_box.tag_config("user", foreground=TEXT_USER, font=("Consolas", 12, "bold"))
output_box.tag_config("nova", foreground=TEXT_NOVA, font=("Consolas", 12, "bold"))
output_box.tag_config("system", foreground=TEXT_SYSTEM, font=("Segoe UI", 10, "italic"))

def show_output(text, tag=None):
    if tag:
        output_box.insert(tk.END, text + "\n\n", tag)
    else:
        output_box.insert(tk.END, text + "\n\n")
    output_box.see(tk.END)

# register display callback so backend can show final text answers
try:
    if jarvis:
        jarvis.register_display_callback(lambda txt: show_output(f"🤖 Nova (text): {txt}", "nova"))
except Exception:
    pass

# ================= INPUT + BUTTONS =================
bottom = tk.Frame(card, bg=BG_CARD)
bottom.pack(fill="x", padx=18, pady=(0, 14))

entry_frame = tk.Frame(bottom, bg=BG_CARD)
entry_frame.pack(side="left", fill="x", expand=True)

entry = tk.Entry(
    entry_frame,
    font=FONT_ENTRY,
    bg="#020617",
    fg=TEXT_SUB,
    relief="flat",
    insertbackground=ACCENT,
)
entry.pack(fill="x", pady=4)

# placeholder management
def set_placeholder_for_code(code):
    if code == "hi-IN":
        ph = PLACEHOLDER_HI
    elif code == "kn-IN":
        ph = PLACEHOLDER_KN
    else:
        ph = PLACEHOLDER_DEFAULT
    entry.delete(0, tk.END)
    entry.insert(0, ph)
    entry.config(fg=TEXT_SUB)

def on_entry_focus_in(event):
    cur = entry.get()
    if cur in (PLACEHOLDER_DEFAULT, PLACEHOLDER_HI, PLACEHOLDER_KN):
        entry.delete(0, tk.END)
        entry.config(fg=TEXT_MAIN)

def on_entry_focus_out(event):
    if not entry.get().strip():
        # try to get current lang from backend if available
        code = "en-IN"
        try:
            if jarvis:
                code = jarvis.get_current_language()
        except Exception:
            pass
        set_placeholder_for_code(code)

entry.bind("<FocusIn>", on_entry_focus_in)
entry.bind("<FocusOut>", on_entry_focus_out)
# init placeholder
set_placeholder_for_code("en-IN")

def on_enter(event):
    handle_text()

entry.bind("<Return>", on_enter)

btn_frame = tk.Frame(bottom, bg=BG_CARD)
btn_frame.pack(side="right", pady=2)

btn_send = tk.Button(
    btn_frame,
    text="Send ▶",
    font=FONT_BUTTON,
    bg=ACCENT,
    fg="black",
    command=lambda: handle_text(),
)
btn_send.grid(row=0, column=0, padx=5)
style_button(btn_send)

# ================= COMMAND HANDLERS =================
def run_query(query: str):
    """Send query to backend and display responses (queued)."""
    if not query:
        return

    try:
        cur_lang = jarvis.get_current_language() if jarvis else "en-IN"
    except Exception:
        cur_lang = "en-IN"

    show_output(f"🧠 You ({cur_lang}): {query}", "user")

    try:
        if not jarvis:
            raise RuntimeError("Backend module 'jarvis' not found.")
        # enqueue command instead of direct processing
        jarvis.enqueue_command(query)
        show_output(f"🤖 Nova: Command queued — I'll handle it in order.", "nova")
    except Exception as e:
        show_output(f"System: Error while queuing command - {e}", "system")
        print("Error in run_query:", e)
        print(traceback.format_exc())

def handle_text():
    """Handle text entered in the entry box."""
    query = entry.get().strip()
    if query in (PLACEHOLDER_DEFAULT, PLACEHOLDER_HI, PLACEHOLDER_KN):
        query = ""
    if query:
        entry.delete(0, tk.END)
        threading.Thread(target=lambda: run_query(query), daemon=True).start()
    else:
        messagebox.showinfo("Info", "Please type something first.")

# ================= CONTINUOUS VOICE LOOP + MIC TOGGLE =================
_listening_enabled = True

def update_mic_ui():
    if _listening_enabled:
        mic_button.config(text="Mic: ON", bg=ACCENT)
        status_label.config(text="● LISTENING", fg=STATUS_GREEN)
    else:
        mic_button.config(text="Mic: OFF", bg=STATUS_ORANGE)
        status_label.config(text="● PAUSED", fg=STATUS_ORANGE)

def toggle_mic():
    global _listening_enabled
    _listening_enabled = not _listening_enabled
    update_mic_ui()
    if _listening_enabled:
        show_output("System: Mic enabled. Say 'Hi Nova' to give a command.", "system")
    else:
        show_output("System: Mic paused. Click 'Mic: ON' to resume listening.", "system")

mic_button.config(command=toggle_mic)

def voice_loop():
    """Background voice loop that calls jarvis.listen() when mic enabled."""
    def ui_callback(status: str):
        try:
            cur = jarvis.get_current_language() if jarvis else "en-IN"
        except Exception:
            cur = "en-IN"
        show_output(f"{status} ({cur})", "system")

    while True:
        if not _listening_enabled:
            time.sleep(0.3)
            continue

        try:
            if not jarvis:
                show_output("System: Backend not available.", "system")
                time.sleep(1)
                continue
            query = jarvis.listen(ui_callback)
            if not _listening_enabled:
                continue
            if query:
                # enqueue voice commands as well
                jarvis.enqueue_command(query)
                show_output(f"🧠 You (voice): {query} — queued", "user")
            else:
                show_output("❌ Didn't catch that.", "system")
        except Exception as e:
            show_output(f"System: Voice error - {e}", "system")
            print("voice_loop error:", e)
            print(traceback.format_exc())
            time.sleep(0.5)

# ================= LANGUAGE DROPDOWN HANDLER =================
def on_language_change(event=None):
    sel = lang_var.get().strip().lower()
    mapping = {"english": "english", "hindi": "hindi", "kannada": "kannada"}
    backend_name = mapping.get(sel, "english")
    ok = False
    try:
        if jarvis:
            ok = jarvis.set_language(backend_name)
        else:
            ok = False
    except Exception as e:
        print("set_language error:", e)
        ok = False

    if ok:
        try:
            code = jarvis.get_current_language() if jarvis else "en-IN"
        except Exception:
            code = {"english":"en-IN","hindi":"hi-IN","kannada":"kn-IN"}.get(backend_name, "en-IN")
        current_lang_label.config(text=f"({code})")
        set_placeholder_for_code(code)
        # play a greeting in the selected language (best-effort)
        greetings = {
            "en-IN": "Hello, I am Nova, your Gemini-powered assistant. Say 'Hi Nova' to start.",
            "hi-IN": "नमस्ते, मैं नोवा हूँ, आपकी असिस्टेंट। शुरू करने के लिए कहें 'हाय नोवा'।",
            "kn-IN": "ನಮಸ್ಕಾರ, ನಾನು ನೋವಾ, ನಿಮ್ಮ ಸಹಾಯಕ. ಪ್ರಾರಂಭಿಸಲು 'ಹಾಯ್ ನೋವಾ' ಹೇಳಿ."
        }
        try:
            if jarvis:
                jarvis.speak(greetings.get(code, greetings["en-IN"]))
        except Exception:
            pass
    else:
        messagebox.showwarning("Language", "Could not switch language in backend.")

lang_dropdown.bind("<<ComboboxSelected>>", on_language_change)

# ================= GREETING =================
def greet():
    try:
        code = jarvis.get_current_language() if jarvis else "en-IN"
    except Exception:
        code = "en-IN"
    greetings = {
        "en-IN": "Hello, I am Nova, your Gemini-powered assistant. Say 'Hi Nova' to start.",
        "hi-IN": "नमस्ते, मैं नोवा हूँ, आपकी असिस्टेंट। शुरू करने के लिए कहें 'हाय नोवा'।",
        "kn-IN": "ನಮಸ್ಕಾರ, 나는 ನೋವಾ, ನಿಮ್ಮ ಸಹಾಯಕ. ಪ್ರಾರಂಭಿಸಲು 'ಹಾಯ್ ನೋವಾ' ಹೇಳಿ."
    }
    text = greetings.get(code, greetings["en-IN"])
    try:
        if jarvis:
            jarvis.speak(text)
    except Exception:
        pass

    show_output(f"🤖 Nova: {text}", "nova")
    show_output("System: Mic is ON. I am always listening. Say 'Hi Nova' before your command.", "system")

    update_mic_ui()
    threading.Thread(target=voice_loop, daemon=True).start()

# start greeting in background so UI appears quickly
threading.Thread(target=greet, daemon=True).start()

# ================= MAINLOOP =================
if __name__ == "__main__":
    root.mainloop()
