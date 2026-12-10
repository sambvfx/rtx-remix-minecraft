# Patterns That Have Worked

Ways the tools in [SKILL.md](SKILL.md) have answered real questions on this
project. Each says what was asked, what answered it, the numbers it gave, and
where it misled. None is a procedure. Take the idea, or the half of it that
fits, and expect your scene to need something these did not.

The numbers are from one desktop at 1280x720. They are here so you can tell
when yours are of the same kind, not to be matched.

## Comparing

**One session, one switch.** When the thing under test can be flipped while the
game runs, an `/rtx dev option`, an `/rtx dev setting`, a block, the time of
day, nothing else differs between the captures. A third capture with the switch
put back does two jobs: it is the noise floor for the first two, and comparing
it with the first shows the switch really went back. In a still scene a burst
taken at the settle reply matched one taken 25 seconds later to within 0.3% of
the final image, so the floor can be that low. Read a written option back a
frame or two later; a write that did not take looks exactly like a change that
did nothing.

**Two launches, the change and its base.** A code change cannot be flipped, so
it is two launches at one held pose: the base revision and the change, built
in turn in one worktree or side by side in two, with the same world staged
into each (`world stage --game-dir`). `burst compare` takes a folder path, so
the bursts need not be in one game directory. Two launches of the same
revision already differ at a few percent of the final image and almost nowhere
in `albedo`, `normal` and `linearZ`, so a second capture of the base as
`--floor` is what separates the change from the launch.

**Read the object, not the screen.** A change to one block moves a whole-image
number by a fraction of a percent. `/rtx dev camera project` gives the region of
a block or an entity's box, and `--region` gives that region's numbers. The
level column answers "is it lit" and "did it get brighter" without opening a
picture: a held torch's head read 0.518 lit and 0.000 doused. The region is a
rectangle around a box in perspective, so it holds some background. Removing one
block changed 88% of its projected region, and 97% of the pixels that changed
were inside it.

## Timing

**Alternate inside one session, forwards then backwards.** Separate launches
are not comparable for frame time, and the window's place on the desktop moves
it by about half. What worked was one session with the frame rate uncapped,
each setting measured in turn and then again in reverse order (A B C D D C B
A), still and in motion separately, with a few seconds after each flip before
the measurement. That resolved a difference of 0.1 to 0.3 ms on a 3 ms frame.
`session measure` reads the frame times and says whether the window had the
foreground while it did. A frame-rate cap, vanilla's or the unfocused limit,
hides everything: check the measured rate is not a round number.

**How long it takes to recover is a measurement.** The time a settle takes
after a disturbance is the image's convergence time, and it is repeatable.
After a jump from noon to midnight it was 46 to 55 seconds; with the radiance
cache's accumulation shortened from 1000 frames to 100 it was 13. A still
scene settles in about 7 seconds and the first settle after joining in 10 to
13, so anything far above that is something still converging. In a scene with
animation the reply is `image level, not still` after 12 seconds or more
whatever else is going on, so there the time says little.

## Flicker And Motion

**Which stage varies.** A burst of a still scene separates the stages. Inputs
that hold still under a final image that does not put the fault in lighting or
denoising; an input that varies puts it in capture or materials. Noise and
animation vary by design, so the reading needs a reference in the same frame:
a plain opaque surface beside the suspect.

**Flicker the eye sees is patch-sized.** The share of pixels that vary is
dominated by path-tracing noise, which is everywhere and looks fine. Averaging
the image in 8 by 8 pixel blocks first removes texel shimmer and keeps patches
that pulse. Looking up through leaves, one option took the share of varying
pixels from 21.4% to 1.6% and the block-mean variation from 0.0121 to 0.0021,
while two other options people expected to matter moved neither number.

**Motion: the same path twice on the fixed clock.** `/rtx camera play <name>
fixed-60` puts the camera at the same pose on the same path frame every time,
so two runs of one setting differ only by what is unstable in the image. A
burst does not start on a known path frame, so the runs have to be lined up:
slide one against the other for the smallest difference, and use the same pair
one frame apart as the yardstick for what alignment is worth. Walk the path
once after changing a setting, so every setting has seen it before it is
measured. A burst holds 120 frames at most, two seconds of a 60 Hz path.

## Finding A Cause

**Turn things off one at a time, and measure the same thing each time.** A
long tail after a relight was first blamed on auto-exposure, then on the
indirect lighting mode. Each was a guess until its option was flipped and the
settle time read again: neither changed it, and shortening the radiance
cache's accumulation did. An option that resets a piece of state
(`resetHistory`) and makes the symptom vanish at once names the stateful part.
Do not name a cause in a message before a flip has confirmed it.

**Counts that should come back down.** `Remix Handles` in `/rtx status` and
the GPU memory in `session status` are for round trips: a resource reload
(`key F3+T`), leaving and rejoining, a block placed and removed. In the
showcase world with the Materials pack, memory read 30 seconds after each of
several reloads showed 0.4 to 0.8 GiB more held each time and never released.
In a flat world with no pack two reloads added nothing, to memory or to any
count, so a leak has to be looked for with the content that has it. The
instance count moves by one or two without a leak: taking a block out and
putting it back left one fewer. What marks a leak is growth with every cycle.
The memory reading at rest repeats to within a few MiB between launches and
does not depend on the window being in the foreground. One launch read several
hundred MiB high for no reason found, so quote a difference from at least two
launches of each side.

## Scenes

**A light needs the dark.** A torch is invisible at noon and midnight still
has sky light, so a light is tested inside a hollow box of blocks. Relighting
a scene that much takes the image most of a minute to settle. In a dark room a
screenshot is not the burst's `beauty` image: vanilla's vignette darkened the
screenshot to 0.7 of it, where at noon the two agree to 0.996.

**Know what was loaded.** Two passes of a foliage study measured the baseline
textures because the development client's game folder had no pack in it, and
nothing in the captures said so. `session status` lists the packs the game
loaded. A pack can be given to a development client as a link in
`run/resourcepacks`; remove the link before anything deletes `run/`, because a
recursive delete follows it into the pack.

**Take out what moves by itself.** Mobs, particles, clouds, flowing water and
a moving sun differ between any two captures and nothing excuses them. A world
from `world new` has none of them. When the thing under test is one of them,
it is the only one left in.
