# The scene for the worked example: a wall behind three blocks whose surfaces differ.
# It replaces data/scene/function/build.mcfunction in a world made by `tools\rtx.bat world new`,
# and runs with /function scene:build once the player has joined.
#
# The floor's top is y=63, so y=64 is the first air block. The player spawns at 8.5 64 2.5
# looking toward positive Z, which is where the wall is.
fill 0 64 10 16 69 10 minecraft:stone_bricks
setblock 5 64 8 minecraft:gold_block
setblock 8 64 8 minecraft:glass
setblock 11 64 8 minecraft:oak_planks
