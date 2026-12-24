import hashlib
import hmac
import threading
import time
import os
import sys
import wave
from pathlib import Path

import numpy as np
import streamlit as st
from profiles import Profiles, RATE, challenge

st.set_page_config(page_title="Door Lock", page_icon=":material/lock:")
st.html("""<style>
.stApp, .stApp input, .stApp button, .stApp p, .stApp label,
.stApp [data-baseweb="select"], .stApp [data-testid="stText"] {
    font-family: "SF Pro Text", "SF Pro", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
}
.stMainBlockContainer { max-width: 38rem; padding-top: 2.75rem; }
.stApp h1 {
    font-family: "SF Pro Display", "SF Pro", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif;
    font-size: 2rem; font-weight: 600; letter-spacing: -.02em;
}
[data-testid="stHeadingWithActionElements"] { border-bottom: 1px solid #343637; padding-bottom: .6rem; }
</style>""")
title, edit_action = st.columns([4, 1], vertical_alignment="center")
title.title("Door Lock")
PHRASE_PROMPT = "Speak your saved phrase."


def normalize_phrase(value):
    try:
        return challenge(PHRASE_PROMPT, value)[1]
    except ValueError:
        raise ValueError("Use 1–8 English words. Spell out numbers.") from None

def read_audio(clip):
    clip.seek(0)
    with wave.open(clip, "rb") as src:
        if (src.getnchannels(), src.getsampwidth(), src.getframerate()) != (1, 2, RATE):
            raise ValueError("Record again using the browser microphone.")
        if not RATE // 2 <= src.getnframes() <= RATE * 15:
            raise ValueError("Record between half a second and 15 seconds.")
        return np.frombuffer(src.readframes(src.getnframes()), dtype="<i2").astype("float32") / 32768


gate = Profiles(Path(os.environ["LOCALAPPDATA"]) / "PBLVoiceGateWeb")
state = st.session_state


def board_status():
    try:
        status, attempt, stamp = (gate.path.parent / "vio" / "status").read_text().split()
        if abs(time.time() - int(stamp) / 1000) < 2:
            return status, attempt
    except (OSError, ValueError):
        pass
    return "offline", "-"


@st.fragment(run_every=1)
def board_login():
    status, attempt = board_status()
    if status == "offline":
        st.info("Waiting for Vivado. Run lock_start in the Tcl Console.")
        return
    if status == "unlocked":
        st.success("Unlocked")
        st.caption("Hold all four buttons to reset.")
        return
    if status != "ready" or not attempt.isdecimal():
        if state.get("denial"):
            st.error(state.denial)
        st.info("Enter the PIN on the board.")
        return
    state.pop("denial", None)
    names = gate.names()
    if not names:
        st.info("Create a profile in the laptop app first.")
        return
    name = st.selectbox("Profile", names)
    clip = st.audio_input("Record your phrase", sample_rate=RATE, key=f"{attempt}-{name}")
    if st.button("Unlock", disabled=clip is None, type="primary"):
        try:
            with st.spinner("Checking voice…"):
                result = gate.verify_voice(name, read_audio(clip))
            if board_status() != ("ready", attempt):
                st.error("The PIN session ended. Try again.")
                return
            reply = gate.path.parent / "vio" / f"{attempt}.result"
            # Publish a complete decision for this PIN attempt only.
            temp = reply.with_suffix(f".{os.urandom(8).hex()}.tmp")
            temp.write_text("1" if result.passed else "0")
            try:
                temp.rename(reply)
            finally:
                temp.unlink(missing_ok=True)
            if not result.passed:
                state.denial = result.reason
            st.info("Waiting for the board.")
        except (ValueError, wave.Error, OSError) as exc:
            st.error(str(exc))


if "--board" in sys.argv:
    board_login()
    st.stop()


def phrase_editor(profile):
    with st.expander("Change phrase"):
        answer = st.text_input("New spoken phrase", max_chars=100, key=f"new_phrase_{profile}")
        sample = st.audio_input("Record a sample of your new phrase", sample_rate=RATE,
                                key=f"new_sample_{profile}")
        repeat = st.audio_input("Repeat the new phrase", sample_rate=RATE, key=f"repeat_{profile}")
        if st.button("Save", key=f"save_phrase_{profile}", disabled=not answer.strip() or sample is None or repeat is None):
            try:
                gate.replace_phrase_sample(profile, PHRASE_PROMPT, normalize_phrase(answer), read_audio(sample), read_audio(repeat))
                st.success("Saved")
            except (ValueError, wave.Error) as exc:
                st.error(str(exc))


@st.cache_resource
def admin_attempts():
    return threading.Lock(), []


def authenticate(password):
    lock, failures = admin_attempts()
    with lock:
        now = time.monotonic()
        failures[:] = [at for at in failures if now - at < 60]
        if len(failures) >= 5:
            return "Try again in one minute."
        path = gate.path.parent / "admin.hash"
        if not path.is_file():
            salt = os.urandom(16)
            digest = hashlib.pbkdf2_hmac("sha256", b"1234", salt, 310000)
            path.write_bytes(salt.hex().encode() + b":" + digest.hex().encode())
        salt, digest = path.read_bytes().split(b":")
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt.decode()), 310000)
        if not hmac.compare_digest(actual.hex().encode(), digest):
            failures.append(now)
            return "Incorrect password."
        failures.clear()
        return None


if not state.get("editing") and edit_action.button("Edit"):
    state.editing = True
    st.rerun()

if state.get("editing"):
    def leave():
        for key in ("editing", "admin_until", "original", "draft"):
            state.pop(key, None)
        st.rerun()

    if state.get("admin_until", 0) <= time.monotonic():
        with st.form("admin_login", clear_on_submit=True):
            password = st.text_input("Administrator password", type="password")
            if st.form_submit_button("Continue"):
                error = authenticate(password)
                if error:
                    st.error(error)
                else:
                    state.admin_until = time.monotonic() + 600
                    state.original = gate.names()
                    state.draft = state.original.copy()
                    st.rerun()
        if st.button("Back"):
            leave()
        st.stop()

    st.subheader("Edit profiles")
    draft = state.draft
    if draft:
        selected = st.selectbox("Profile", draft, key="admin_selected")
        index = draft.index(selected)
        up, down, remove = st.columns(3)
        if up.button("Move up", disabled=index == 0):
            draft[index-1], draft[index] = draft[index], draft[index-1]
            st.rerun()
        if down.button("Move down", disabled=index == len(draft)-1):
            draft[index+1], draft[index] = draft[index], draft[index+1]
            st.rerun()
        if remove.button("Remove"):
            draft.remove(selected)
            st.rerun()
        phrase_editor(selected)
    removed = [n for n in state.original if n not in draft]
    if removed:
        st.text("Pending removal: " + ", ".join(removed))
    if st.button("Save list", type="primary", disabled=draft == state.original):
        try:
            gate.manage(state.original, draft)
            if state.get("unlocked") in removed:
                state.pop("unlocked", None)
            leave()
        except ValueError as exc:
            st.error(str(exc))
    if st.button("Close editor"):
        leave()
    st.stop()

if state.get("unlocked"):
    st.success("Unlocked")
    st.text(state.unlocked)
    phrase_editor(state.unlocked)
    if st.button("Lock"):
        state.clear()
        st.rerun()
    st.stop()

names = gate.names()
mode = st.radio("Profile", ["Sign in", "New profile"], horizontal=True,
                index=0 if names else 1, label_visibility="collapsed")
create = mode == "New profile"
if create:
    name = st.text_input("Profile name", max_chars=48).strip()
    answer = st.text_input("Spoken phrase", max_chars=100, placeholder="e.g. blue lantern")
else:
    if not names:
        st.info("Create a profile to get started.")
        st.stop()
    name = st.selectbox("Profile", names)
if state.get("context") != (mode, name):
    state.context = (mode, name)
    state.pin = ""
    state.take = state.get("take", 0) + 1


def press(digit):
    state.pin = (state.pin + digit)[:8] if digit else state.pin[:-1]


st.text("PIN   " + "●" * len(state.pin))
cols = st.columns(5)
for i in range(4):
    cols[i].button(str(i), on_click=press, args=(str(i),), width="stretch")
cols[4].button("⌫", on_click=press, args=("",), width="stretch")
if create and answer.strip():
    st.text(f"Say: {answer.strip()}")
clip = st.audio_input("Record your enrollment sample" if create else "Record your phrase", sample_rate=RATE, key=f"audio{state.take}")
repeat = st.audio_input("Repeat the same phrase", sample_rate=RATE, key=f"repeat{state.take}") if create else None
if st.button("Save profile" if create else "Unlock", type="primary",
             disabled=not (clip and state.pin and name and (not create or (answer.strip() and repeat)))):
    try:
        if create:
            answer = normalize_phrase(answer)
        else:
            gate.check_pin(name, state.pin)
        audio = read_audio(clip)
        with st.spinner("Checking voice…"):
            if create:
                gate.create(name, state.pin, audio, PHRASE_PROMPT, answer, read_audio(repeat))
            else:
                result = gate.verify_voice(name, audio)
                if not result.passed:
                    raise ValueError(result.reason)
        state.unlocked = name
        state.pin = ""
        st.rerun()
    except (ValueError, wave.Error) as exc:
        st.error(str(exc))
