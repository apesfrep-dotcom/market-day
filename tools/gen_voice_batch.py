#!/usr/bin/env python3
"""Batch recorder: several lines per Gemini TTS request, split at the pauses.
Each batch is checked (right number of pieces, sane length per character); a batch that
fails the check is re-recorded one line per request. Same outputs as gen_voice.py."""
import argparse, base64, json, os, re, subprocess, sys, time, urllib.error, urllib.request, random
from concurrent.futures import ThreadPoolExecutor
ap = argparse.ArgumentParser()
ap.add_argument('--voice', default='Puck'); ap.add_argument('--model', default='gemini-3.8-flash-tts')
ap.add_argument('--batch', type=int, default=10); ap.add_argument('--workers', type=int, default=3)
ap.add_argument('--lines', default='voice_lines.json'); ap.add_argument('--out', default='voice'); ap.add_argument('--only', type=int, default=0)
a = ap.parse_args(); KEY = os.environ.get('GEMINI_API_KEY') or sys.exit('Set GEMINI_API_KEY')
STYLE1 = ("Read this aloud like a warm, encouraging third-grade teacher. Clear, friendly, calm pace, natural and not over-the-top. Read only the text after the colon: ")
STYLEB = ("Read each line below aloud like a warm, encouraging third-grade teacher: clear, friendly, calm pace, natural and not over-the-top. "
          "Read every line exactly as written, in order, and stop for a long, silent three-second pause after each line. Do not read anything else.\n\n")
os.makedirs(a.out, exist_ok=True)
lines = [l for l in json.load(open(a.lines)) if not os.path.exists(f"{a.out}/{l['id']}.mp3")]
if a.only: lines = lines[:a.only]
print(len(lines), 'to record', flush=True)

def call(text):
    body = {"contents": [{"parts": [{"text": text}]}], "generationConfig": {"responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": a.voice}}}}}
    for attempt in range(12):
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{a.model}:generateContent",
                  data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
            d = json.load(urllib.request.urlopen(req, timeout=300))
            return base64.b64decode(d["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors='ignore')
            if e.code == 429 and 'PerDay' in msg and 'PerMinute' not in msg: print('DAILY CAP', flush=True); os._exit(2)
            if e.code in (400, 403, 404): print('HTTP', e.code, msg[:200], flush=True); os._exit(1)
            time.sleep(min(60, 4 * 2 ** min(attempt, 4)) + random.random() * 3)
        except Exception:
            time.sleep(5 + random.random() * 5)
    return None

def to_mp3(pcm, out):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-",
        "-af", "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse",
        "-b:a", "48k", out], input=pcm, check=True)

def silences(pcm):
    r = subprocess.run(["ffmpeg", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-", "-af", "silencedetect=n=-45dB:d=0.7", "-f", "null", "-"],
                       input=pcm, capture_output=True)
    st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", r.stderr.decode())]
    en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr.decode())]
    return list(zip(st, en))

def single(l):
    pcm = call(STYLE1 + l['text'])
    if pcm: to_mp3(pcm, f"{a.out}/{l['id']}.mp3"); return 1
    return 0

def batch(group):
    if len(group) == 1: return single(group[0])
    pcm = call(STYLEB + "\n".join(l['text'] for l in group))
    if not pcm: return sum(single(l) for l in group)
    total = len(pcm) / 48000
    sil = [s for s in silences(pcm) if s[0] > 0.3 and s[1] < total - 0.05]
    sil = sorted(sorted(sil, key=lambda s: s[1] - s[0], reverse=True)[:len(group) - 1])
    ok = len(sil) == len(group) - 1
    cuts = [0.0] + [(s + e) / 2 for s, e in sil] + [total]
    if ok:
        for i, l in enumerate(group):
            dur = cuts[i + 1] - cuts[i]; spc = dur / max(1, len(l['text']))
            if not (0.035 < spc < 0.2): ok = False; break
    if not ok:
        print('split check failed, recording singly:', len(group), flush=True)
        return sum(single(l) for l in group)
    for i, l in enumerate(group):
        s, e = int(cuts[i] * 24000) * 2, int(cuts[i + 1] * 24000) * 2
        to_mp3(pcm[s:e], f"{a.out}/{l['id']}.mp3")
    return len(group)

def manifest():
    have = sorted(f[:-4] for f in os.listdir(a.out) if f.endswith('.mp3')); json.dump(have, open(f"{a.out}/manifest.json", 'w')); return len(have)

groups = [lines[i:i + a.batch] for i in range(0, len(lines), a.batch)]
done = 0
with ThreadPoolExecutor(a.workers) as ex:
    for n in ex.map(batch, groups):
        done += n; print(done, 'recorded', flush=True); manifest()
print('manifest:', manifest())
