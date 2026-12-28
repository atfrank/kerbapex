"""Builds the tutorial page, docs/tutorial/index.html, from the texts below and the pictures of tutorial_shots.py.

  python packaging/make_tutorial.py [--single OUT.html]        (--single: also one file with the pictures inside, to send to somebody)

A picture's notes are (where, title, text). `where` is the text on a button ("Save"), a stretch between two parts ("Game .. Style"), either
with #2 for the second one, or x, y, width, height in the picture's own pixels. The places of the panel's buttons come from the .json beside
each picture, so new pictures keep the numbers in the right spots.
"""
import base64
import html
import json
import re
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent / "docs" / "tutorial"
IMG = HERE / "img"
PAD = 3


def size(name: str) -> tuple:
    b = (IMG / f"{name}.png").read_bytes()[16:24]
    return struct.unpack(">II", b)


def find(parts: list, text: str) -> tuple:
    text, _, n = text.partition("#")
    hits = [p for p in parts if p["text"].strip().lstrip("● ") == text.strip()]
    if not hits:
        hits = [p for p in parts if p["text"].strip().startswith(text.strip())]
    if len(hits) < int(n or 1):
        raise SystemExit(f"no part {text!r}")
    p = hits[int(n or 1) - 1]
    return p["x"], p["y"], p["x"] + p["w"], p["y"] + p["h"]


def place(name: str, where) -> tuple:
    if not isinstance(where, str):
        x, y, w, h = where
        return x, y, w, h
    parts = json.loads((IMG / f"{name}.json").read_text(encoding="utf-8"))["parts"]
    rs = [find(parts, t) for t in where.split(" .. ")]
    x0, y0, x1, y1 = min(r[0] for r in rs) - PAD, min(r[1] for r in rs) - PAD, max(r[2] for r in rs) + PAD, max(r[3] for r in rs) + PAD
    return x0, y0, x1 - x0, y1 - y0


def shot(name: str, alt: str, notes=(), wide: int = 0) -> str:
    """A picture with numbered frames, and the list that explains them."""
    w, h = size(name)
    marks = legend = ""
    for i, (where, title, text) in enumerate(notes, 1):
        x, y, bw, bh = place(name, where)
        marks += (f'<span class="mark" style="left:{x / w:.3%};top:{y / h:.3%};width:{bw / w:.3%};height:{bh / h:.3%}"><b>{i}</b></span>')
        legend += f"<li><strong>{title}</strong> {text}</li>"
    style = f' style="max-width:{wide}px"' if wide else ""
    return (f'<figure><div class="scroll"><div class="shot"{style}><img src="img/{name}.png" width="{w}" height="{h}" loading="lazy" alt="{html.escape(alt)}">{marks}</div></div>'
            + (f'<ol class="legend">{legend}</ol>' if legend else f"<figcaption>{alt}</figcaption>") + "</figure>")


def small(*items) -> str:
    return '<div class="grid">' + "".join(
        f'<figure><img src="img/{n}.png" width="{size(n)[0]}" height="{size(n)[1]}" loading="lazy" alt="{html.escape(t)}"><figcaption>{t}</figcaption></figure>' for n, t in items) + "</div>"


def table(head: tuple, *rows) -> str:
    return ('<div class="scroll"><table><thead><tr>' + "".join(f"<th>{c}</th>" for c in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table></div>")


def tip(text: str) -> str:
    return f'<p class="tip">{text}</p>'


def code(text: str) -> str:
    return f"<pre>{html.escape(text)}</pre>"


SECTIONS = [
("start", "Install and start", f"""
<p>KerbApex is a race engineer who talks to you on the radio while you drive, a see-through overlay over the game, and a studio that records your
races. It works with <strong>RaceRoom Racing Experience</strong> (nearly everything) and <strong>Le Mans Ultimate</strong> (coaching and the race
page; the tutorial says where a feature works in one game only).</p>
<h3>Install it once</h3>
<ol class="steps">
<li>Install <a href="https://www.python.org">Python</a> 3.11 or newer and ffmpeg (<code>winget install Gyan.FFmpeg</code>).</li>
<li>Download KerbApex from <a href="https://github.com/atfrank/kerbapex">GitHub</a> (green <em>Code</em> button, <em>Download ZIP</em>) and unpack it.</li>
<li>Open a terminal in that folder and run these lines, one after the other:
{code('''cd DriverDirector
python -m venv .venv
.venv\\Scripts\\python -m pip install -e .[dev]
cd ..\\StintRadio
python -m venv .venv
.venv\\Scripts\\python -m pip install -e ..\\DriverDirector -e .[dev]''')}</li>
<li>Only for Le Mans Ultimate: turn <strong>Enable Plugins</strong> on in the game's settings and restart the game once. RaceRoom needs nothing.</li>
<li>Set the game to <strong>borderless or windowed</strong> mode. No overlay can be drawn over exclusive fullscreen.</li>
</ol>
<h3>Every time you race</h3>
<ol class="steps">
<li>Double-click <strong>Start KerbApex.bat</strong> in the <code>StintRadio</code> folder.</li>
<li>Press <strong>Start everything</strong>. Before or after the game starts, it does not matter.</li>
<li>Go on track. The engineer checks in and the overlay appears. Drive a few clean laps on a new car or track: he needs one lap to compare with.</li>
</ol>
"""),
("control", "The Control tab", "<p>The first tab starts and stops everything and shows what is running.</p>" + shot("panel-control", "The Control tab with everything running", [
    ((42, 204, 446, 206), "What is running.", "Green is good. <em>Race engineer</em> says <em>waiting</em> until you are on track, then <em>driving</em>. With two copies of something running, this line tells you which button to press."),
    ("Start everything", "Start everything", "starts the engine, the engineer and one overlay. This is the only button you need."),
    ("Stop everything", "Stop everything", "closes all of it. Closing this window does not: KerbApex carries on without it."),
    ("StintRadio + engineer .. Stop", "Engine and engineer", "on their own, without the overlay."),
    ("Overlay#2 .. Move / resize", "Overlay", "on its own. <em>Move / resize</em> unlocks it, so you can drag it with the mouse; press again to lock it."),
    ("Housekeeping .. Reset everything", "Housekeeping.", "<em>Clear stray overlays</em> when you see two of them. <em>Reset everything</em> ends all copies and starts one of each. Not during a race."),
    ("Dashboards .. Copy laptop address", "Dashboards", "open in your browser. <em>Copy laptop address</em> is for a laptop or phone on the same network."),
])),
("settings", "The Settings tab", "<p>The options you change most. All of them, with their defaults, are in the <a href=\"../SETTINGS.md\">settings list</a>.</p>" + shot("panel-settings", "The Settings tab", [
    ((36, 204, 555, 128), "Game and names.", "Leave the game on <em>auto</em>: it follows whichever sim you start. The engineer calls you by your name, and answers to his."),
    ((36, 336, 555, 84), "Voice", "and how loud he is. See <a href=\"#voices\">the voices</a>."),
    ((36, 423, 555, 85), "Style and amount.", "<em>engineer</em> is the race engineer; <em>countdown</em> only counts you down to every braking point. <em>quiet</em> keeps the urgent calls, <em>chatty</em> says more."),
    ((36, 510, 555, 86), "Talking.", "Push-to-talk ends by itself when you stop talking. <em>Lively</em> varies his sentences."),
    ((36, 598, 555, 80), "Braking help.", "The spoken countdown (<em>focus</em>: only the corner you are working on, <em>all</em>, or <em>off</em>), and the one on the overlay."),
    ((36, 683, 555, 88), "Coaching.", "How many laps of full coaching before he only speaks up when it matters, and the briefing before a session."),
    ((612, 204, 555, 171), "Corner calls.", "He describes each corner for the first laps, then says its number and which board or landmark to brake at. Each can be off."),
    ((612, 379, 555, 42), "Race reference.", "<em>leader</em>: in a race, the fastest lap so far. <em>best</em>: always your own best lap."),
    ((612, 423, 555, 85), "Sound.", "The team-radio effect, and natural pauses between his sentences."),
    ((612, 510, 555, 129), "Asking questions:", "hands-free by name, or with a button. <code>joy1:5</code> is button 5 of the first wheel or button box."),
    ((612, 640, 555, 131), "Laptop page, data, force feedback.", "Let other devices open the race page; save the game's data for later; say when the force feedback is too strong or too weak."),
    ("Save .. Revert", "Save", "writes the changes. <em>Save and restart coach</em> also uses them at once."),
])),
("engineer", "The race engineer", f"""
<p>He speaks only on the straights, never close to a braking point. He says one thing at a time and does not repeat himself every lap.</p>
{table(("When", "What you hear"),
 ("Before a session", "In RaceRoom: the lap to beat and up to three corners where your earlier runs here lost the most, with the reason."),
 ("On the grid", "The length of the race and your place. Yellows, blue flags and braking calls start 30 seconds after green, gaps after lap one."),
 ("Start of a lap", "One plan with up to three things to try: \u201cbrake ten metres later at turn five\u201d. After a few laps he tells you whether it is fixed, better or still there."),
 ("After a lap", "Your time, the gap to the reference, and the corner that cost the most with the reason. After the first laps only when something changed."),
 ("Before a corner", "Its number and where to brake: \u201cTurn one, brake just after the hundred board.\u201d For your focus corner a countdown and the gear."),
 ("In a race", "Places, gaps and drivers by name, where you lose time to the car ahead, flags, penalties, faster traffic, fuel and tyres to the flag, when to box."),
 ("In the pits", "Tyre wear on the way in, out-lap on the way out. No corner talk, and those laps do not count."))}
<h3 id="talk">Talk to him</h3>
<p>Questions need an ElevenLabs key (it turns your speech into text) and a microphone. Free answers also need the Claude command-line program, signed in.</p>
<ul>
<li><strong>With a button:</strong> turn on <em>Push-to-talk questions</em>. Press once, ask, stop talking.</li>
<li><strong>Hands-free:</strong> give him a name and turn on <em>Always listen for the engineer's name</em>. Say \u201cHi Sam, how much fuel do I have left?\u201d, or
\u201cHi Sam\u201d and wait for \u201cGo ahead\u201d. Wear a headset, so the microphone does not hear him.</li>
</ul>
{table(("Say", "What happens"),
 ("\u201cWhere am I losing time?\u201d", "The corners that cost the most."),
 ("\u201cCompare my corner speeds and braking points with the leader\u201d", "In a race, after three clean laps of the leader and one of yours: about how much minimum speed, braking distance and time you lose, and where."),
 ("\u201cHow much fuel?\u201d \u00b7 \u201cDo I need to pit?\u201d \u00b7 \u201cHow are my tyres?\u201d", "Measured values, projected to the flag."),
 ("\u201cWhat times are the others doing?\u201d \u00b7 \u201cDo I have damage?\u201d", "Last and best laps, the fastest in each class; the state of your car."),
 ("\u201cSet the next stop to forty litres, mediums, all four\u201d \u00b7 \u201cBox on lap 32\u201d \u00b7 \u201cRead back the pit menu\u201d", "He keeps the pit plan. In RaceRoom you set the menu yourself and he says what still differs. In Le Mans Ultimate he can set it, if you turn that on."),
 ("\u201cI changed my rear wing to six\u201d", "After three clean laps he reports what it did to lap time, sectors, speed and tyres. In RaceRoom, for brake bias, ABS, traction control and engine map he notices the change himself, and says keep or revert."),
 ("\u201cUpdate my setup\u201d (Le Mans Ultimate)", "A few small changes from your run, in a new setup file beside yours. Load it in the garage. Yours is never changed."),
 ("\u201cCheck my tyres in three laps\u201d \u00b7 \u201cTell me when the gap behind drops under a second\u201d \u00b7 \u201cTell me when the tyres are up to temperature\u201d", "A job he does once. At most eight at a time."),
 ("\u201cRemember that I want no tyre talk before lap five\u201d \u00b7 \u201cForget that\u201d", "Notes he keeps, also after a restart."),
 ("\u201cStop the braking calls\u201d \u00b7 \u201cBraking calls back on\u201d", "Silences only the countdown, the turn numbers and where to brake."),
 ("\u201cHide the braking guide\u201d \u00b7 \u201cShow the braking guide\u201d", "The countdown on the overlay."),
 ("\u201cTurn three, brake at the bridge\u201d \u00b7 \u201cThere are no boards at turn five\u201d", "Your own landmarks, kept for that track. Boards are otherwise worked out from distances and may not really be there."),
 ("\u201cLook for the braking boards\u201d", "Over the next laps he takes pictures of the game at the braking points, and Claude reads which boards stand there. \u201cStop taking pictures\u201d ends it."),
 ("Anything he cannot do yet", "Claude builds it on a copy of the code while you drive. It goes in only if all tests pass, and StintRadio restarts itself. This uses your Claude usage; <code>live.build_requests</code> turns it off."))}
<h3 id="voices">The voices</h3>
{table(("Voice", "What it is", "What it needs"),
 ("<code>windows</code>", "The plain Windows voice, the default", "Nothing"),
 ("<code>kokoro</code>", "Natural, free, made on your processor", "<code>.venv\\\\Scripts\\\\python -m stintradio kokoro install</code> once, about 0.5 GB"),
 ("<code>qwen</code>", "The voice of any short recording, made on your graphics card. Only use a voice you have the right to use.", "Set up by hand, about 3 GB of graphics memory; see the <a href=\"../USER_GUIDE.md\">user guide</a>"),
 ("<code>elevenlabs</code>", "Your own cloned voice, from the internet, paid", "A key in the environment variable <code>ELEVENLABS_API_KEY</code> and your voice's id in the settings file")).replace(chr(92)*2, chr(92))}
"""),
("overlay", "The overlay over the game", "<p>A window with no background: you see only the drawing, and the game everywhere else. (The dark background here stands in for the game.)</p>" + shot("overlay-default", "The overlay", [
    ((22, 26, 200, 66), "Your delta", "to the reference lap. Green is faster, red is slower."),
    ((240, 30, 702, 58), "The sectors,", "each against the reference. The dashed one is the sector you are in."),
    ((205, 98, 165, 105), "You and the cars around you.", "White with the ring is you, green is the car ahead, yellow the one behind."),
    ((672, 150, 24, 62), "Red stretches", "are where the reference lap brakes."),
    ((20, 508, 372, 100), "The next turn:", "its number, the distance, what it is like and the gear."),
    ((406, 508, 186, 100), "Work on:", "the three corners where you can win the most, and how."),
]) + "<h3>The braking guide</h3><p>Close to a corner, the next turn becomes a countdown to the reference's braking point. It needs a reference lap.</p>"
 + small(("overlay-guide", "120 metres to go: the bar fills up as you get closer."), ("overlay-brake-now", "At the braking point."), ("overlay-edit", "Unlocked with Ctrl+Alt+O: drag it, or pull its corner. Press it again to lock."), ("overlay-light", "The light look."))
 + "<h3>Four shapes</h3>" + small(("overlay-wide", "Wide"), ("overlay-square", "Square"), ("overlay-tall", "Tall"), ("overlay-banner", "Banner"))),
("overlay-tab", "The Overlay tab", shot("panel-overlay", "The Overlay tab", [
    ("Shape .. Banner", "Shape.", "Changes show within a second while the overlay runs."),
    ("Size (pixels) .. Smaller", "Size,", "exact in pixels or a step at a time."),
    ((37, 284, 903, 52), "Place:", "which corner of the game window, and how far from the edges."),
    ("Look .. Border", "Look:", "dark or light, with or without the KerbApex mark and a border."),
    ("How solid ..    30 % to 100 %", "How solid", "the drawing is."),
    ("Window .. Browser window", "Window.", "Keep <em>See-through</em>. The browser window is the older kind; the choice counts from the next start."),
    ("Reset the layout .. Move / resize with the mouse", "Start over, or drag it", "with the mouse."),
]) + "<h3>Keys</h3><p>They work while the game has the focus.</p>" + table(("Key", "What it does"),
    ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>O</kbd>", "Unlock to move and resize, and lock again"), ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>S</kbd>", "Next shape"),
    ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>=</kbd> or <kbd>-</kbd>", "Bigger or smaller"), ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>B</kbd>", "Border"),
    ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>M</kbd>", "KerbApex mark"), ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>T</kbd>", "Light or dark"),
    ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>R</kbd>", "Reset the layout"), ("<kbd>Ctrl</kbd> <kbd>Alt</kbd> <kbd>Q</kbd>", "Close the overlay"))),
("dashboards", "The dashboards", "<h3>Main dashboard</h3><p>For a second screen on this PC: <code>http://127.0.0.1:6420/</code>.</p>" + shot("dashboard", "The main dashboard", [
    ((14, 14, 398, 129), "Delta", "to the reference, and which lap that is."),
    ((426, 14, 540, 129), "Speed, gear and pedals", "right now."),
    ((981, 14, 371, 129), "The next braking point,", "in metres."),
    ((14, 184, 478, 508), "Behind the white line:", "what you just did with throttle (green) and brake (red)."),
    ((496, 184, 854, 508), "Ahead of it:", "what the reference lap does there, dashed."),
    ((14, 710, 1338, 126), "The last ten seconds", "of your pedals."),
    ((1244, 850, 110, 38), "Suggestions", "for brake bias, shift points and corner speeds, from your recorded laps."),
]) + "<h3>Race page</h3><p>For a laptop, tablet or phone beside you. Turn on <em>Laptop race page</em> in Settings, restart StintRadio, and open the address from "
 "<em>Copy laptop address</em> on the other device. It can only look, not change anything.</p>" + shot("race-laptop", "The race page on a laptop", [
    ((14, 27, 321, 313), "Your place,", "class and lap."), ((348, 27, 711, 313), "The cars ahead and behind:", "the gap, the name, and how the gap changed over the last seconds."),
    ((1073, 27, 278, 313), "Time left,", "speed and gear."), ((14, 354, 317, 314), "Tyres:", "temperature as number and colour, with a bar for wear."),
    ((345, 354, 259, 314), "Fuel,", "and for how many laps once he knows your use."), ((618, 354, 316, 314), "Delta", "and your last and best lap."),
    ((948, 354, 403, 314), "Track map", "with the next braking point."), ((14, 694, 1337, 59), "The engineer's last words,", "in case you missed them."),
]) + "<p>On a phone the same blocks stand below each other:</p>" + shot("race-phone", "The race page on a phone", wide=300) + tip("Windows asks once whether StintRadio may use the network: allow it on <strong>private</strong> networks. When the game closes, both pages keep the last data.")),
("tools", "The Tools tab", "<p>Nine buttons; the answer appears in the box below them.</p>" + shot("panel-tools-tips", "The Tools tab with driving suggestions", [
    ("Driving suggestions", "Driving suggestions", "from your recorded laps: brake bias, shift points, minimum speeds."),
    ("Session briefing", "Session briefing:", "what he would say before a race here."),
    ("Force-feedback advice", "Force-feedback advice:", "whether the strength clips or is too light (RaceRoom)."),
    ("Import Coach Dave laps", "Import Coach Dave laps:", "your own fastest laps from Coach Dave Delta, as references."),
    ("Check my setup", "Check my setup:", "what is missing and how to fix it. Start here when something does not work."),
    ("Supported sims", "Supported sims", "and what each of them can tell KerbApex."),
    ("Which program makes a sound", "Which program makes a sound?", "It listens for two minutes. For strange noises or a second voice."),
    ("Improvement plan .. Run one improvement round", "Improvement plan and round.", "For the source version: a Claude session improves the code on its own branch, for up to an hour. It uses your Claude usage, and nothing is merged without you."),
]) + "<h3>Session briefing</h3>" + shot("panel-tools-briefing", "What he says before a race, and the laps it comes from.") + "<h3>Check my setup</h3>" + shot("panel-tools-check", "Here one thing is missing, with how to fix it.")
 + "<h3>Supported sims</h3>" + shot("panel-tools-sims", "What each sim offers, and what does not work in it.")),
("record", "Record while you drive", "<p>The top half of the <strong>Studio</strong> tab. It needs OBS Studio on this PC (KerbApex copies it and never touches yours), an AMD graphics card, and the game in borderless or windowed mode.</p>"
 "<ol class=\"steps\"><li>Press <strong>Set up recording</strong> once, not during a race. When Windows asks about network access, choose <strong>Cancel</strong>.</li><li>Tick what you want in the video, and set <em>By itself</em> to <em>Every race</em>.</li>"
 "<li>Before you drive, look at the line in green: it must say <strong>Ready</strong>.</li><li>Race. It stops when you are back in the main menu.</li></ol>" + shot("panel-studio", "The Studio tab, ready for the next race", [
    ("Set up again .. Stop", "Start and stop by hand.", "<em>Set up again</em> is called <em>Set up recording</em> the first time."),
    ((37, 252, 237, 44), "By itself:", "off, every race, or every session."),
    ((280, 254, 395, 40), "Overlay and microphone.", "Type a part of the microphone's name in the box; blank takes the push-to-talk one. If your voice is missing, this is where to look."),
    ((37, 296, 936, 44), "Camera:", "its name, the corner, its width and the distance to the edges."),
    ("Show recordings .. Folder…", "Your recordings,", "newest first, and the folder they go to."),
    ((37, 387, 789, 48), "Move when finished.", "Record to a fast inner drive and let KerbApex move every recording to a big one while you are not driving. The original goes only when the copy is proven the same."),
    ("YouTube: Your channel .. Upload to YouTube…", "YouTube.", "Connect your channel once, on Google's own page. <em>Upload</em> shows the title first and sends a <strong>private</strong> draft. You make it public yourself."),
    ("Waiting for a race. Ready.", "What it is doing now.", "It has to say <em>Ready</em> before you drive."),
]) + "<p>While it records, the same line shows the time, the size, the room left and lost frames:</p>" + shot("panel-studio-recording", "The Studio tab while recording", [
    ((37, 436, 546, 34), "Lost frames", "should stay near zero. It turns yellow when there are too many: set <code>recording.size</code> to <code>1440p</code> or <code>game</code>, and turn off recording in AMD Software."),
]) + "<h3>Picture quality and room</h3><p>Recordings are 4K, whatever the size of the game's window: the picture is enlarged and the overlay is drawn at that size. YouTube shows a 4K video much better than a small one.</p>"
 + table(("<code>recording.size</code>", "Picture", "Room for an hour", "A 20-minute race"),
    ("<code>4k</code>", "3840 wide (the normal choice)", "about 100 GB", "about 33 GB"),
    ("<code>1440p</code>", "2560 wide", "about 75 GB", "about 25 GB"),
    ("<code>game</code>", "as large as the game's window", "about 60 GB at 1920x1080", "about 20 GB"),
 ) + "<p>To change it, close KerbApex and StintRadio, open <code>settings.json</code> in the data folder (Logs tab, <em>Open data folder</em>), change <code>size</code> under <code>recording</code>, and start again.</p>"
 "<p><strong>Little room?</strong> The quality is lowered by itself so that an hour still fits, and the green line says so. Let finished recordings move to a bigger drive, and delete them once they are uploaded.</p>"
 "<p><strong>Want more detail?</strong> Enlarging adds none. Run the game borderless at the screen's full size, or at a higher resolution if your graphics card can do it, and try that in practice first.</p>"
 + tip("The file also holds the game, your microphone and the engineer as separate, hidden sound tracks for an editor: <code>python -m stintradio record tracks show FILE</code>.")),
("studio", "Make a video of a replay", "<p>The bottom half of the <strong>Studio</strong> tab turns a RaceRoom replay into a finished video, with several cameras, a title and a leaderboard. It needs OBS and ffmpeg.</p>" + shot("panel-studio", "The replay part of the Studio tab", [
    ("Refresh the list .. Races only", "Refresh the list", "to load your replays. RaceRoom does not have to run."),
    ((41, 544, 1270, 202), "Pick a replay.", "You see the length, your place and the car."),
    ("Make the video", "Make the video.", "KerbApex restarts the game and plays the replay twice. A 16-minute race takes about 45 minutes. <strong>Leave the PC alone</strong> while it works."),
    ("Make the last 5 races", "The newest five in a row,", "about four hours."),
    ("KerbApex overlay and engineer", "Overlay and engineer", "as they were in that race. Only for races you drove with KerbApex running."),
    ((728, 750, 566, 50), "Stop, upload, show.", "The upload is a private draft."),
    ((41, 802, 1270, 181), "Progress", "appears here."),
])),
("improve", "Self-improvement mode", "<p>The <strong>Improve</strong> tab. Turn it on and the engineer looks at himself after each session of five laps or more: what he repeated, said too late, or could not answer. He tells you the one thing he will try, tries it, and keeps it only when it helped.</p>"
 "<ol class=\"steps\"><li>Tick <strong>Self-improvement mode</strong>, or say \u201cturn on self-improvement\u201d.</li><li>Race, then leave the track for a minute and a half.</li><li>He says what he is going to try. Race again as usual.</li>"
 "<li>Say \u201cthat was better\u201d or \u201cgo back\u201d. If you say nothing, the numbers of the next one or two sessions decide.</li></ol>" + shot("panel-improve", "The Improve tab while something is being tried", [
    ("Self-improvement mode", "On or off.", "Turning it off takes back what was only being tried."),
    ("On: trying something, 1 session so far", "What it is doing now.", ""),
    ("Look at the last session now", "Look at once,", "without waiting for the next session."),
    ("Keep this change .. Take it back", "Decide yourself", "about the change being tried."),
    ("Put everything it tuned back\u2026", "Back to normal:", "every value it ever tuned. Changes of the code that were kept stay in."),
    ((41, 505, 1270, 318), "What he found, what he is trying,", "and what became of the changes before it."),
 ]) + "<p><strong>Small changes</strong>, such as how often he gives you the gap, are tuned within fixed limits. Flags, penalties, fuel, traffic and pit calls never get quieter.</p>"
 "<p><strong>Changes of the code</strong> also go in without asking: built on a copy, tested, put in, and the radio restarts itself. If one does not help, it is taken out the same way.</p>"
 + tip("Nothing is reviewed, built or restarted while you drive. It uses your Claude usage: at most six reviews a day, each with at most one build.")),
("logs", "The Logs tab", shot("panel-logs", "The Logs tab", [
    ((37, 204, 228, 38), "Which log:", "<code>stintradio.log</code> for errors, <code>audio.log</code> for every sound he made and when, <code>uploads.log</code> for YouTube uploads and why one failed."),
    ("Refresh", "Refresh.", "It also follows along by itself."),
    ("Open data folder", "Open data folder:", "settings, laps, recorded sessions and voices."),
])),
("director", "DriverDirector", "<p>The engine behind Studio also has its own page, for videos of <strong>Le Mans Ultimate</strong> replays with commentary and music. Start it in the <code>DriverDirector</code> folder with "
 "<code>.venv\\Scripts\\python -m driverdirector</code> and open <code>http://127.0.0.1:6410/</code>. With <code>--demo</code> it runs a made-up race, without the game.</p>" + shot("driverdirector", "DriverDirector's page with its made-up race", [
    ((28, 80, 1310, 328), "Replays:", "find one and load it in the game."),
    ((28, 432, 422, 688), "The four steps.", "Read the race, detect the action and plan the cameras, record, produce."),
    ((473, 432, 422, 688), "Direction:", "how fast it cuts, which cameras, and the small boxes with other cars' battles and incidents."),
    ((917, 432, 422, 288), "Detection:", "what counts as a battle or an incident."),
    ((28, 1143, 422, 352), "OBS and overlay:", "how to reach OBS, and what is drawn over the picture."),
    ((473, 1143, 422, 352), "Music", "made on your PC, or your own tracks."),
    ((917, 1143, 422, 352), "YouTube:", "connect it once. Uploads are private unless you choose otherwise."),
]) + "<p>Further down the page: commentary and voices, templates, the plan, the boxes and your driver's story. Everything is explained in <a href=\"../../../DriverDirector/README.md\">its own guide</a>.</p>"),
("claude", "Commands and Claude", "<p>Nothing here is needed to race. Run the commands in the <code>StintRadio</code> folder, each after <code>.venv\\Scripts\\python -m stintradio</code>:</p>" + table(("Command", "What it does"),
    ("<code>gui</code>", "This panel"), ("<code>overlay --engine native</code>", "Only the overlay"), ("<code>record start</code>, <code>stop</code>, <code>status</code>", "The recorder"),
    ("<code>studio list</code>, <code>make \"NAME\"</code>, <code>last 5</code>", "Replay videos"), ("<code>kokoro install</code>, <code>qwen status</code>", "The free voices"))
 + "<p>With <a href=\"https://claude.com/claude-code\">Claude Code</a> you can run it by asking. Add the plugins once with <code>claude plugin marketplace add atfrank/kerbapex</code>:</p>" + table(("Plugin", "What you can ask"),
    ("<code>stintradio</code>", "Start or stop the engineer, change how he talks, and questions about your recorded laps"),
    ("<code>driverdirector</code>", "Make, follow and publish replay videos"), ("<code>remotedisplay</code>", "A virtual monitor, so a remote PC keeps its resolution when the real one is off"),
    ("<code>kerbapex-dev</code>", "Find problems in KerbApex, and improvement rounds"))
 + "<p>Another sim can be added with one file: see <a href=\"../ADAPTERS.md\">sim adapters</a>.</p>"),
("privacy", "Your data", """<p>There is no account and no tracking. Laps, recordings and settings stay on your PC, in the folder that <em>Open data folder</em> shows. What leaves it:</p><ul>
<li><strong>ElevenLabs:</strong> your spoken questions, and his sentences if you chose that voice.</li>
<li><strong>Claude:</strong> questions with some facts of your session, the pictures of braking boards you asked for, setup data in Le Mans Ultimate, and features you asked to have built. In self-improvement mode also what was said on the radio, without names, and your lap times.</li>
<li><strong>YouTube:</strong> only the videos you upload.</li></ul><p>All details are on the <a href="../PRIVACY.md">privacy page</a>.</p>"""),
("help", "When something goes wrong", "<p>First press <strong>Tools &gt; Check my setup</strong>.</p>" + table(("What you see", "What to do"),
    ("<em>Race engineer</em> stays on <em>waiting</em>", "Go on track. In Le Mans Ultimate, check that Enable Plugins is on and the game was restarted."),
    ("He says nothing", "Drive a few clean laps first. With the ElevenLabs voice and no key he is silent on purpose; with Kokoro or Qwen, check that it is installed."),
    ("No overlay", "Set the game to borderless or windowed, then press <em>Start</em> beside <em>Overlay</em> on the Control tab."),
    ("Two overlays or two voices", "<em>Clear stray overlays</em>, or <em>Reset everything</em> after the race."),
    ("He does not hear you", "Check the key, the button and the microphone. For \u201cHi Sam\u201d, lower <code>live.listen_confidence</code> a little."),
    ("The laptop cannot open the race page", "Turn on <em>Laptop race page</em>, restart StintRadio, and allow it in the Windows firewall for private networks."),
    ("No recording was made", "The line in the Studio tab must say <em>Ready</em> before you drive. A minimised game stops it from getting ready."),
    ("Your voice is missing in a recording", "Windows may have picked the webcam's microphone. Type a part of your headset's name beside <em>Microphone</em>."))
 + "<p>More in <a href=\"../TROUBLESHOOTING.md\">troubleshooting</a> and the <a href=\"../USER_GUIDE.md\">user guide</a>.</p>"),
]

CSS = """
:root{color-scheme:dark;--bg:#0b0d12;--card:#141823;--line:#283041;--text:#e8ecf3;--dim:#a3adbd;--red:#ff3b30;--green:#35e08a;--violet:#a598ff}
*{box-sizing:border-box}html{scroll-behavior:smooth;scroll-padding-top:16px}
body{margin:0;background:var(--bg);color:var(--text);font:16px/1.6 "Segoe UI",system-ui,sans-serif}
body::before{content:"";display:block;height:8px;background:repeating-linear-gradient(115deg,#e10600 0 18px,#f5f5f5 18px 36px)}
.page{display:grid;grid-template-columns:230px minmax(0,1fr);gap:40px;max-width:1320px;margin:0 auto;padding:28px 24px 80px}
nav{position:sticky;top:20px;align-self:start;max-height:calc(100vh - 40px);overflow:auto}
nav a{display:block;padding:5px 10px;color:var(--dim);text-decoration:none;border-left:2px solid var(--line);font-size:15px}
nav a:hover,nav a:focus-visible{color:var(--text);border-color:var(--red)}
h1{font-size:42px;line-height:1.1;margin:0 0 8px;font-style:italic;font-weight:800}h1 span{color:#ff2a1f}
h2{font-size:28px;line-height:1.2;margin:0 0 12px}h3{font-size:19px;margin:32px 0 8px}
section{padding:36px 0 8px;border-top:1px solid var(--line);margin-top:32px}
p,ul,ol.steps{max-width:74ch}a{color:var(--violet)}.lead{font-size:19px;color:var(--dim);max-width:62ch;margin:0}
code,kbd,pre{font-family:Consolas,ui-monospace,monospace;font-size:.92em}code{background:#1c2230;padding:1px 5px;border-radius:4px;overflow-wrap:anywhere}
kbd{background:#1c2230;border:1px solid #3a4458;border-bottom-width:2px;border-radius:5px;padding:1px 7px}
pre{background:#10141d;border:1px solid var(--line);border-radius:8px;padding:12px 14px;overflow-x:auto}
figure{margin:20px 0}.scroll{overflow-x:auto;padding:14px 12px 2px;margin:-14px -12px -2px}
.shot{position:relative}.shot img,.grid img{display:block;width:100%;height:auto;border-radius:8px;border:1px solid var(--line)}
.mark{position:absolute;border:2px solid var(--red);border-radius:6px;pointer-events:none}
.mark b{position:absolute;left:-21px;top:-13px;width:24px;height:24px;border-radius:50%;background:#d90b00;color:#fff;font:700 13px/20px "Segoe UI",sans-serif;text-align:center;border:2px solid #fff}
.legend{list-style:none;counter-reset:n;padding:0;margin:18px 0 0;display:grid;grid-template-columns:repeat(auto-fit,minmax(310px,1fr));gap:10px 28px}
.legend li{counter-increment:n;position:relative;padding-left:36px;color:var(--dim)}.legend strong{color:var(--text)}
.legend li::before{content:counter(n);position:absolute;left:0;top:1px;width:24px;height:24px;border-radius:50%;background:#d90b00;color:#fff;font:700 13px/24px "Segoe UI",sans-serif;text-align:center}
figcaption{color:var(--dim);margin-top:8px;font-size:15px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:8px 24px;align-items:start}.grid figure{margin:12px 0}.grid img{max-height:380px;object-fit:contain;object-position:left top;width:auto;max-width:100%}
table{border-collapse:collapse;width:100%;margin:12px 0}th,td{text-align:left;vertical-align:top;padding:9px 14px 9px 0;border-bottom:1px solid var(--line)}th{color:var(--dim);font-weight:600}
td:first-child{min-width:190px;width:34%}.tip{background:var(--card);border-radius:8px;padding:12px 16px}.steps li{margin:6px 0}
@media(max-width:900px){.page{grid-template-columns:minmax(0,1fr);gap:16px;padding:20px 16px 60px}nav{position:static;max-height:none;display:flex;flex-wrap:wrap;gap:2px 4px}nav a{border-left:0;padding:4px 8px}h1{font-size:34px}
.shot:has(.mark){min-width:720px}.legend{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
"""


def page() -> str:
    nav = "".join(f'<a href="#{i}">{t}</a>' for i, t, _ in SECTIONS)
    body = "".join(f'<section id="{i}"><h2>{t}</h2>{b}</section>' for i, t, b in SECTIONS)
    return (f'<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>KerbApex tutorial</title>'
            f'<style>{CSS}</style></head>\n<body><div class="page"><nav aria-label="Contents">{nav}</nav><main><h1><span>KERB</span>APEX</h1>'
            f'<p class="lead">Every screen of the app and what each part does. The numbers in the pictures belong to the list below them. Names, cars and times in them are made up.</p>'
            f'{body}</main></div></body></html>\n')


def main() -> None:
    text = page()
    (HERE / "index.html").write_text(text, encoding="utf-8", newline="\n")
    if "--single" in sys.argv:
        out = Path(sys.argv[sys.argv.index("--single") + 1])
        inside = re.sub(r'src="img/([\w-]+\.png)"', lambda m: f'src="data:image/png;base64,{base64.b64encode((IMG / m[1]).read_bytes()).decode()}"', text)
        web = "https://github.com/atfrank/kerbapex/blob/main/"            # the other documents are not beside a single file
        inside = inside.replace('href="../../../', f'href="{web}').replace('href="../', f'href="{web}StintRadio/docs/')
        out.write_text(inside, encoding="utf-8", newline="\n")
    print("built")


if __name__ == "__main__":
    main()
