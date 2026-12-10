#!/usr/bin/env python3
"""Record Market Day narration with the Gemini Batch API (own quota, half price).

  GEMINI_API_KEY=... python3 tools/gen_voice_batchapi.py submit [--all]
  GEMINI_API_KEY=... python3 tools/gen_voice_batchapi.py collect

- The voice gets ONLY the line's text (no style directions it could read aloud).
- Batch audio comes back as WAV; it is decoded as WAV (no header click / trailing static),
  trimmed, and given short fades.
- A clip is kept only if (a) its length fits its text and (b) a transcription matches the line
  and contains no extra sentences. Otherwise the game uses the built-in voice for that line.
Clips are written to voice/ with voice/manifest.json."""
import base64, difflib, json, os, re, subprocess, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ['GEMINI_API_KEY']; MODEL = 'gemini-3.8-flash-tts'; VOICE = 'Puck'; ASR = 'gemini-3-flash-preview'
OUT = sys.argv[3] if len(sys.argv) > 3 else 'voice'; STATE = 'tools/.batch_job.json'
def api(u, body=None, timeout=300):
    r = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/" + u, data=json.dumps(body).encode() if body else None,
                               headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
    return json.load(urllib.request.urlopen(r, timeout=timeout))
lines = json.load(open('voice_lines.json')); byid = {l['id']: l['text'] for l in lines}
os.makedirs(OUT, exist_ok=True)

NUMW = {'zero':'0','one':'1','two':'2','three':'3','four':'4','five':'5','six':'6','seven':'7','eight':'8','nine':'9','ten':'10','eleven':'11',
        'twelve':'12','fifteen':'15','twenty':'20','thirty':'30','forty':'40','fifty':'50','hundred':'100','thousand':'1000','oh':'0'}
def norm(t):
    t = t.lower().replace(',', '').replace(':', ' ').replace("o'clock", ' ').replace('shorthand', 'short hand')
    t = re.sub(r'\b1s\b', 'ones', t); t = re.sub(r'\b5s\b', 'fives', t); t = re.sub(r'\b10s\b', 'tens', t)
    t = re.sub(r'\bhundreds\b', '100s', t); t = re.sub(r'\bhundred\b', '100', t); t = re.sub(r'\bfirst\b', '1st', t)
    t = re.sub(r"[^a-z0-9' ]", ' ', t)
    t = re.sub(r'\b(\d{1,2}) (\d{2})\b', r'\1\2', t)
    return [NUMW.get(w, w) for w in t.split() if w not in ('00',)]
def similar(a, b): return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()
def asr(mp3):
    body = {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/mp3", "data": base64.b64encode(open(mp3, 'rb').read()).decode()}},
            {"text": "Transcribe the speech in this audio word for word. It may be very short (even two or three words). "
                     "Write numbers as digits. Output only what is actually said; if nothing is said, output nothing."}]}],
            "generationConfig": {"temperature": 0}}
    for _ in range(4):
        try: return api(f"models/{ASR}:generateContent", body, 120)["candidates"][0]["content"]["parts"][0]["text"].strip()
        except Exception: pass
    return ''

if sys.argv[1] == 'submit':
    todo = lines if '--all' in sys.argv else [l for l in lines if not os.path.exists(f"{OUT}/{l['id']}.mp3")]
    cfg = {"responseModalities": ["AUDIO"], "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}
    q = '--quote' in sys.argv  # quoting nudges the voice to read the line instead of acting on it
    reqs = [{"request": {"contents": [{"parts": [{"text": ('"' + l['text'] + '"') if q else l['text']}]}], "generationConfig": cfg}, "metadata": {"key": l['id']}} for l in todo]
    r = api(f"models/{MODEL}:batchGenerateContent", {"batch": {"display_name": "market-day-voice", "input_config": {"requests": {"requests": reqs}}}})
    json.dump({"name": r["name"], "count": len(reqs)}, open(STATE, 'w')); print('submitted', len(reqs))
else:
    st = json.load(open(STATE)); b = api(st["name"]); s = b.get("metadata", {}).get("state")
    print(s, b.get("metadata", {}).get("batchStats"))
    if s != "BATCH_STATE_SUCCEEDED": sys.exit(0)
    resp = (b.get("response") or b["metadata"].get("output", {})).get("inlinedResponses", {}).get("inlinedResponses", [])
    os.makedirs('/tmp/vb2', exist_ok=True); rej = []
    def handle(it):
        k = it.get("metadata", {}).get("key"); text = byid.get(k)
        try: wav = base64.b64decode(it["response"]["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        except Exception: return 0
        src, f = f"/tmp/vb2/{k}.wav", f"/tmp/vb2/{k}.mp3"; open(src, 'wb').write(wav)
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-af",
            "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,"
            "afade=t=in:d=0.06,areverse,afade=t=in:d=0.02", "-ar", "24000", "-ac", "1", "-b:a", "64k", f], check=True)
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", f], capture_output=True, text=True).stdout)
        words = len(norm(text)); okdur = 0.18 * words + 0.2 <= dur <= 0.62 * words + 1.6
        t = asr(f); r = similar(t, text); extra = len(norm(t)) > len(norm(text)) * 1.2 + 1
        if okdur and r >= 0.85 and not extra: os.replace(f, f"{OUT}/{k}.mp3"); return 1
        rej.append((k, round(dur, 1), round(r, 2), text[:50], t[:60])); return 0
    with ThreadPoolExecutor(10) as ex: ok = sum(ex.map(handle, resp))
    have = sorted(x[:-4] for x in os.listdir(OUT) if x.endswith('.mp3') and x[:-4] in byid)
    json.dump(have, open(f"{OUT}/manifest.json", 'w')); json.dump(rej, open('/tmp/vb2_rejects.json', 'w'))
    print(f"{len(resp)} responses, {ok} verified; {len(have)} of {len(lines)} lines have clips")
