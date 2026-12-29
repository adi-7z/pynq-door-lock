import hashlib
import hmac
import html
import os
from pathlib import Path
import threading
import time
import wave

import numpy as np
import streamlit as st

from engine import ENSEMBLE_THRESHOLD, SINGLE_MODEL_THRESHOLD
from profiles import MAX_VOICE_SAMPLES, Profiles, RATE, VoiceResult, challenge, validate_pin
from uart_bridge import HardwareStatus, UartBridge, available_ports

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
.pl-card {
    border: 1px solid rgba(128, 128, 128, 0.28);
    border-radius: 0.6rem;
    padding: 0.65rem 0.85rem;
    margin: 0.35rem 0 0.75rem 0;
    font-size: 0.9rem;
}
.pl-signals {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.82rem;
    opacity: 0.9;
    margin-top: 0.35rem;
}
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


@st.cache_resource
def hardware_bridge():
    return UartBridge()


@st.cache_resource
def admin_attempts():
    return threading.Lock(), []


gate = Profiles(Path(os.environ["LOCALAPPDATA"]) / "PBLVoiceGateWeb")
bridge = hardware_bridge()
state = st.session_state


def render_pl_signals(hw: HardwareStatus, headline: str):
    st.html(
        f"""<div class="pl-card">
        <div><strong>{headline}</strong></div>
        <div class="pl-signals">
            <span>pin_verified={int(hw.pin_verified)}</span>
            <span>voice_ready={int(hw.voice_ready)}</span>
            <span>unlock={int(hw.unlocked)}</span>
            <span>attempt=#{hw.attempt}</span>
        </div>
        </div>"""
    )


def render_voice_telemetry(report: VoiceResult | None):
    if report is None or report.speaker_similarity is None:
        return
    pct = max(0, min(100, int(round(report.speaker_similarity * 100))))
    cutoff = ENSEMBLE_THRESHOLD if len(report.model_scores) >= 2 else SINGLE_MODEL_THRESHOLD
    parts = []
    if report.model_scores:
        names = {"campplus": "CAM++", "titanet": "TitaNet"}
        breakdown = " · ".join(f"{names.get(k, k)} {v:.2f}" for k, v in report.model_scores.items())
        parts.append(f"<span>{html.escape(breakdown)} (cutoff {cutoff:.2f})</span>")
    if report.transcript:
        parts.append(f'<span>Heard: “{html.escape(report.transcript)}”</span>')
    if report.speech_seconds:
        parts.append(f"<span>Speech: {report.speech_seconds:.1f}s</span>")
    if report.snr_db is not None:
        parts.append(f"<span>SNR: {report.snr_db:.0f} dB</span>")
    status_label = "Verified" if report.passed else "Rejected"
    st.html(
        f"""<div class="pl-card">
        <div><strong>Voice Score ({status_label}): {pct}%</strong> ({report.speaker_similarity:.2f})</div>
        <div class="pl-signals">{"".join(parts)}</div>
        </div>"""
    )


def board_connection_panel():
    label = (
        f"PYNQ-Z2 Bridge · Connected ({bridge.port_name})"
        if bridge.connected
        else "PYNQ-Z2 Bridge · Disconnected (Software keypad mode)"
    )
    with st.expander(label, expanded=False):
        if bridge.connected:
            st.caption(
                f"UART0 ↔ Cortex-A9 ↔ AXI GPIO active on **{bridge.port_name}** (115200 8N1)."
            )
            c1, c2 = st.columns(2)
            if c1.button("Reset PL lock", width="stretch"):
                try:
                    bridge.relock()
                    if state.get("unlocked"):
                        state.pop("unlocked", None)
                    st.rerun()
                except RuntimeError as exc:
                    st.error(str(exc))
            if c2.button("Disconnect board", width="stretch"):
                bridge.disconnect()
                st.rerun()
        else:
            ports = available_ports()
            options = ["Auto-detect"] + [ dev for dev, _ in ports ]
            labels = {"Auto-detect": "Auto-detect PYNQ-Z2 COM port"}
            labels.update(dict(ports))
            chosen = st.selectbox(
                "Serial port",
                options,
                format_func=lambda k: labels.get(k, k),
                key="uart_port_choice",
            )
            if st.button("Connect PYNQ-Z2", type="primary", width="stretch"):
                try:
                    bridge.connect(None if chosen == "Auto-detect" else chosen)
                    st.rerun()
                except RuntimeError as exc:
                    st.error(str(exc))
            st.caption(
                "No board plugged in? Keep disconnected to test profiles, PIN changes, and voice recognition locally."
            )


def phrase_editor(profile):
    with st.expander("Change phrase"):
        answer = st.text_input("New spoken phrase", max_chars=100, key=f"new_phrase_{profile}")
        sample = st.audio_input("Record a sample of your new phrase", sample_rate=RATE,
                                key=f"new_sample_{profile}")
        repeat = st.audio_input("Repeat the new phrase", sample_rate=RATE, key=f"repeat_{profile}")
        if st.button("Save", key=f"save_phrase_{profile}",
                     disabled=not answer.strip() or sample is None or repeat is None):
            try:
                gate.replace_phrase_sample(
                    profile, PHRASE_PROMPT, normalize_phrase(answer), read_audio(sample), read_audio(repeat)
                )
                st.success("Saved")
            except (ValueError, wave.Error) as exc:
                st.error(str(exc))


def voice_calibration_editor(profile):
    count = gate.sample_count(profile)
    with st.expander(f"Add extra voice sample ({count} / {MAX_VOICE_SAMPLES} saved)"):
        msg_key = f"cal_msg_{profile}"
        saved_msg = state.pop(msg_key, None)
        if saved_msg:
            st.success(saved_msg)
        st.caption(
            "Record your phrase on another microphone (such as your phone over ngrok) to improve cross-device accuracy."
        )
        extra_clip = st.audio_input(
            "Record an extra voice sample",
            sample_rate=RATE,
            key=f"cal_audio_{profile}_{count}",
        )
        if st.button(
            "Save extra sample",
            key=f"save_cal_{profile}",
            disabled=extra_clip is None or count >= MAX_VOICE_SAMPLES,
        ):
            try:
                res = gate.add_voice_sample(profile, read_audio(extra_clip))
                state[msg_key] = f"Added sample ({res.speaker_similarity:.2f} match). Total: {gate.sample_count(profile)} / {MAX_VOICE_SAMPLES}."
                st.rerun()
            except (ValueError, wave.Error) as exc:
                st.error(str(exc))


def pin_editor(profile, scope="user"):
    buf_key = f"pin_edit_buf_{scope}_{profile}"
    if buf_key not in state:
        state[buf_key] = ""

    def edit_press(digit):
        state[buf_key] = (state[buf_key] + digit)[:8] if digit else state[buf_key][:-1]

    with st.expander("Change PIN"):
        saved_msg_key = f"pin_saved_msg_{scope}_{profile}"
        saved_msg = state.pop(saved_msg_key, None)
        if saved_msg:
            st.success(saved_msg)
        current = state[buf_key]
        st.text(f"New PIN (4–8 digits, 0–3)   {'●' * len(current)}   [{len(current)}/8]")
        cols = st.columns(5)
        for i in range(4):
            cols[i].button(
                str(i),
                key=f"pin_btn_{scope}_{profile}_{i}",
                on_click=edit_press,
                args=(str(i),),
                width="stretch",
            )
        cols[4].button(
            "⌫",
            key=f"pin_btn_{scope}_{profile}_bs",
            on_click=edit_press,
            args=("",),
            width="stretch",
        )
        if st.button(
            "Save PIN",
            key=f"save_pin_{scope}_{profile}",
            type="primary",
            disabled=not (4 <= len(current) <= 8),
        ):
            try:
                validate_pin(current)
                gate.change_pin(profile, current)
                state[buf_key] = ""
                if bridge.connected and not state.get("unlocked"):
                    bridge.arm_profile(profile, current)
                    state[saved_msg_key] = "PIN updated and loaded onto the PYNQ-Z2."
                elif bridge.connected:
                    state[saved_msg_key] = "PIN saved. Tap Lock to arm the new PIN on the PYNQ-Z2 buttons."
                else:
                    state[saved_msg_key] = "PIN updated."
                st.rerun()
            except (ValueError, RuntimeError) as exc:
                st.error(str(exc))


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


@st.fragment(run_every=1.0)
def poll_board_signin(profile_name: str, board_pin: str):
    if not bridge.connected:
        return
    try:
        hw = bridge.arm_profile(profile_name, board_pin)
    except RuntimeError as exc:
        st.warning(str(exc))
        st.rerun(scope="app")
        return
    if hw.unlocked:
        headline = "PL FSM: UNLOCKED"
    elif hw.voice_ready:
        headline = "PL FSM: PIN accepted on board — record your phrase below (30 s window)"
    else:
        headline = f"PL FSM: Enter your {len(board_pin)}-digit PIN on PYNQ-Z2 buttons BTN0–BTN3"
    render_pl_signals(hw, headline)


@st.fragment(run_every=1.0)
def poll_board_unlocked():
    if not bridge.connected:
        return
    try:
        hw = bridge.status()
    except RuntimeError as exc:
        st.warning(str(exc))
        st.rerun(scope="app")
        return
    render_pl_signals(hw, "PL FSM: UNLOCKED (press Lock or all 4 board buttons to relock)")
    if state.get("hw_unlocked") and not hw.unlocked:
        state.pop("unlocked", None)
        state.pop("hw_unlocked", None)
        st.rerun(scope="app")


board_connection_panel()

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
            draft[index - 1], draft[index] = draft[index], draft[index - 1]
            st.rerun()
        if down.button("Move down", disabled=index == len(draft) - 1):
            draft[index + 1], draft[index] = draft[index], draft[index + 1]
            st.rerun()
        if remove.button("Remove"):
            draft.remove(selected)
            st.rerun()
        pin_editor(selected, scope="admin")
        phrase_editor(selected)
    removed = [n for n in state.original if n not in draft]
    if removed:
        st.text("Pending removal: " + ", ".join(removed))
    if st.button("Save list", type="primary", disabled=draft == state.original):
        try:
            gate.manage(state.original, draft)
            if bridge.connected and bridge.active_profile in removed:
                bridge.select(None)
            if state.get("unlocked") in removed:
                state.pop("unlocked", None)
                state.pop("hw_unlocked", None)
            leave()
        except (ValueError, RuntimeError) as exc:
            st.error(str(exc))
    if st.button("Close editor"):
        leave()
    st.stop()

if state.get("unlocked"):
    st.success("Unlocked")
    st.text(state.unlocked)
    render_voice_telemetry(state.get("last_voice_report"))
    if bridge.connected and state.get("hw_unlocked"):
        poll_board_unlocked()
    pin_editor(state.unlocked, scope="unlocked")
    phrase_editor(state.unlocked)
    voice_calibration_editor(state.unlocked)
    if st.button("Lock"):
        if bridge.connected:
            try:
                bridge.select(None)
            except RuntimeError:
                pass
        state.clear()
        st.rerun()
    st.stop()

if state.pop("just_created_on_board", None):
    st.success("Profile saved and PIN loaded onto PYNQ-Z2. Enter your PIN on BTN0–BTN3 to unlock.")

names = gate.names()
if state.pop("switch_to_signin", False) and names:
    state.profile_mode = "Sign in"
if "profile_mode" not in state:
    state.profile_mode = "Sign in" if names else "New profile"
elif not names and state.profile_mode == "Sign in":
    state.profile_mode = "New profile"
mode = st.radio("Profile", ["Sign in", "New profile"], horizontal=True,
                key="profile_mode", label_visibility="collapsed")
create = mode == "New profile"
if create:
    name = st.text_input("Profile name", max_chars=48).strip()
    answer = st.text_input("Spoken phrase", max_chars=100, placeholder="e.g. blue lantern")
else:
    if not names:
        st.info("Create a profile to get started.")
        st.stop()
    default_idx = names.index(state.preferred_profile) if state.get("preferred_profile") in names else 0
    name = st.selectbox("Profile", names, index=default_idx)
if state.get("context") != (mode, name):
    state.context = (mode, name)
    state.pin = ""
    state.pop("last_voice_report", None)
    state.take = state.get("take", 0) + 1


def press(digit):
    state.pin = (state.pin + digit)[:8] if digit else state.pin[:-1]


use_hardware_pin = bridge.connected and not create
board_pin = gate.get_pin(name) if (not create and name) else None

if use_hardware_pin:
    if board_pin is None:
        st.warning("This older profile needs a 4–8 digit FPGA PIN. Click Edit → Change PIN once.")
    else:
        poll_board_signin(name, board_pin)
else:
    label = "PIN (4–8 digits, 0–3)   " if create else "PIN   "
    st.text(label + "●" * len(state.pin))
    cols = st.columns(5)
    for i in range(4):
        cols[i].button(str(i), on_click=press, args=(str(i),), width="stretch")
    cols[4].button("⌫", on_click=press, args=("",), width="stretch")

if create and answer.strip():
    st.text(f"Say: {answer.strip()}")
clip = st.audio_input(
    "Record your enrollment sample" if create else "Record your phrase",
    sample_rate=RATE,
    key=f"audio{state.take}",
)
repeat = (
    st.audio_input("Repeat the same phrase", sample_rate=RATE, key=f"repeat{state.take}")
    if create
    else None
)

pin_ready = (
    bool(board_pin)
    if use_hardware_pin
    else (4 <= len(state.pin) <= 8 if create else bool(state.pin))
)
if st.button(
    "Save profile" if create else "Unlock",
    type="primary",
    disabled=not (clip and pin_ready and name and (not create or (answer.strip() and repeat))),
):
    try:
        if create:
            validate_pin(state.pin)
            answer = normalize_phrase(answer)
        elif use_hardware_pin:
            hw = bridge.arm_profile(name, board_pin)
            if not hw.voice_ready:
                raise ValueError(
                    "Enter your PIN on the PYNQ-Z2 buttons (BTN0–BTN3) first and wait 1.5 s for LED confirmation."
                )
            attempt_tag = hw.attempt
        else:
            gate.check_pin(name, state.pin)

        audio = read_audio(clip)
        with st.spinner("Checking voice…"):
            if create:
                gate.create(name, state.pin, audio, PHRASE_PROMPT, answer, read_audio(repeat))
                if bridge.connected:
                    bridge.arm_profile(name, state.pin)
                    state.switch_to_signin = True
                    state.preferred_profile = name
                    state.just_created_on_board = True
                    state.pin = ""
                    st.rerun()
            else:
                result = gate.verify_voice(name, audio)
                state.last_voice_report = result
                if use_hardware_pin:
                    ok = bridge.finish(attempt_tag, result.passed)
                    if not result.passed:
                        raise ValueError(result.reason)
                    if not ok:
                        raise RuntimeError("FPGA did not confirm unlock.")
                    state.hw_unlocked = True
                elif not result.passed:
                    raise ValueError(result.reason)
        state.unlocked = name
        state.pin = ""
        st.rerun()
    except (ValueError, RuntimeError, wave.Error) as exc:
        st.error(str(exc))
        render_voice_telemetry(state.get("last_voice_report"))
