# Hinged lid

A printed 200 x 120 mm lid (130 g) on a box, on two 3 mm steel pins 140 mm apart.
A motor at the left pin swings it from shut to 100 degrees and back, 2 s each way.
A cord on the handle, right of the middle, drags with 4 N and pulls 3 N sideways.

    beachmark run examples/hinged_lid/main.asm.txt examples/hinged_lid/loadcase.toml

## Answer

Nothing assessed fails within 200 hours. The motor, a real
[Pololu 37D 70:1 12 V](https://www.pololu.com/category/116/37d-metal-gearmotors), is nearest its
limit: what it can hold all day is 1.4 times what the lid asks all the time. The right hinge carries about twice the radial load of the left
(5.1 N against 2.7 N). The box and lid themselves are not checked for strength.

## "Not fixed by statics"

The two hinges hold the lid in more ways than are needed to stop it moving. Balance
of forces gives only the total push along the pins (3 N), not how much each hinge
takes. The answer shown assumes equal hinges (1.5 N each) and varies their stiffness
between samples; the report says how far each hinge's load then moves. Each bush can
also resist tilting a little, so the radial split is not strictly fixed either, but
here it is within 1% of "moments about the other hinge".
