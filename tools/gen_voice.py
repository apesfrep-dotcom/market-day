#!/usr/bin/env python3
"""Record every line Market Day can say with a Gemini TTS voice.

  GEMINI_API_KEY=... python3 tools/gen_voice.py [--voice Puck] [--model gemini-3.8-flash-tts] [--only N]

Reads voice_lines.json (made by harvestLines() in index.html), writes voice/<id>.mp3 and
voice/manifest.json. Safe to re-run: clips that already exist are skipped, so a daily quota
stop just means run it again tomorrow. Needs ffmpeg.
"""
import argparse, base64, json, os, subprocess, sys, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor

ap = argparse.ArgumentParser()
ap.add_argument('--voice', default='Puck')
ap.add_argument('--model', default='gemini-3.8-flash-tts')
ap.add_argument('--only', type=int, default=0, help='record only the first N missing lines (for a test)')
ap.add_argument('--workers', type=int, default=4)
ap.add_argument('--lines', default='voice_lines.json')
ap.add_argument('--out', default='voice')
a = ap.parse_args()
KEY = os.environ.get('GEMINI_API_KEY') or sys.exit('Set GEMINI_API_KEY')
STYLE = ("Read this aloud like a warm, encouraging third-grade teacher. Clear, friendly, calm pace, "
         "natural and not over-the-top. Read only the text after the colon: ")
os.makedirs(a.out, exist_ok=True)
lines = json.load(open(a.lines))
todo = [l for l in lines if not os.path.exists(f"{a.out}/{l['id']}.mp3")]
if a.only: todo = todo[:a.only]
print(f"{len(lines)} lines, {len(todo)} to record, voice={a.voice}, model={a.model}", flush=True)

class DailyCap(Exception): pass

def tts(text):
    body = {"contents": [{"parts": [{"text": STYLE + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": a.voice}}}}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{a.model}:generateContent",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    with urllib.request.urlopen(req, timeout=120) as r:
        d = json.load(r)
    part = d["candidates"][0]["content"]["parts"][0]["inlineData"]
    return base64.b64decode(part["data"])

def record(l):
    out = f"{a.out}/{l['id']}.mp3"
    for attempt in range(8):
        try:
            pcm = tts(l['text'])
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-",
                            "-af", "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse",
                            "-b:a", "48k", out], input=pcm, check=True)
            return True
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors='ignore')
            if e.code == 429:
                try: ids = [v.get('quotaId','') for d in json.loads(msg)['error'].get('details',[]) for v in d.get('violations',[])]
                except Exception: ids = []
                print('429', ids, flush=True)
                if ids and all('PerDay' in q for q in ids): raise DailyCap()
            if e.code in (400, 403, 404): print('HTTP', e.code, msg[:300], flush=True); raise SystemExit(1)
            time.sleep(min(60, 5 * 2 ** attempt))
        except (KeyError, IndexError, urllib.error.URLError, TimeoutError):
            time.sleep(min(60, 5 * 2 ** attempt))
    print('gave up:', l['id'], l['text'][:60], flush=True); return False

def manifest():
    have = sorted(f[:-4] for f in os.listdir(a.out) if f.endswith('.mp3'))
    json.dump(have, open(f"{a.out}/manifest.json", 'w'))
    return len(have)

done = 0
try:
    with ThreadPoolExecutor(a.workers) as ex:
        for ok in ex.map(record, todo):
            done += ok
            if done % 25 == 0: print(done, 'recorded', flush=True); manifest()
except DailyCap:
    print('Daily quota reached. Run again later; finished clips are kept.')
print('manifest:', manifest(), 'clips')
