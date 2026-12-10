# Driving A Running Client

`tools\rtx.bat session` works on a Minecraft client that is already running
from this checkout: it sends keys and chat commands, reads what the game
answered, takes screenshots, and closes the game. `tools\rtx.bat burst analyze`
reads a burst capture the game wrote, and `burst compare` reports what changed
between two. Together they let a script, or an agent,
check a change in a running game without anyone at the keyboard.

Nothing here launches the game. Start it with `tools\rtx.bat launch`, described
in [Launcher](LAUNCHER.md). `launch` waits until the game exits, so a script
starts it in the background and then uses `session wait`. `tools\rtx.bat doctor`
says beforehand whether a launch would be blocked, for example by a Prism
profile with no signed-in account.

A client started another way is driven the same. For testing a change, a
loader's development client needs no launcher or sign-in;
[Contributing](../../CONTRIBUTING.md#testing-in-a-development-client) has the
command. `launch` stages the world and writes the options a session needs for
the client it starts; for any other client, do that first with:

```batch
tools\rtx.bat world stage <world> --game-dir run
```

It replaces `<game dir>/saves/<world>` with the fixture's world and sets
`options.txt` so that the first-run accessibility screen does not sit in front
of the world and an unfocused window does not open the pause menu. It also
sets what would otherwise differ between one session and the next, so that
every loader and every checkout gives the same picture and comparable frame
times:

| Set | To | Why |
|---|---|---|
| Sound | Off | A session runs on a desk someone is using |
| Window | 1280x720, not fullscreen | Captures and frame times scale with the size |
| Language | English (US) | `--expect` matches the game's replies by their text |
| Render and simulation distance, graphics mode, field of view, frame cap, vsync | The `render` values of the tools configuration | The view `launch` gives |
| View bobbing and field-of-view effects | Off | They move the view with the player's speed |
| Interface scale, brightness, particles, clouds, smooth lighting, entity distance, mipmaps, biome blend | Scale 2 and the game's defaults | A game folder keeps whatever its last user chose |
| Realms notifications | Off | The title screen would call the Realms service |
| The mod's background frame rate | Unlimited | An unfocused window otherwise draws 10 frames a second |

The last goes into the mod's settings file, `config/rtxremix.json`, with the
mod settings the tools configuration pins. The window size also goes into
`config/fml.toml`: Forge and NeoForge open the window themselves, before the
game reads `options.txt`, and a new game folder would open at 854x480 on those
two whatever the options ask for. Each staging sets all of these again
and leaves every other option and setting alone. The graphics preset is not
set: the runtime picks one for the GPU, and `status` reports which.

## How It Reaches The Game

Keys and chat text are posted to the game window as window messages. The
window needs no focus, and the real mouse and keyboard are left alone, so a
session can run while the desktop is in use.

The client is the Java process started from this checkout that owns a visible
game window, found by command line and PID as
[Development Clients](LAUNCHER.md#development-clients) requires. Its game
directory comes from the `--gameDir` it was started with; `--game-dir` on
`session` overrides that.

A chat command's reply is read from `logs/latest.log` in the game directory.
Minecraft records every chat line there, and the mod logs the result of its own
`/rtx` commands.

## Commands

```batch
tools\rtx.bat session wait
tools\rtx.bat session status
tools\rtx.bat session command "/rtx status"
tools\rtx.bat session command "/rtx dev camera hold" --expect "Camera held"
tools\rtx.bat session settle
tools\rtx.bat session measure 10
tools\rtx.bat session burst 12
tools\rtx.bat session key F2
tools\rtx.bat session screenshot
tools\rtx.bat session close
tools\rtx.bat session run steps.txt
```

| Command | What it does |
|---|---|
| `wait` | Waits for the client's window, for the player to join a world, and for the game to answer a command, then prints `status` |
| `status` | Prints the PID, window, game directory, log path, the world the game was started into, and whether the player has joined, the window is in the foreground, and it is responding. Then what the machine is doing: the size the game draws at, the resource packs it last loaded from its pack folder, the dedicated GPU memory it holds and the whole machine has in use, and any other game client that is up |
| `command "<chat line>"` | Types the line into chat and prints what the game answered |
| `settle` | Runs `/rtx dev settle`, waits for its verdict and prints it; fails when the scene did not settle. `--geometry` leaves the image out of the wait |
| `measure [seconds]` | Runs `/rtx dev measure`, waits for the frame times and prints them, then the window's size and whether it had the foreground, and the game's GPU memory |
| `burst [frames]` | Runs `/rtx dev capture burst`, waits until the runtime has written every file, and prints the burst's folder. `--id <n>` names the burst |
| `key <name>...` | Presses keys: a letter, a digit, `F1` to `F24`, or a name such as `ESC`, `ENTER`, `TAB`. Names joined by `+` hold all but the last, as in `F3+T` |
| `screenshot` | Clears chat, presses `F2` and prints the path of the PNG the game wrote. `--keep-chat` leaves chat alone |
| `close` | Closes the window as its close button does and waits for the game to exit |
| `run <file>` | Runs a file of steps in one process; `-` reads the steps from standard input |

`command` prints what the game answered, not everything it logged: the chat
lines as they appeared in chat, the server's records of operator commands, and
any warning or error logged meanwhile. The game logs a ninety-line performance
report every few seconds, which would otherwise bury the answer; `--all` prints
every line, and `--match-only` prints only the lines `--expect` matches, for
one value out of a long reply such as `/rtx status`.

Without `--expect`, `command` collects the log for `--settle` seconds (1.5 by
default). With `--expect <regex>` it waits up to `--timeout` seconds for a log
line that matches and exits non-zero if none arrives. Give the expected reply
whenever you know it: it is both faster and a real check that the command
landed. Expect the reply that means success.

`settle`, `measure` and `burst` are the commands whose replies need more than a
match. `/rtx dev settle` answers `Scene settled ...` or `Scene NOT settled ...`
after as long as its own timeout, and `settle` waits that long and fails on the
second. `/rtx dev measure` answers once its span has passed, and `measure` adds
what only the desktop knows. `/rtx dev capture burst` answers when the burst
starts, and `burst` waits until its files are complete before printing the
folder.

What the commands a session uses most answer, for `--expect`:

| Command | Answer |
|---|---|
| `/rtx dev option <key>` | `Remix option <key> = <value>` |
| `/rtx dev option <key> <value>` | `Remix option <key> set to <value>`, or `... NOT set: <why>` |
| `/rtx dev setting <id>` | `Setting <id> = <value> (default <d>, range <a> to <b>)` |
| `/rtx dev setting <id> <value>` | The same line ending `, for this session`, or `Setting NOT changed: <why>` |
| `/rtx dev camera hold ...` | `Camera held at <x> <y> <z> yaw <yaw> pitch <pitch>` |
| `/rtx dev camera release` | `Camera released`, or `Camera is not held.` |
| `/rtx camera` | `Camera: idle`, with ` \| held at ...` while a pose is held |
| `/rtx dev camera project <x> <y> <z>` | `Projects to <u>, <v> of the image, <d> blocks in front of the camera`, with `, which is outside it` after `image` when it is; or `Does NOT project: the position is behind the camera` |
| `/rtx dev camera project <x1> <y1> <z1> <x2> <y2> <z2>` | `Box covers region <l>,<t>,<r>,<b> of the image, <near> to <far> blocks away`, or `Box does NOT project: none of it is in the image` |
| `/rtx dev probe [<u> <v>]` | `Probe at <u>, <v>: block <state> at <x> <y> <z>, <side> face, <d> blocks away`, or `... entity <type> (id <n>) at ...`, or `... nothing within 256 blocks`, then indented lines of detail |
| `/rtx dev measure [seconds]` | `Frame measurement started: <n> s`, then `Measured <s> s: <n> frames, mean <ms> ms (<fps> fps), median ..., 99th percentile ..., longest ...` |
| `/rtx status` | Several lines; `Remix Handles: <n> meshes, <n> instances, <n> textures, <n> materials, <n> lights` is one |
| `/function <name>` | `Running function <name>` |

A runtime option takes a frame or two to resolve, so a read straight after a
write can still show the old value.

### Steps Files

Each line of a steps file is a step written as it would follow `session` on the
command line. Blank lines and lines starting with `#` are skipped, and
`sleep <seconds>` pauses. Quotes group words; a backslash is an ordinary
character, so a regular expression is written without doubling.

```text
# Hold a pose, wait for the scene and the image to stop changing, and take a picture.
command "/rtx dev setting framerate.unfocused max" --expect "Setting framerate.unfocused"
command "/rtx dev camera hold 8.5 64 2.5 0 6" --expect "Camera held"
settle
screenshot
```

A run stops at the first step that fails unless `--keep-going` is given, prints
each step with its result and time, and exits non-zero if any step failed. One
process finds the client once, so a step costs about a second where a separate
`session` call costs about two.

## In-Game Commands

The mod's commands for checking the renderer sit under `/rtx dev`, away from
the ones a player uses: someone completing `/rtx` in chat to see what the mod
offers meets one entry for all of them. They are typed in chat like any other,
by hand or through `session command`.

| Command | What it does |
|---|---|
| `/rtx dev camera hold` | Keep the camera where it is now, against gravity, knockback and the mouse, until released |
| `/rtx dev camera hold <x> <y> <z> <yaw> <pitch>` | Move to that pose and keep the camera there. Releasing it leaves you at that pose |
| `/rtx dev camera release` | Stop holding the camera |
| `/rtx dev camera project <x> <y> <z>` | Say where a world position falls in the picture, as fractions from its top left |
| `/rtx dev camera project <x1> <y1> <z1> <x2> <y2> <z2>` | Say which part of the picture a box with those two corners covers |
| `/rtx dev settle` | Reply once the scene has stopped changing: terrain idle, no long frames and a still image for 60 frames in a row, or say what was still busy after 60 seconds |
| `/rtx dev settle <quietFrames> <timeoutSeconds>` | The same, with your own frame count and time limit |
| `/rtx dev settle geometry` | The same without waiting for the image, in half a second where the full wait takes seven or more. It takes the same two numbers |
| `/rtx dev measure` | Time the frames of the next 10 seconds and reply with the mean, median, 99th percentile and longest frame time |
| `/rtx dev measure <seconds>` | The same over your own span, up to 600 seconds |
| `/rtx dev probe` | Name the block or entity at the centre of the picture, with its position, light, textures and the part of the picture it covers |
| `/rtx dev probe <u> <v>` | The same at another point, as fractions from the top left |
| `/rtx dev setting` | List the mod's settings by id, with each value, default and range |
| `/rtx dev setting <id>` | Show one setting |
| `/rtx dev setting <id> <value>` | Change one setting for this session without saving it. `default`, `min` and `max` work as values |
| `/rtx dev option <key>` | Show an RTX Remix runtime option by its full name |
| `/rtx dev option <key> <value>` | Set a runtime option for this session |
| `/rtx dev capture burst` | Have the runtime save the final image and the surface inputs behind it for 8 frames in a row |
| `/rtx dev capture burst <frames> <id>` | The same for up to 120 frames, into a folder named after `id` |

A hold ends when a camera path is armed, played or sought, and when the player
leaves the world. `/rtx dev setting` takes the ids of the RTX Remix Settings
screen, and `/rtx dev option` reaches every option of the RTX Remix runtime, so
`/rtx dev option rtx.debugView.debugViewIdx 277` shows a debug view and `0`
turns it off again. A burst is written to `Screenshots\burst_<id>\` in the
game folder and needs a runtime that supports it; the command says so when it
does not.

## Things To Know

**An unfocused window is slow by default.** The mod caps an unfocused window at
10 FPS, so anything counted in frames takes twelve times longer behind other
work. `world stage` lifts the cap for the client that starts from the staged
game folder. For a launched client, `/rtx dev setting framerate.unfocused max`
lifts it for the session, and `render.modSettings` in the tools configuration
pins it for every launch. `status` reports whether the window is in the
foreground.

**The foreground matters even with the cap lifted, and the game cannot see
it.** A game that is not the desktop's foreground window has measured about
half as fast again per frame as the same game in front. The game only knows
whether its window is the active one of its own thread, and a window that
opened behind another still is, so `/rtx dev measure` is silent about it;
`session measure` and `status` ask Windows. Compare timings taken in the same
state, or alternate what you compare inside one session.

**What else the machine is doing is part of every number.** `status` lists the
resource packs the game last loaded from its pack folder, because a capture
with a pack and one without are different scenes and nothing in a picture says
which it was; `[]` means none, and a development client's game folder has none
unless one was put there. It gives the size the game draws at, since every
capture and timing scales with it, and as `graphicsPresetAtStart` the graphics
preset the game started with: the one the runtime chose for the GPU, or one
the launch named. Two machines can draw one scene at different presets, and a
preset changed later in the settings screen is not in it;
`/rtx dev option rtx.graphicsPreset` reads the current one. Its two GPU memory readings are the
dedicated memory the game holds and what every process holds together, from
the counters Task Manager shows, and `otherClients` lists any other game
window on the machine, which shares the GPU with yours.

**Where a thing is in the picture.** `/rtx dev camera project` turns a world
position into fractions of the image, and a box given by two corners into the
region it covers, written as `--region` takes it. `/rtx dev probe` goes the
other way: it names the block or entity under a point of the image, the centre
by default, with the block's state, the light in front of the face it hit, the
textures on that face, whether the mod has a light rule for it, and its box's
region. Both read the game's world, not the picture. A projected box is where
the thing would be with nothing in front of it, and its region is the rectangle
around a box seen in perspective, so its corners hold some background: removing
one block changed 88% of that block's projected region and 97% of the changed
pixels lay inside it. A probe stops at the first block outline, fluid or entity
box, so it stops at glass and never finds a particle, a cloud or the hand.

**Counts that should come back down.** `/rtx status` reports how many meshes,
instances, textures, materials and lights the mod holds in the runtime. Read
them, and the GPU memory in `status`, before and after something that ought
to be a round trip: a resource reload, leaving and rejoining a world, a block
placed and removed.

**A settle waits for the picture, not only the terrain.** A path-traced image
goes on changing after the geometry is in place, and a capture taken meanwhile
does not compare with one taken later. Measured in a still scene at 1280 by
720: a burst taken 16 seconds after `/time set midnight` differed from later
ones across 98% of the final image, one at 36 seconds across 11%, and from 46
seconds on they agreed to 0.2%. Returning to noon took between 7 and 17
seconds, and a placed block or a turned camera a second or two. It is the
size of the change in lighting that counts, not the command: walling the
camera into a dark room took 47 seconds.

So `settle` waits until almost nothing in a coarse grid of the image moves and
the image as a whole has stopped brightening or darkening. That takes about 7
seconds in a still scene, 12 the first time after joining, 20 after a change to
noon and 50 after a change to midnight; a burst taken when it replies matched
one taken 25 seconds later to within 0.3% in each case. Give it
`--timeout 120` after anything that relights the scene. Its reply ends `image steady`, or
`image level, not still` where something animates: there part of the image
moves for ever, and the wait ends once that movement has stopped shrinking,
after 12 seconds or more. A reply that ends `image still ...` says what had
not stopped. `settle --geometry` leaves the image out and takes half a second,
which is enough before reading counts or text and not before a capture.

**An open screen swallows chat.** A command typed while a menu or the pause
screen is open disappears. When a command with `--expect` logs nothing at all,
`command` presses Escape to close the screen and types it again. Escape opens
the pause menu when no screen was open; the integrated server logs that, and
`command` then closes the menu again without retyping. `--no-retry` turns the
Escape off, for a command that is expected to log nothing.

**The log belongs to the previous run until the new game starts.** `wait` reads
it only once the client's window exists, so an old "joined the game" line is
not mistaken for the new one. Minecraft also starts a new `latest.log` at
midnight.

**A server does not tell a client that it joined.** The "joined the game" line
is the integrated server's in a single-player world; on someone else's server
it goes to the players already there. `wait` and `status` take the advancements
a client loads after connecting as its join.

**The join line comes before the game can take a command.** The world-loading
screen stays up for up to six seconds after it, longer behind other windows,
and swallows chat. `wait` types `/rtx camera` until the game answers, so the
first step after it lands.

**`F2` saves Minecraft's own framebuffer.** That is the path-traced image with
the HUD, but not necessarily what the window presents: frame generation and the
world-loading screen are composed later. For a fault in presentation, capture
the window instead.

**A screenshot has Minecraft's vignette over it; a burst does not.** `beauty`
is the runtime's output before Minecraft draws the HUD, and vanilla's vignette
is part of the HUD: it darkens the screen, the edges most, where the player
stands in the dark. At noon in the open the two images agreed at the centre
and the screenshot was 2.5% darker in the corners; in a room lit by one torch
the screenshot was 0.7 times as bright as the burst. Compare bursts with
bursts and screenshots with screenshots. The first-person hand and what it
holds are in both.

**`screenshot` clears chat first.** Every reply is a chat line that stays on
screen for ten seconds, and a settle reply carries numbers that differ between
runs, so `screenshot` presses `F3+D`, which clears chat, before `F2`.
`--keep-chat` leaves chat alone. The rest of the HUD stays; `F1` hides it, but
also the first-person hand. A burst's images never contain the HUD or chat.

**A held pose is what `/tp` takes.** `x y z` is the position of the player's
feet, and yaw and pitch are the angles the `F3` screen shows: yaw 0 looks
toward positive Z, and a positive pitch looks down.

**Time moves unless it is stopped.** `/rtx camera time <ticks>` sets the time of
day; `/gamerule doDaylightCycle false` keeps it there in a world that allows
commands.

**Chat accepts at most 256 characters**, and the in-game commands a session
sends are the ones above, the player's in the
[In-Game Guide](../../docs/IN_GAME_GUIDE.md), and vanilla's, which need a world
that allows commands.

**A burst is found by its id after the game has closed.** `burst analyze`,
`compare`, `list` and `remove` look where the running client writes, then in
the launcher's game folder and a development client's.

**A world to build a scene in.** `tools\rtx.bat world new <name>` writes a
flat, empty world that allows commands and holds still, with a `scene:build`
function to fill in. See [Benchmark Fixtures](BENCHMARK_FIXTURES.md) for how a
world fixture is laid out and staged.

**Git Bash rewrites a leading slash.** There `"/rtx status"` reaches the tool
as a path under the Git folder, which the game would take for a chat message.
`command` refuses a line that starts with a drive path. Set
`MSYS_NO_PATHCONV=1`, or put the commands in a steps file, which no shell
touches.

**A released camera stays where it was held.** `/rtx dev camera release` only
stops holding; it does not return the player to where they stood before the
hold.

**When a program starts the tools, give them their own standard input.**
Started from a program that shares its input with other processes, `rtx.bat`
has been seen to block before printing anything. `< NUL` in a batch file,
`< /dev/null` in a POSIX shell or `stdin=subprocess.DEVNULL` in Python avoids
that. A shell started by hand does not need it.

## Reading A Burst

`/rtx dev capture burst [frames] [id]` has the Remix runtime dump, for each of a
run of consecutive frames, the final image and the screen-aligned surface inputs
behind it into `Screenshots/burst_<id>/` in the game directory. Every image of
one frame comes from that same frame. It needs a runtime that has the
`rtx.burstCapture` options; the command says so when it does not.

```batch
tools\rtx.bat session burst 12 --id 7
tools\rtx.bat burst analyze 7
tools\rtx.bat burst list
tools\rtx.bat burst remove 7
```

`session burst` sends the command, waits until the runtime has written every
file, and prints the burst's folder. A burst is named by its folder or, as
here, by its id alone: an id is looked up in `Screenshots` in the running
client's game directory, or the launcher's when no client is running.

The game replies when a burst starts, not when its files are written. A burst
started with a plain `command` therefore needs
`burst analyze <id> --wait <seconds> --frames <n>`, which waits until
`frames.txt` lists the frames asked for, every channel has a file for each, and
the files have stopped growing.

Use a new id for every burst in a session. The runtime starts a burst when the
id changes, so the command refuses the id it used last. An id used in an
earlier launch works: the new burst's images replace the old ones, `frames.txt`
lists the new frames only, and images a longer old burst left behind are
ignored. Without an id the command takes one from the clock. `burst list`
shows the bursts in the game directory with their ids, frame counts and sizes,
and `burst remove <id>...` or `burst remove --all` deletes them.

`analyze` decodes the folder and writes `analysis/` beside the frames:

| File | What it shows |
|---|---|
| `overview.png` | Every channel of the first frame, labelled |
| `variation.png` | For every channel, how much each pixel changed across the burst |
| `<channel>_first.png`, `<channel>_variation.png` | The same, one channel at full size |
| `<channel>_variation_raw.png` | The plain per-pixel standard deviation |
| `summary.json` | The numbers below, the hottest screen cells per channel, and the runtime's frame ids and time steps |

It prints one line per channel: the fraction of pixels that changed, the 99th
percentile deviation, the channel's mean level (0 is black, 1 full scale), and
where on an 8 by 8 grid of the screen the channel changed most (row 0 is the
top). The level answers what a fraction cannot: whether a room is lit at all.

A grid cell is larger than most things in a scene, and a whole-image fraction
hides a small object: a glass block that varies at 9% of its own pixels is
0.5% of the image. `--region <left>,<top>,<right>,<bottom>` on `analyze` and
`compare` reports the numbers for that part of every channel, given as
fractions of the image so that one region fits the final image and the
smaller surface inputs alike. `--region 0.47,0.5,0.53,0.62` is a block near the
middle of the screen. The images and the hottest cell stay those of the whole
image.

| Channel | What it is |
|---|---|
| `beauty` | The final image, at output resolution |
| `composite` | The image before upscaling and tonemapping |
| `albedo`, `normal`, `roughness` | Surface inputs at render resolution |
| `linearZ` | View distance |
| `motion` | Screen-space motion in pixels; no motion is mid grey |
| `debugView` | The active Remix debug view, when one is on |

Reading the result:

- **The channel that varies names the stage.** A steady `albedo` and `normal`
  under a changing `beauty` point at lighting or the denoiser. An input that
  changes in a still scene points at capture or materials.
- **Have something to compare with.** A path-traced image varies a little from
  frame to frame when nothing is wrong, and animated things (flames, water,
  particles, entities) vary by design. A burst means most beside the same pose
  on the revision before the change, or, when there is no change to compare,
  beside a plain opaque surface in the same frame.
- **Two launches never match pixel for pixel.** The path tracer's noise differs
  on every run, and clouds, animated textures, particles and mobs follow game
  time or chance. On a still, opaque scene the same build launched twice gave
  the same `normal`, `roughness`, `linearZ` and `motion` to within 0.1% of
  pixels, but `beauty` differed at about 3% of them, six times its variation
  inside one burst. A difference between two revisions means something only
  above what the same revision shows against itself, in a scene with the moving
  parts taken out. [`burst compare`](#comparing-two-bursts) measures it that way.
- **Glass and water vary in their inputs.** In a still scene on the shipped
  configuration the `albedo` channel over glass and water changes from frame to
  frame. Variation there is a lead, not yet a capture fault.
- **Edges are not counted.** The surface inputs are rendered with a different
  sub-pixel offset each frame, so every edge moves by a pixel in a perfectly
  still scene. The variation images and numbers measure each pixel against the
  settled value of its 3 by 3 neighbourhood, which ignores that. The `_raw`
  image shows it.
- **The composite does not compare between frames under sparse rendering.**
  With the shipped configuration only part of it is shaded each frame.
- **Size.** Twelve frames at 1280 by 720 are about 200 MB. The runtime bounds a
  burst at 120 frames.

One debug view can ride along: set it with
`/rtx dev option rtx.debugView.debugViewIdx <index>` before the burst and it is
dumped as `debugView` beside the final image of the same frame.

The PNG files `analyze` and `compare` write are ordinary images. For a
measurement the tables do not give, `uv run --project tools python` has NumPy
and Pillow.

## Comparing Two Bursts

```batch
tools\rtx.bat burst compare <before> <after> --floor <before-again>
tools\rtx.bat burst compare 1 2
```

`compare` reports what changed between two bursts of the same pose and scene,
normally the base revision and the changed one. It writes `comparison.png`
(before, after and change for every channel), `comparison.json`, and one
before, after and change image per channel into `<after>/compare_<before>/`,
or the folder `--out` names. `--wait` first waits for `<after>` to finish
writing. Neither burst needs an `analyze` first, and two twelve-frame bursts at
1280 by 720 take about seven seconds.

Two captures never match pixel for pixel, so `compare` does not subtract
pictures. For each channel it takes the settled image of each burst, the
per-pixel median over its frames, forgives an edge that sits one pixel over,
and counts a pixel as changed only where the difference exceeds the noise known
at that pixel:

- what varies inside either burst, which excuses a flame or anything else that
  moves during a burst;
- with `--floor`, what differs between `<before>` and a second capture of the
  same revision from another launch, which excuses what no two runs agree on.
  When both bursts come from one session, for a switch flipped while the game
  runs, the floor is a second capture of the first state from that session.

| Column | Meaning |
|---|---|
| `changed` | Fraction of pixels that differ by more than the noise known there |
| `raw` | Fraction that differ at all, before any noise is excused |
| `floor` | Fraction that differ between the two captures of the base revision |
| `p99` | 99th percentile of the difference above noise |
| `level` | Mean level of the channel before and after, 0 black to 1 full scale |
| hottest cell | Where on the 8 by 8 screen grid the change is concentrated |

What to expect from a still scene, twelve frames a burst, each capture taken
after a settle:

| Comparison | `beauty` | `albedo` | `normal` | `linearZ` |
|---|---|---|---|---|
| Separate launches, same revision, no floor | 2.7% | 4.2% | 0.2% | 0.1% |
| Separate launches, same revision, with floor | 0.7% | 0.8% | 0.1% | 0.1% |
| Separate launches, one block added, with floor | 5.1% | 4.1% | 2.0% | 2.1% |
| One session, nothing changed, no floor | 0.1% | 1.8% | 0.1% | 0.0% |
| One session, nothing changed, with floor | 0.0% | 0.6% | 0.0% | 0.0% |

So within one session the final image of an unchanged scene differs at about
0.1% of pixels and half a percent is already a change, while across launches
it needs a floor, and a result under about one percent is then not evidence.
The surface geometry can be compared without a floor either way.

`albedo` is the noisy channel, most of all over glass and water. Without a
floor an unchanged scene with one glass block showed 6.4% with four frames a
burst, 1.8% with twelve, 1.7% with twenty-four and 0.8% with forty-eight, and
a plain stone room lit by one torch about 3% with twelve. Judge it with a
floor, or by whether its hottest cell is where it always is or somewhere new.
A longer burst costs time and space in proportion: twelve frames take 3
seconds to capture and 7 to compare, forty-eight take 6 and 20.

`compare` cannot make a moving scene comparable. Mobs, particles and clouds are
somewhere else in every capture; take them out of the scene or compare the
`analyze` numbers of each burst instead. Channels that only one burst has, or
whose sizes differ, are listed as skipped.

## Related

- [In-Game Guide](../../docs/IN_GAME_GUIDE.md) for the `/rtx` commands a player uses.
- [Rendering Diagnostics](../../docs/RENDERING_DIAGNOSTICS.md) for what a
  symptom usually means.
- [Benchmarking](BENCHMARKING.md) for frame-exact captures along a camera path.
