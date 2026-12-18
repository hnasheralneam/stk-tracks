#!/usr/bin/env python3
"""Generate a heroic Gondorian orchestral-brass looping soundtrack for Minas Tirith.

Produces:
  - tracks/minas_tirith/music/minas_tirith.ogg       (normal lap, 112 BPM, 16-bar seamless loop)
  - tracks/minas_tirith/music/minas_tirith_fast.ogg  (final lap, 128 BPM, 16-bar seamless loop)
  - tracks/minas_tirith/music/minas_tirith.music     (SuperTuxKart XML descriptor)
"""
import math
import os
import subprocess
import wave
import numpy as np

SR = 44100
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "music")


def midi_to_hz(m):
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def brass_note(freq, dur, vel=1.0):
    """Warm French horn / heroic brass ensemble tone with rich harmonics and soft attack."""
    n = int(SR * dur)
    if n <= 0:
        return np.zeros(0, dtype=np.float32)
    t = np.arange(n, dtype=np.float64) / SR
    # Slight vibrato after initial attack
    vib = 1.0 + 0.0035 * np.sin(2.0 * np.pi * 5.2 * t) * np.clip((t - 0.12) / 0.25, 0.0, 1.0)
    phase = 2.0 * np.pi * freq * np.cumsum(vib) / SR
    # Brass harmonic series with brightness envelope
    bright = np.clip(t / 0.09, 0.0, 1.0) * np.exp(-0.55 * t) + 0.35
    sig = (
        1.00 * np.sin(phase)
        + 0.72 * bright * np.sin(2.0 * phase + 0.15)
        + 0.45 * bright * np.sin(3.0 * phase + 0.3)
        + 0.24 * bright * np.sin(4.0 * phase)
        + 0.11 * bright * np.sin(5.0 * phase)
    )
    # Detuned chorus layer for orchestral section width
    sig2 = np.sin(phase * 1.0035 + 0.7) + 0.55 * bright * np.sin(2.0 * phase * 0.9968 + 0.2)
    sig = 0.65 * sig + 0.35 * sig2
    # ADSR envelope
    att = np.clip(t / 0.055, 0.0, 1.0)
    rel = np.clip((dur - t) / 0.09, 0.0, 1.0)
    env = att * rel * (0.72 + 0.28 * np.exp(-1.8 * t))
    return (sig * env * vel * 0.22).astype(np.float32)


def strings_pad(freqs, dur, vel=1.0):
    """Lush orchestral string section chord."""
    n = int(SR * dur)
    t = np.arange(n, dtype=np.float64) / SR
    out = np.zeros(n, dtype=np.float64)
    for f in freqs:
        for det in (-0.004, 0.0, 0.0042):
            p = 2.0 * np.pi * f * (1.0 + det) * t
            # Warm saw-like filtered string spectrum
            s = (
                1.0 * np.sin(p)
                + 0.45 * np.sin(2 * p)
                + 0.22 * np.sin(3 * p)
                + 0.10 * np.sin(4 * p)
                + 0.05 * np.sin(5 * p)
            )
            out += s
    att = np.clip(t / 0.22, 0.0, 1.0)
    rel = np.clip((dur - t) / 0.28, 0.0, 1.0)
    return (out * att * rel * vel * (0.045 / max(1, len(freqs)))).astype(np.float32)


def timpani_hit(freq, dur=0.75, vel=1.0):
    """Orchestral timpani / war drum hit."""
    n = int(SR * dur)
    t = np.arange(n, dtype=np.float64) / SR
    # Slight downward pitch bend on impact
    f_t = freq * (1.0 + 0.18 * np.exp(-24.0 * t))
    phase = 2.0 * np.pi * np.cumsum(f_t) / SR
    body = np.sin(phase) + 0.35 * np.sin(1.5 * phase) * np.exp(-6.0 * t)
    noise = np.random.default_rng(int(freq * 10)).standard_normal(n) * np.exp(-42.0 * t) * 0.25
    env = np.clip(t / 0.004, 0.0, 1.0) * np.exp(-4.2 * t)
    return ((body + noise) * env * vel * 0.38).astype(np.float32)


def snare_march(dur=0.14, vel=1.0, seed=1):
    """Crisp orchestral marching snare tap."""
    n = int(SR * dur)
    t = np.arange(n, dtype=np.float64) / SR
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal(n)
    # Simple high-pass character via diff
    hp = np.diff(noise, prepend=0.0)
    env = np.clip(t / 0.002, 0.0, 1.0) * np.exp(-26.0 * t)
    return (hp * env * vel * 0.12).astype(np.float32)


def add_stereo(buf_l, buf_r, sig, start_idx, pan=0.0):
    """Mix mono signal into stereo buffers with wrap-around for seamless looping."""
    total = len(buf_l)
    n = len(sig)
    gl = math.cos((pan + 1.0) * math.pi * 0.25)
    gr = math.sin((pan + 1.0) * math.pi * 0.25)
    idx = start_idx % total
    if idx + n <= total:
        buf_l[idx:idx + n] += sig * gl
        buf_r[idx:idx + n] += sig * gr
    else:
        first = total - idx
        buf_l[idx:] += sig[:first] * gl
        buf_r[idx:] += sig[:first] * gr
        rem = n - first
        buf_l[:rem] += sig[first:] * gl
        buf_r[:rem] += sig[first:] * gr


def simple_reverb(l, r):
    """Wrap-around cathedral/citadel hall reverb so the loop seam stays completely seamless."""
    delays_ms = [(29, 0.22), (47, 0.17), (73, 0.13), (109, 0.09), (151, 0.06)]
    out_l = l.copy()
    out_r = r.copy()
    for d_ms, gain in delays_ms:
        d = int(SR * d_ms / 1000.0)
        out_l += np.roll(r, d) * gain
        out_r += np.roll(l, int(d * 1.07)) * gain
    return out_l, out_r


def render_track(bpm, fast=False):
    beat = 60.0 / bpm
    bars = 16
    total_beats = bars * 4
    total_samples = int(round(total_beats * beat * SR))
    buf_l = np.zeros(total_samples, dtype=np.float64)
    buf_r = np.zeros(total_samples, dtype=np.float64)

    # 16-bar heroic Gondor progression in D minor / D Dorian:
    # Dm - Bb - C - Dm | Dm - F - C - A7 | Bb - C - Dm - F | Gm - A7 - Bb - C (resolves to Dm!)
    chords = [
        (50, [50, 57, 62, 65]),  # Dm
        (46, [46, 53, 58, 62]),  # Bb
        (48, [48, 55, 60, 64]),  # C
        (50, [50, 57, 62, 65]),  # Dm
        (50, [50, 57, 62, 65]),  # Dm
        (53, [53, 57, 60, 65]),  # F
        (48, [48, 55, 60, 64]),  # C
        (45, [45, 52, 57, 61]),  # A
        (46, [46, 53, 58, 62]),  # Bb
        (48, [48, 55, 60, 64]),  # C
        (50, [50, 57, 62, 65]),  # Dm
        (53, [53, 57, 60, 65]),  # F
        (43, [43, 50, 55, 58]),  # Gm
        (45, [45, 52, 57, 61]),  # A
        (46, [46, 53, 58, 62]),  # Bb
        (48, [48, 55, 60, 64]),  # C
    ]

    # 1. Strings & Low Brass Foundation
    for bar, (bass_m, notes) in enumerate(chords):
        start_s = int(round(bar * 4 * beat * SR))
        pad = strings_pad([midi_to_hz(m) for m in notes], 4.15 * beat, vel=1.05)
        add_stereo(buf_l, buf_r, pad, start_s, pan=-0.18)
        # Low horn / contrabass root
        low = brass_note(midi_to_hz(bass_m - 12), 3.85 * beat, vel=0.72)
        add_stereo(buf_l, buf_r, low, start_s, pan=0.12)

    # 2. Heroic Gondor Brass Fanfare Melody (beats, midi_note, dur_beats, vel)
    melody = [
        # Bars 1-4: Noble rising call of the White City
        (0.0, 62, 1.5, 1.0), (1.5, 65, 0.5, 0.9), (2.0, 69, 2.0, 1.05),
        (4.0, 70, 1.5, 1.0), (5.5, 69, 0.5, 0.9), (6.0, 65, 2.0, 0.95),
        (8.0, 67, 1.5, 1.0), (9.5, 69, 0.5, 0.95), (10.0, 72, 1.5, 1.05), (11.5, 70, 0.5, 0.9),
        (12.0, 69, 3.5, 1.05),
        # Bars 5-8: Soaring Citadel ascent
        (16.0, 69, 1.5, 1.0), (17.5, 72, 0.5, 0.95), (18.0, 74, 2.0, 1.15),
        (20.0, 77, 1.5, 1.15), (21.5, 76, 0.5, 1.0), (22.0, 72, 2.0, 1.05),
        (24.0, 74, 1.0, 1.0), (25.0, 72, 1.0, 0.95), (26.0, 70, 1.0, 0.95), (27.0, 69, 1.0, 0.95),
        (28.0, 69, 2.0, 1.0), (30.0, 67, 1.5, 0.9),
        # Bars 9-12: Charge across the Pelennor
        (32.0, 70, 1.0, 1.05), (33.0, 70, 0.5, 0.9), (33.5, 72, 0.5, 0.95), (34.0, 74, 2.0, 1.1),
        (36.0, 72, 1.0, 1.0), (37.0, 74, 1.0, 1.05), (38.0, 76, 2.0, 1.1),
        (40.0, 77, 1.5, 1.15), (41.5, 74, 0.5, 1.0), (42.0, 72, 1.0, 1.0), (43.0, 69, 1.0, 1.0),
        (44.0, 72, 3.5, 1.05),
        # Bars 13-16: Triumphant cadence back to D minor
        (48.0, 70, 1.5, 1.0), (49.5, 69, 0.5, 0.95), (50.0, 67, 2.0, 1.0),
        (52.0, 69, 1.5, 1.05), (53.5, 70, 0.5, 1.0), (54.0, 73, 2.0, 1.1),
        (56.0, 74, 1.5, 1.15), (57.5, 72, 0.5, 1.0), (58.0, 70, 1.0, 1.0), (59.0, 69, 1.0, 1.0),
        (60.0, 67, 1.5, 1.0), (61.5, 69, 0.5, 1.0), (62.0, 72, 1.8, 1.1),
    ]
    for b_pos, m_note, d_b, vel in melody:
        st = int(round(b_pos * beat * SR))
        sig = brass_note(midi_to_hz(m_note), d_b * beat * 0.96, vel=vel)
        add_stereo(buf_l, buf_r, sig, st, pan=0.08)
        # Heroic octave horn doubling on accented phrases
        if vel >= 1.05:
            sig_oct = brass_note(midi_to_hz(m_note - 12), d_b * beat * 0.96, vel=vel * 0.55)
            add_stereo(buf_l, buf_r, sig_oct, st, pan=-0.22)

    # 3. Driving Timpani & Marching Snare Percussion
    for bar, (bass_m, _) in enumerate(chords):
        root_hz = midi_to_hz(bass_m - 12)
        fifth_hz = midi_to_hz(bass_m - 5)
        for sub_b, hz, v in (
            (0.0, root_hz, 1.0),
            (1.5, fifth_hz, 0.65),
            (2.0, root_hz, 0.82),
            (3.0, fifth_hz, 0.72),
            (3.5, root_hz, 0.78 if fast else 0.55),
        ):
            st = int(round((bar * 4 + sub_b) * beat * SR))
            add_stereo(buf_l, buf_r, timpani_hit(hz, 0.65, vel=v), st, pan=-0.1)
        # Marching snare pattern
        snare_beats = [0.0, 1.0, 2.0, 2.5, 3.0, 3.5] if fast else [1.0, 2.5, 3.0]
        for sb in snare_beats:
            st = int(round((bar * 4 + sb) * beat * SR))
            add_stereo(buf_l, buf_r, snare_march(0.13, vel=0.85 if sb in (1.0, 3.0) else 0.55, seed=bar * 10 + int(sb * 4)), st, pan=0.25)

    # 4. Hall reverb & soft limiting
    out_l, out_r = simple_reverb(buf_l, buf_r)
    peak = max(np.max(np.abs(out_l)), np.max(np.abs(out_r)), 1e-6)
    scale = 0.88 / peak
    stereo = np.stack([np.tanh(out_l * scale), np.tanh(out_r * scale)], axis=1)
    return (stereo * 32767.0).astype(np.int16)


def write_ogg(samples, ogg_path):
    wav_path = ogg_path + ".tmp.wav"
    with wave.open(wav_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(samples.tobytes())
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", wav_path, "-c:a", "libvorbis", "-q:a", "5", ogg_path],
        check=True,
    )
    os.remove(wav_path)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    print("Synthesizing Minas Tirith normal theme (112 BPM)...")
    write_ogg(render_track(112.0, fast=False), os.path.join(OUT_DIR, "minas_tirith.ogg"))
    print("Synthesizing Minas Tirith final-lap theme (128 BPM)...")
    write_ogg(render_track(128.0, fast=True), os.path.join(OUT_DIR, "minas_tirith_fast.ogg"))
    music_xml = """<?xml version="1.0"?>
<music title    = "March of the White City"
       composer = "Antigravity"
       file     = "minas_tirith.ogg"
       fast     = "true"
       fast-filename = "minas_tirith_fast.ogg"
       gain     = "0.95"/>
"""
    with open(os.path.join(OUT_DIR, "minas_tirith.music"), "w") as f:
        f.write(music_xml)
    print(f"Wrote music files to {OUT_DIR}")


if __name__ == "__main__":
    main()
