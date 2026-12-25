Threadprint — offline kit · fictional demo

Extract the kit into a new folder. Extract threadprint-demo.zip, then open
threadprint.html in Chrome and choose Play my recap. No account or network
is needed. Preview & share starts with a year-only cover; details are opt-in.
For recovery, open site/index.html in a browser and import threadprint-demo.json.
Keep personal HTML, ZIP and JSON files private, even after a failed extraction.
The HTML contains the private summary; the opening prompt is not encryption.
If the page is blank or stuck, extract a complete ZIP into a fresh folder or
use the clean player and JSON above. Never forward a partial file for help.
Share PNG opens the system picker with just the previewed image on supported
browsers. Canceling does not start a download. If sharing is unavailable,
choose Save PNG and open the saved image to check it before sending.

Use Next, swipe across the story text or press the left/right arrows. Charts
use their own arrow keys. Replay starts over; Close recap returns to the gate.
Recap video starts still with reduced motion. Pick a scene or press Play.
Leaving the tab pauses previews; Resume continues where you left off. A
recording is canceled instead: return to the tab and record again. If recording
is unavailable, try a PNG. Stories and scene captions work without canvas.
Prompts count by message time and runs by request time in the selected zone.
A run requested just after midnight can belong to a prior year's prompt.

Rebuild from this folder with Python 3.9+ and UTC time zone data:
  python3 portable.py rebuilt.zip
Compare the printed SHA-256 with the original kit. Use a new output filename.
The builder creates an isolated fictional database and packages only the listed
source files and generated demo pair. It does not use your T3 history.

To generate just the demo, run from a fresh extraction, before extracting the
nested demo ZIP here (existing files are never replaced):
  python3 tests/fiction.py sample 50000
  python3 site/wrapped.py --db sample/userdata/statev2.sqlite --story site/index.html --zip --year 2026 --timezone UTC --words
The multilingual fixture starts at midnight UTC on January 1. Use UTC to match
all 50,000 prompts. Omit --words to skip the optional vocabulary analysis.
ZIP generation needs the matching bundled player and exporter, and a folder
supporting hard links. If links are unavailable, retry in a fresh folder with
the same options except --zip and open the generated threadprint.html directly.
Use the bundled files for local testing, not the public URLs in the T3 request.

Checks (browser checks need Node.js, python3 and local Playwright with Chromium
and WebKit; set NODE_PATH if needed, and RECORD_VIDEO=1 for video):
  python3 -B tests/test_archive.py
  node tests/journey.cjs new-evidence-folder
  node tests/recipient.cjs new-recipient-folder
  node tests/playback.cjs new-playback-folder
