---
name: verify-in-game
description: Use when a change to rendering, capture, lighting, materials, particles, entities, presentation or a loader needs checking in a running game, when asked to launch Minecraft and look, test a feature in game, take or compare screenshots, or when investigating flicker, popping, ghosting or another fault that only shows over time.
---

# Verifying In A Running Game

The test suites do not cross the JNI boundary and do not render, so a rendering
change is unverified until someone has looked at it in a running game. You can
be that someone: the game can be launched, driven, and read back without a
person at the keyboard.

This is guidance, not a procedure. Decide what the change could have broken,
pick the evidence that would show it, and use as little of what follows as
answers the question. Every task needs its own scene and its own evidence.

## What You Have

| To | Use |
|---|---|
| Make a world to build a scene in | `tools\rtx.bat world new <name> [--scene <file>]`: a flat, empty world that allows commands and holds still |
| Start the game | To test a change, a loader's development client: `tools\rtx.bat world stage <name> --game-dir run`, then the loader's `runClient` task. It needs no launcher or sign-in; [Contributing](../../../CONTRIBUTING.md#testing-in-a-development-client) has the command. Or `tools\rtx.bat launch`, optionally `--world <name> --loader <id>`, which builds, installs and starts through a signed-in Prism; `tools\rtx.bat doctor` says whether that would be blocked. Either returns when the game exits, so run it in the background |
| Wait, send commands and keys, screenshot, close | `tools\rtx.bat session ...`, or `session run <steps file>` for many steps in one process |
| Know the scene has stopped changing | `session settle`, which runs `/rtx dev settle` and waits for its verdict: terrain in place and the image no longer converging. `--geometry` skips the image |
| Put the camera somewhere and keep it there | `/rtx dev camera hold [x y z yaw pitch]`, `/rtx dev camera release` |
| Change the renderer without a restart | `/rtx dev option <key> [value]` for runtime options, `/rtx dev setting <id> [value]` for the mod's own |
| See more than the final image | `session burst [frames]`, which runs `/rtx dev capture burst` and waits for the files, then `tools\rtx.bat burst analyze <id>` |
| Tell what changed between two captures | `tools\rtx.bat burst compare <before> <after> [--floor <before-again>]` |
| Get the numbers for one object rather than the screen | `--region <left>,<top>,<right>,<bottom>` on `burst analyze` and `burst compare`, in fractions of the image |
| Find where a block or an entity is in the image | `/rtx dev camera project <x> <y> <z> [<x2> <y2> <z2>]` gives the point, or the region a box covers, written as `--region` takes it |
| Know what is under a point of the image | `/rtx dev probe [<u> <v>]`: the block or entity the game has there, its light, its textures, and its region |
| Know what a frame costs | `session measure [seconds]`, which runs `/rtx dev measure` and adds whether the window had the foreground and the game's GPU memory |
| Know what the machine is doing | `session status`: window size, foreground, the resource packs the game loaded, GPU memory, other game clients on the GPU |
| See what bursts exist and free their space | `tools\rtx.bat burst list`, `tools\rtx.bat burst remove <id>...` |
| Read state as text | `/rtx status`, `/rtx lights`, `logs/latest.log`, `rtx-remix/logs/remix-dxvk.log`. `Remix Handles` in the status counts the meshes, instances, textures, materials and lights the mod holds in the runtime. `Active Lights` counts the lights the mod draws itself: the sky's, placed Copper Beacons, and those entities carry, a held torch among them. `/rtx lights` counts terrain block lights |

[Driving A Running Client](../../../tools/docs/SESSIONS.md) has the commands, the
steps-file format, and how to read a burst.
[Patterns That Have Worked](patterns.md) has the ways these tools answered
real questions here, with the numbers each gave. The
[In-Game Guide](../../../docs/IN_GAME_GUIDE.md) lists the commands a player
uses; the ones for checking sit apart from those, under `/rtx dev`.
[Rendering Diagnostics](../../../docs/RENDERING_DIAGNOSTICS.md) says what a
symptom usually means.

## Choosing Evidence

**Text first.** `/rtx status`, a settle reply, and new warnings or errors in the
two logs are cheap to read and often answer the question. A still scene whose
counts keep moving is churning. Open images when a number or the task calls for
them.

**A screenshot** shows the final image at one instant, as the player sees it.
Take the before and the after from the same held pose, after a settle, at the
same time of day. It has the HUD on it, and with the HUD vanilla's vignette,
which darkens the picture where the player stands in the dark; a burst's
`beauty` image has neither, so compare like with like.

**A burst** shows change over time and separates stages. It dumps the final
image and the surface inputs behind it from consecutive frames, and the
analysis reports how much each one varied and where. A steady input under a
varying final image points at lighting or denoising; an input that varies in a
still scene points at capture or materials. Animated things and path-tracing
noise vary by design, so have something to compare with: the same pose on the
base revision, or a plain opaque surface in the same frame.

The tables give each channel's mean level as well as how much of it changed,
which is the quick answer to "is it lit" or "did it get brighter".

**A comparison of two bursts** says what a change did. Two launches never
match pixel for pixel: the same revision captured twice differs at a few
percent of the final image and almost nowhere in the surface geometry. `burst
compare` excuses what varies inside a burst, and with a second capture of the
base revision as `--floor`, what differs between any two runs. Read its result
against that floor, and take mobs, particles and clouds out of a scene you mean
to compare, because nothing can excuse those. `compare` reads the two bursts
directly; neither needs an `analyze` first.

**A switch flipped in one session** is the quietest comparison there is, since
nothing but the switch differs: an `/rtx dev option` or `/rtx dev setting`, a
block placed, the time of day. Capture, flip, settle, capture, flip back,
settle, capture again. The third capture is the floor for the first two
(`burst compare 1 2 --floor 3`), and comparing it with the first shows whether
the switch really went back. Settle after every flip: the image takes from a few
seconds to most of a minute to stop moving, and a burst taken sooner differs
from one taken later by more than most changes do.

**A Remix debug view** isolates one input: texture coordinates, normals,
emission, mesh identity. Switch it live with
`/rtx dev option rtx.debugView.debugViewIdx <index>` and `0` to turn it off. The
indices belong to the pinned runtime;
[Getting Started](../../../docs/GETTING_STARTED.md#viewing-a-remix-debug-view)
lists useful ones.

**A camera path with the fixed clock** gives the same pose on the same frame
number in two builds, for faults that only show in motion. See
[Camera Paths](../../../docs/CAMERA_PATHS.md) and
[Benchmarking](../../../tools/docs/BENCHMARKING.md).

## Building A Scene

Most checks need a scene made for them. `tools\rtx.bat world new <name>` writes
a flat, empty world under `tools/assets/worlds/<name>/` without the game:
creative mode, commands allowed, and nothing that moves by itself (no daylight
cycle, weather, mob spawning, fire spread or random ticks, time at noon). Its
data pack has one function, `scene:build`, in
`world/datapacks/scene/data/scene/function/build.mcfunction`: put the scene
there, or name a file with `--scene`. `launch --world <name>` stages the world,
and each launch stages it again, so whatever the function builds is rebuilt
every time. An existing save becomes a fixture the same way with
`world import <save> --name <name>`.

Facts about datapacks on 1.21.1:

- `pack_format` is 48 and the folders are singular: `function/`,
  `tags/function/`.
- A `load` function runs before the player has joined. Anything that needs the
  player (a teleport, an item in the hand) goes in a function the session calls
  with `/function` after `session wait`.
- `/function`, `/setblock`, `/time`, `/weather` and `/gamemode` need a world
  that allows commands. The `/rtx` commands do not.
- With `gamerule sendCommandFeedback false` and `logAdminCommands true`, a
  function still logs `Running function <name>`, which is the line to expect.
- `gamerule doDaylightCycle false` stops the clock; `/rtx camera time <ticks>`
  sets it and needs no commands allowed.

A flat world, a fixed time, weather off and mob spawning off keep a scene still
enough that what varies is what you are testing.

To test a light, shut the daylight out: a torch is invisible at noon, and
midnight still has sky light. A hollow box of blocks around the camera
(`/fill ... hollow`) is black inside. Relighting a scene that much takes the
image most of a minute to settle.

## A Worked Example

[example/](example/) holds one small check from end to end, to adapt rather than
to follow: [build.mcfunction](example/build.mcfunction) is a scene, and
[steps.txt](example/steps.txt) captures it, removes one block, and captures it
again.

```batch
tools\rtx.bat world new scratch --scene .claude\skills\verify-in-game\example\build.mcfunction
tools\rtx.bat world stage scratch --game-dir run
gradlew.bat ":versions:1.21.1:fabric:runClient" "-PmcVersion=1.21.1" "-Ploader=fabric" "-PbenchmarkQuickPlayWorld=scratch"
tools\rtx.bat session run .claude\skills\verify-in-game\example\steps.txt
tools\rtx.bat burst compare 1 2
tools\rtx.bat session close
```

The Gradle line returns when the game exits, so it runs in the background while
the rest runs. `tools\rtx.bat launch --world scratch` in place of the second and
third lines does the same through Prism. The comparison names the removed block's screen cell in `albedo`,
`normal` and `linearZ`, and writes one image with before, after and change for
every channel.

## Easy To Trip On

- **An unfocused window renders at 10 FPS by default**, and your session is
  usually unfocused. `world stage` lifts the cap for a development client;
  after `launch`, `/rtx dev setting framerate.unfocused max` lifts it for the
  session.
- **A staged game folder starts every session alike**: sound off, 1280x720,
  English, the view of the tools configuration, a player named `Dev`. The
  graphics preset is the one thing left to the machine; `session status`
  reports it as `graphicsPresetAtStart`.
- **An open screen swallows chat.** Give `session command` an `--expect` so a
  lost command is noticed. Escape with no screen open opens the pause menu,
  which pauses a single-player world.
- **Git Bash turns `"/rtx ..."` into a path** before the tool sees it. Set
  `MSYS_NO_PATHCONV=1` there, or use a steps file, PowerShell or cmd.
- **`F2` reads Minecraft's framebuffer**, not what the window presents. Frame
  generation and the world-loading screen are composed later, so a fault there
  needs a capture of the window.
- **`F1` hides the first-person hand as well as the HUD.** Do not use it for a
  held-item check.
- **`session screenshot` clears chat first**, because every reply stays in
  chat for ten seconds. A picture taken with `key F2` has those replies in it.
  A burst's images have no HUD or chat.
- **The game answers a burst when it starts, not when it is written.**
  `session burst` waits for the files and prints the folder. Sent as a plain
  command, a burst needs `burst analyze --wait` and an id the session has not
  used.
- **One client per checkout, and no Gradle while it runs.** Close the game
  before building again, or use another worktree.
- **The development client is not the shipped mod.** It is the place to test
  rendering and behaviour. Remapping, packaging, the installer and anything a
  launcher does need `tools\rtx.bat launch` or an installed build.
- **A burst needs a runtime that has it.** The command says when the staged
  runtime does not. Twelve frames are about 200 MB; `burst list` shows what is
  there and `burst remove` deletes what you are done with.
- **The first launch on a machine compiles shaders**, the first sight of
  anything builds its geometry, and the image goes on converging after both. A
  settle waits all of that out; a fixed sleep guesses. It replies
  `image steady`, or `image level, not still` in a scene where something
  animates, which is as still as that scene gets.
- **The game thinks its window is active when it merely opened behind
  another.** Frame times depend on the desktop's real foreground window, which
  only `session status` and `session measure` report.
- **Nothing in a picture says which resource packs were loaded.** A
  development client's game folder has none unless one was put there;
  `session status` lists what the game loaded.
- **A change made with `/rtx dev option` or `/rtx dev setting` lasts for the
  session.** Read a value before you change it, and put back what you changed if
  the session goes on to other checks. `/rtx dev camera release` stops holding
  the camera and leaves the player where the hold put them.

## Saying What You Found

State what you looked at and what you saw: the scene, the pose, the revision,
and the evidence, with the before and after for a visual change. If you could
not launch, or looked at less than the change touches, say that instead of
implying the change was seen working.
