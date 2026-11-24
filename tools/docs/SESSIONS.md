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
tools\rtx.bat session command "/rtx settle" --expect "Scene settled" --timeout 90
tools\rtx.bat session key F2
tools\rtx.bat session screenshot
tools\rtx.bat session close
tools\rtx.bat session run steps.txt
```

| Command | What it does |
|---|---|
| `wait` | Waits for the client's window, for the player to join a world, and for the game to answer a command, then prints `status` |
| `status` | Prints the PID, window, game directory, log path, and whether the player has joined, the window is in the foreground, and it is responding |
| `command "<chat line>"` | Types the line into chat and prints the log lines that followed |
| `key <name>...` | Presses keys: a letter, a digit, `F1` to `F24`, or a name such as `ESC`, `ENTER`, `TAB`. Names joined by `+` hold all but the last, as in `F3+T` |
| `screenshot` | Presses `F2` and prints the path of the PNG the game wrote |
| `close` | Closes the window as its close button does and waits for the game to exit |
| `run <file>` | Runs a file of steps in one process; `-` reads the steps from standard input |

`command` without `--expect` collects the log for `--settle` seconds (1.5 by
default) and prints it. With `--expect <regex>` it waits up to `--timeout`
seconds for a matching line and exits non-zero if none arrives. Give the
expected reply whenever you know it: it is both faster and a real check that
the command landed. Expect the reply that means success. `/rtx settle` answers
`Scene settled ...` or `Scene NOT settled ...`, so expecting `Scene settled`
with a timeout a little longer than the settle's own fails the step when the
scene never went quiet.

### Steps Files

Each line of a steps file is a step written as it would follow `session` on the
command line. Blank lines and lines starting with `#` are skipped, and
`sleep <seconds>` pauses. Quotes group words; a backslash is an ordinary
character, so a regular expression is written without doubling.

```text
# Hold a pose, wait for the scene to go quiet, and take a picture without chat in it.
command "/rtx setting framerate.unfocused max" --expect "Setting framerate.unfocused"
command "/rtx camera hold 8.5 64 2.5 0 6" --expect "Camera held"
command "/rtx settle" --expect "Scene settled" --timeout 90
sleep 11
screenshot
```

A run stops at the first step that fails unless `--keep-going` is given, prints
each step with its result and time, and exits non-zero if any step failed. One
process finds the client once, so a step costs about a second where a separate
`session` call costs about two.

## Things To Know

**An unfocused window is slow by default.** The mod caps an unfocused window at
10 FPS, so anything counted in frames takes twelve times longer behind other
work. `/rtx setting framerate.unfocused max` lifts the cap for the session, and
`render.modSettings` in the tools configuration pins it for every launch.
`status` reports whether the window is in the foreground.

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

**The join line comes before the game can take a command.** The world-loading
screen stays up for up to six seconds after it, longer behind other windows,
and swallows chat. `wait` types `/rtx camera` until the game answers, so the
first step after it lands.

**`F2` saves Minecraft's own framebuffer.** That is the path-traced image with
the HUD, but not necessarily what the window presents: frame generation and the
world-loading screen are composed later. For a fault in presentation, capture
the window instead.

**Chat stays in a screenshot for ten seconds.** Every reply is a chat line, and
a settle reply carries a frame count that differs between runs. Sleep eleven
seconds after the last command before a screenshot that will be compared, or
hide chat in Minecraft's Chat Settings. `F1` hides chat too, but also the
first-person hand. A burst's images never contain the HUD or chat.

**A held pose is what `/tp` takes.** `x y z` is the position of the player's
feet, and yaw and pitch are the angles the `F3` screen shows: yaw 0 looks
toward positive Z, and a positive pitch looks down.

**Time moves unless it is stopped.** `/rtx camera time <ticks>` sets the time of
day; `/gamerule doDaylightCycle false` keeps it there in a world that allows
commands.

**Chat accepts at most 256 characters**, and the in-game commands a session
sends are the ones in the [In-Game Guide](../../docs/IN_GAME_GUIDE.md) plus
vanilla's, which need a world that allows commands.

**A world to build a scene in.** `tools\rtx.bat world new <name>` writes a
flat, empty world that allows commands and holds still, with a `scene:build`
function to fill in. See [Benchmark Fixtures](BENCHMARK_FIXTURES.md) for how a
world fixture is laid out and staged.

**When a script starts the tools, give them their own standard input.** Run
from a script that shares its input with other processes, `rtx.bat` has been
seen to block before printing anything. Redirecting its input from `NUL` (or
the script language's equivalent) avoids that.

## Reading A Burst

`/rtx capture burst [frames] [id]` has the Remix runtime dump, for each of a run
of consecutive frames, the final image and the screen-aligned surface inputs
behind it into `Screenshots/burst_<id>/` in the game directory. Every image of
one frame comes from that same frame. It needs a runtime that has the
`rtx.burstCapture` options; the command says so when it does not.

```text
command "/rtx capture burst 12 7" --expect "Burst capture 7: 12 frames"
```

```batch
tools\rtx.bat burst analyze 7 --wait 60 --frames 12
```

A burst is named by its folder or, as here, by its id alone: an id is looked up
in `Screenshots` in the running client's game directory, or the launcher's when
no client is running.

The game replies when a burst starts, not when its files are written. `--wait`
has `analyze` wait until `frames.txt` lists the frames asked for, every channel
has a file for each, and the files have stopped growing.

Use a new id for every burst in a session. The runtime starts a burst when the
id changes, so the command refuses the id it used last. An id used in an
earlier launch works: the new burst's images replace the old ones, `frames.txt`
lists the new frames only, and images a longer old burst left behind are
ignored. Without an id the command takes one from the clock.

`analyze` decodes the folder and writes `analysis/` beside the frames:

| File | What it shows |
|---|---|
| `overview.png` | Every channel of the first frame, labelled |
| `variation.png` | For every channel, how much each pixel changed across the burst |
| `<channel>_first.png`, `<channel>_variation.png` | The same, one channel at full size |
| `<channel>_variation_raw.png` | The plain per-pixel standard deviation |
| `summary.json` | The numbers below, the hottest screen cells per channel, and the runtime's frame ids and time steps |

It prints one line per channel: the fraction of pixels that changed, the 99th
percentile deviation, and where on an 8 by 8 grid of the screen the channel
changed most (row 0 is the top).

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
`/rtx option rtx.debugView.debugViewIdx <index>` before the burst and it is
dumped as `debugView` beside the final image of the same frame.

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
writing.

Two captures never match pixel for pixel, so `compare` does not subtract
pictures. For each channel it takes the settled image of each burst, the
per-pixel median over its frames, forgives an edge that sits one pixel over,
and counts a pixel as changed only where the difference exceeds the noise known
at that pixel:

- what varies inside either burst, which excuses a flame or anything else that
  moves during a burst;
- with `--floor`, what differs between `<before>` and a second capture of the
  same revision from another launch, which excuses what no two runs agree on.

| Column | Meaning |
|---|---|
| `changed` | Fraction of pixels that differ by more than the noise known there |
| `raw` | Fraction that differ at all, before any noise is excused |
| `floor` | Fraction that differ between the two captures of the base revision |
| `p99` | 99th percentile of the difference above noise |
| hottest cell | Where on the 8 by 8 screen grid the change is concentrated |

What to expect, from the same still scene captured in separate launches:

| Comparison | `beauty` | `albedo` | `normal` | `linearZ` |
|---|---|---|---|---|
| Same revision, no floor | 2.7% | 4.2% | 0.2% | 0.1% |
| Same revision, with floor | 0.7% | 0.8% | 0.1% | 0.1% |
| One block added, with floor | 5.1% | 4.1% | 2.0% | 2.1% |

So a floor is worth a third capture when the final image matters, the surface
inputs can be compared without one, and a result under about one percent of
`beauty` or `albedo` is not evidence of a change. The residue sits on glass and
water; the hottest cell says whether a change is there or somewhere new.

`compare` cannot make a moving scene comparable. Mobs, particles and clouds are
somewhere else in every capture; take them out of the scene or compare the
`analyze` numbers of each burst instead. Channels that only one burst has, or
whose sizes differ, are listed as skipped.

## Related

- [In-Game Guide](../../docs/IN_GAME_GUIDE.md) for the `/rtx` commands.
- [Rendering Diagnostics](../../docs/RENDERING_DIAGNOSTICS.md) for what a
  symptom usually means.
- [Benchmarking](BENCHMARKING.md) for frame-exact captures along a camera path.
