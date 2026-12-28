# Geared winch

A gear motor turns a printed 15-tooth pinion, which drives a 45-tooth gear (module 2) on an
8 mm steel shaft. The shaft runs in a printed bush and a 608 ball bearing and carries a
30 mm drum that lifts 3 kg on a cord.

```
beachmark run examples/geared_winch/main.asm.txt examples/geared_winch/loadcase.toml
```

The motor is a real one, a [Pololu 25D HP 12 V 34:1](https://www.pololu.com/category/115/25d-metal-gearmotors),
named in the load case with where its figures were read.

The answer: nothing assessed is likely to fail in 50 hours. The nearest to its limit is the
motor overheating (reserve 1.6), then wear and root fatigue of the pinion teeth.

One cycle is three turns of the motor, because that is when the drum is back where it began.

Not covered: the weight of the parts (without PartUp), the two
keys that fix the drum and gear, and pitting of plastic teeth.
