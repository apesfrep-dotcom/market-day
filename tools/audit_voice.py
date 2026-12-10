#!/usr/bin/env python3
"""Strict re-check of every clip: the transcript must match the line, add no numbers that are not in
the line (no spoken answers), and add no extra words beyond a tiny tolerance. Failures move to voice_rejected/."""
import json, os, sys
sys.argv = ['x', 'collect']
src = open('tools/gen_voice_batchapi.py').read().split("if sys.argv[1] == 'submit':")[0]; ns = {}; exec(src, ns)
os.makedirs('voice_rejected', exist_ok=True)
from concurrent.futures import ThreadPoolExecutor
def nums(ws): return [w for w in ws if any(c.isdigit() for c in w)]
def check(k):
    text = ns['byid'][k]; f = f"{SRC}/{k}.mp3"
    best = None
    for _ in range(2):
        t = ns['asr'](f); a, b = ns['norm'](t), ns['norm'](text)
        extra_nums = [n for n in nums(a) if n not in nums(b)]
        ok = ns['similar'](t, text) >= 0.85 and not extra_nums and len(a) <= len(b) + max(1, len(b) // 10)
        if ok:
            if SRC != 'voice': os.replace(f, f"voice/{k}.mp3")
            return None
        best = (k, text[:60], t[:70])
    if SRC == 'voice': os.replace(f, f"voice_rejected/{k}.mp3")
    return best
SRC = sys.argv_dir if hasattr(sys,'argv_dir') else os.environ.get('AUDIT_DIR','voice')
ids = [f[:-4] for f in os.listdir(SRC) if f.endswith('.mp3')]
with ThreadPoolExecutor(10) as ex: bad = [b for b in ex.map(check, ids) if b]
have = sorted(x[:-4] for x in os.listdir('voice') if x.endswith('.mp3') and x[:-4] in ns['byid']); json.dump(have, open('voice/manifest.json', 'w'))
for b in bad[:15]: print(b)
print(f"checked {len(ids)}, rejected {len(bad)}, kept {len(have)}")
