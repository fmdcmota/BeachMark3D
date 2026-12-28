# A wear test you can run

A printed bush turns on a steel pin under a hung weight. You measure the bore as it wears, and
compare it with what the program predicts. It checks the one thing nobody has checked: **no
prediction of this program has been compared with a real part**.

One bush takes about 90 hours of running. It can show the prediction wrong; it cannot prove it
right.

## What you need

- The frame and the test block, printed from `frame.part.txt` and `block.part.txt` in PLA (open
  `main.asm.txt` in the app to see them and save STL files). Print the block with the bore
  upright, and ream or drill the bore to 8.2 mm.
- 54 mm of 8 mm hardened steel rod (a linear rail or silver steel). This is the pin.
- A gear motor that can be turned down to 40 rpm, and a coupling to the pin. A 608 bearing in the motor wall
  takes the side load off the motor.
- 3 kg hung from the 4 mm hole under the bush: two 1.5 L bottles of water on a cord.
- Calipers that read to 0.01 or 0.02 mm, a thermometer (a thermocouple is best), a clamp.

The tail of the block rests on the post, which stops it going round. Turn the pin so that
friction pushes the tail down onto the post. Keep fingers clear of the coupling, and put
something soft under the bottles.

| In the test | Value |
|---|---|
| Pin | 8 mm hardened steel, dry |
| Bush | PLA, 12 mm long, 8.2 mm bore |
| Weight | 3 kg (29.4 N) |
| Speed | 40 rpm |
| Running time | 90 h, measured at 0, 20, 40, 60 and 90 h |

If your weight, speed or sizes differ, change them in `loadcase.toml`. The prediction follows.

## What to do

1. Mark the top of the block. Before the first run, measure the bore up and down (**vertical**)
   and across (**horizontal**), at the middle of its length if you can. Take each three times
   and write the middle one on the line for 0 hours in `results.csv`.
2. Run for 15 minutes and take the temperature of the pin beside the block. The program expects
   the bush to warm by some 15 °C. PLA softens near 50 °C: above 45 °C, lower the speed
   (and write it in `loadcase.toml`): a softened bush spoils a wear test.
3. At each time, let it cool, take the block off, measure both ways and write them down.
4. Compare:

       beachmark compare-test experiments/bush_wear/results.csv

   It prints, for each line, how much the bore has grown up and down, the predicted middle value
   and the range that 9 bushes in 10 should fall in, and what wear rate your result stands for.
   It ends with code 1 if the last measurement is outside the range.

## What to make of it

The range is wide, about ten times each way, because the wear rate of printed PLA is not well
known. **Inside** the range means little beyond this: nothing is grossly wrong. **Outside** it
means the table value is wrong for your filament and printer, or the model is; run a second bush
before deciding which. With several bushes, the wear rate to put in your own load cases is the
middle of what they give.

A printed bore is rarely round, so the first hours may show more wear than later ones. Horizontal
is a control: the load never presses there, so it should hardly change.
