#!/usr/bin/env python3
"""Verified batch recorder for Market Day.

Many lines per TTS request (daily request caps are the bottleneck, not tokens). The batch audio is
cut at pauses chosen by dynamic programming against where each line *should* end (by text length),
and every cut clip is transcribed by a Gemini text model and compared to its script line. Only
clips that match are kept; the rest go back in the queue. A clip that never verifies is never saved,
so the game falls back to the built-in voice for it rather than playing wrong words.

  GEMINI_API_KEY=... python3 tools/gen_voice_verified.py [--batch 20] [--voice Puck]
"""
import argparse, base64, difflib, json, os, re, subprocess, sys, time, random, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
ap = argparse.ArgumentParser()
ap.add_argument('--voice', default='Puck'); ap.add_argument('--model', default='gemini-3.8-flash-tts')
ap.add_argument('--asr', default='gemini-3-flash-preview'); ap.add_argument('--batch', type=int, default=20)
ap.add_argument('--lines', default='voice_lines.json'); ap.add_argument('--out', default='voice')
ap.add_argument('--max-requests', type=int, default=1000); ap.add_argument('--keep-raw', default='')
a = ap.parse_args(); KEY = os.environ.get('GEMINI_API_KEY') or sys.exit('Set GEMINI_API_KEY')
STYLE = ("You are recording narration for a children's math game. Read each line below aloud like a warm, encouraging "
         "third-grade teacher: clear, friendly, calm pace, natural and not over-the-top. Read every line exactly as written, "
         "in order. After each line, stop completely and stay silent for two full seconds before starting the next line. "
         "Do not read anything except the lines.\n\n")
os.makedirs(a.out, exist_ok=True)

class Cap(Exception): pass
def post(model, body, timeout=300):
    for attempt in range(10):
        try:
            req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                  data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "x-goog-api-key": KEY})
            return json.load(urllib.request.urlopen(req, timeout=timeout))
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors='ignore')
            if e.code == 429:
                try: ids = [v.get('quotaId', '') for d in json.loads(msg)['error'].get('details', []) for v in d.get('violations', [])]
                except Exception: ids = []
                if ids and all('PerDay' in q for q in ids): raise Cap(model)
            elif e.code in (400, 403, 404): raise SystemExit(f'HTTP {e.code} {model}: {msg[:300]}')
            time.sleep(min(60, 5 * 2 ** min(attempt, 3)) + random.random() * 4)
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            time.sleep(5 + random.random() * 5)
    return None

def tts(lines):
    d = post(a.model, {"contents": [{"parts": [{"text": STYLE + "\n".join(lines)}]}], "generationConfig": {"responseModalities": ["AUDIO"],
             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": a.voice}}}}})
    return base64.b64decode(d["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]) if d else None

def asr(mp3):
    d = post(a.asr, {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/mp3", "data": base64.b64encode(open(mp3, 'rb').read()).decode()}},
             {"text": "Transcribe this audio exactly, word for word. Write numbers as digits. Output only the transcript."}]}]}, timeout=120)
    try: return d["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception: return ''

NUMW = {'oclock':'', 'zero':'0','one':'1','two':'2','three':'3','four':'4','five':'5','six':'6','seven':'7','eight':'8','nine':'9','ten':'10','eleven':'11','twelve':'12',
        'fifteen':'15','twenty':'20','thirty':'30','forty':'40','fifty':'50','hundred':'100','thousand':'1000',"o'clock":'','oh':'0'}
def norm(t):
    t = t.lower().replace(',', '').replace(':', ' ').replace('shorthand', 'short hand').replace('longhand', 'long hand')
    t = re.sub(r'\b1s\b', 'ones', t); t = re.sub(r'\b10s\b', 'tens', t); t = re.sub(r'\b100s\b', 'hundreds', t); t = re.sub(r'\b5s\b', 'fives', t)
    t = re.sub(r"[^a-z0-9' ]", ' ', t)
    return [NUMW.get(w, w) for w in t.split() if w not in ('00',)] if True else []
def similar(a_, b_):
    x=[w for w in norm(a_) if w]; y=[w for w in norm(b_) if w]
    return difflib.SequenceMatcher(None, x, y).ratio()

def silences(pcm):
    r = subprocess.run(["ffmpeg", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-", "-af", "silencedetect=n=-42dB:d=0.25", "-f", "null", "-"], input=pcm, capture_output=True)
    e = r.stderr.decode(); st = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", e)]; en = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", e)]
    return list(zip(st, en))

def choose_cuts(sil, weights, total):
    """Pick len(weights)-1 pauses, in order, whose positions best fit the expected line ends; longer pauses preferred."""
    n = len(weights) - 1; cand = [((s + e) / 2, e - s) for s, e in sil]
    if len(cand) < n: return None
    W = sum(weights); exp = []; acc = 0
    for w in weights[:-1]: acc += w; exp.append(acc / W * total)
    INF = 1e18; m = len(cand)
    dp = [[INF] * (m + 1) for _ in range(n + 1)]; bk = [[-1] * (m + 1) for _ in range(n + 1)]
    for j in range(m + 1): dp[0][j] = 0
    for i in range(1, n + 1):
        for j in range(i, m + 1):
            best = dp[i][j - 1]; arg = bk[i][j - 1]
            c, dur = cand[j - 1]; cost = dp[i - 1][j - 1] + ((c - exp[i - 1]) / max(1.0, total / (n + 1))) ** 2 * 4 - min(dur, 2.0) * 1.5
            if cost < best: best, arg = cost, j - 1
            dp[i][j], bk[i][j] = best, arg
    cuts = []; j = m
    for i in range(n, 0, -1):
        k = bk[i][j]; cuts.append(cand[k][0]); j = k
    return sorted(cuts)

def to_mp3(pcm, out):
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "-",
        "-af", "silenceremove=start_periods=1:start_threshold=-50dB,areverse,silenceremove=start_periods=1:start_threshold=-50dB,areverse",
        "-b:a", "48k", out], input=pcm, check=True)

def run_batch(group, tag):
    pcm = tts([l['text'] for l in group])
    if not pcm: return []
    if a.keep_raw: open(f"{a.keep_raw}/{tag}.pcm", 'wb').write(pcm)
    total = len(pcm) / 48000
    cuts = choose_cuts([s for s in silences(pcm) if s[0] > 0.2 and s[1] < total - 0.1], [len(l['text']) + 12 for l in group], total)
    if cuts is None: return []
    bounds = [0.0] + cuts + [total]; good = []
    tmp = f"/tmp/vv_{tag}"; os.makedirs(tmp, exist_ok=True)
    files = []
    for i, l in enumerate(group):
        s, e = int(bounds[i] * 24000) * 2, int(bounds[i + 1] * 24000) * 2
        f = f"{tmp}/{l['id']}.mp3"; to_mp3(pcm[s:e], f); files.append((l, f))
    with ThreadPoolExecutor(10) as ex:
        texts = list(ex.map(lambda lf: asr(lf[1]), files))
    # a clip is kept only if its transcript matches one script line of this batch (handles shifted cuts)
    used = set()
    for (l0, f), txt in zip(files, texts):
        best, br = None, 0
        for l in group:
            if l['id'] in used: continue
            r = similar(txt, l['text'])
            if r > br: best, br = l, r
        if best and br >= 0.88:
            used.add(best['id']); os.replace(f, f"{a.out}/{best['id']}.mp3"); good.append(best['id'])
    return good

def manifest():
    have = sorted(f[:-4] for f in os.listdir(a.out) if f.endswith('.mp3')); json.dump(have, open(f"{a.out}/manifest.json", 'w')); return len(have)

allL = json.load(open(a.lines)); reqs = 0
try:
    for rnd in range(4):
        todo = [l for l in allL if not os.path.exists(f"{a.out}/{l['id']}.mp3")]
        if not todo: break
        random.shuffle(todo); bs = max(4, a.batch // (2 ** rnd))
        groups = [todo[i:i + bs] for i in range(0, len(todo), bs)]
        print(f"round {rnd}: {len(todo)} lines in {len(groups)} requests of {bs}", flush=True)
        def job(ix_g):
            ix, g = ix_g; r = run_batch(g, f"r{rnd}_{ix}"); return len(r), len(g)
        with ThreadPoolExecutor(3) as ex:
            for ok, n in ex.map(job, list(enumerate(groups))[: max(0, a.max_requests - reqs)]):
                reqs += 1; print(f"  batch {ok}/{n} verified · total {manifest()}", flush=True)
        if reqs >= a.max_requests: break
except Cap as c:
    print('Daily quota reached for', c, '- run again after it resets; verified clips are kept.')
print('manifest:', manifest())
