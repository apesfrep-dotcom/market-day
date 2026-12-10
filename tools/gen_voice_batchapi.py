#!/usr/bin/env python3
"""Record missing lines with the Gemini Batch API (separate quota from normal calls, half price).
  submit:  GEMINI_API_KEY=... python3 tools/gen_voice_batchapi.py submit
  collect: GEMINI_API_KEY=... python3 tools/gen_voice_batchapi.py collect
One request per line, so no splitting. Every clip is still transcribed and checked against its line."""
import base64, json, os, subprocess, sys, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
KEY = os.environ['GEMINI_API_KEY']; MODEL = 'gemini-3.8-flash-tts'; VOICE = 'Puck'; OUT = 'voice'; STATE = 'tools/.batch_job.json'
STYLE = "Say exactly this and nothing else, in a warm, friendly teacher voice at a calm pace: "
def api(url, body=None, method=None):
    req = urllib.request.Request("https://generativelanguage.googleapis.com/v1beta/" + url, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "x-goog-api-key": KEY}, method=method)
    return json.load(urllib.request.urlopen(req, timeout=300))
lines = json.load(open('voice_lines.json'))
if sys.argv[1] == 'submit':
    todo = [l for l in lines if not os.path.exists(f"{OUT}/{l['id']}.mp3")]
    reqs = [{"request": {"contents": [{"parts": [{"text": STYLE + l['text']}]}], "generationConfig": {"responseModalities": ["AUDIO"],
             "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}, "metadata": {"key": l['id']}} for l in todo]
    r = api(f"models/{MODEL}:batchGenerateContent", {"batch": {"display_name": "market-day-voice", "input_config": {"requests": {"requests": reqs}}}})
    json.dump({"name": r["name"], "count": len(reqs)}, open(STATE, 'w')); print('submitted', r["name"], len(reqs))
else:
    sys.path.insert(0, 'tools')
    st = json.load(open(STATE)); b = api(st["name"]); state = b.get("metadata", {}).get("state") or b.get("state")
    print(state, b.get("metadata", {}).get("batchStats"))
    if state != "BATCH_STATE_SUCCEEDED": sys.exit(0)
    resp = (b.get("response") or b.get("metadata", {}).get("output", {})).get("inlinedResponses", {}).get("inlinedResponses", [])
    # reuse the transcription check from the verified recorder
    src = open('tools/gen_voice_verified.py').read().split("allL = json.load")[0]
    sys.argv = ['x']; ns = {}; exec(src, ns)
    byid = {l['id']: l for l in lines}; os.makedirs('/tmp/vb', exist_ok=True)
    def handle(item):
        k = item.get("metadata", {}).get("key")
        try: pcm = base64.b64decode(item["response"]["candidates"][0]["content"]["parts"][0]["inlineData"]["data"])
        except Exception: return 0
        f = f"/tmp/vb/{k}.mp3"; ns['to_mp3'](pcm, f)
        if ns['similar'](ns['asr'](f), byid[k]['text']) >= 0.88: os.replace(f, f"{OUT}/{k}.mp3"); return 1
        return 0
    with ThreadPoolExecutor(10) as ex: ok = sum(ex.map(handle, resp))
    have = sorted(f[:-4] for f in os.listdir(OUT) if f.endswith('.mp3')); json.dump(have, open(f"{OUT}/manifest.json", 'w'))
    print(f"{len(resp)} responses, {ok} verified; total clips {len(have)} of {len(lines)}")
