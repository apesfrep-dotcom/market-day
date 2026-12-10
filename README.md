# Market Day

Grade 3 review game for Bridges Unit 4 assessment, pages 1–2 (mass, volume, time). Kids walk a market town map through six stops:

1. **Produce Stand** – add grams / milliliters (scale and pitcher fill up)
2. **Water Works** – how many more liters to fill a tank (overflows or comes up short on wrong answers)
3. **Bakery** – two-step dough problem, then build the equation with *m*
4. **Measure Shop** – mass / length / volume + the right unit
5. **Clock Tower** – read an analog clock, drag hands to set one
6. **Swim Meet** – elapsed time with a jump number line

Wrong answers get a specific hint about the likely mistake. A second miss opens a step-by-step coach that walks the strategy one small step at a time; the student answers every step and the final answer is never shown. Every answer must be labeled with a unit. Report card at the end for the teacher. Progress is saved only in that browser.

## Voice
Every spoken line is listed in `voice_lines.json` (made by `harvestLines()` in the page). Clips live in `voice/<id>.mp3` with `voice/manifest.json`; any line without a clip uses the Chromebook's built-in voice.

```
GEMINI_API_KEY=... python3 tools/gen_voice.py --voice Puck
```
If you change any wording in the game, re-run the harvest and the generator (only new lines get recorded).

One self-contained `index.html`, no libraries or tracking.
