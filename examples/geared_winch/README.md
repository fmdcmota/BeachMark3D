# Geared winch

A gear motor turns a printed 15-tooth pinion, which drives a 45-tooth gear (module 2) on an
8 mm steel shaft. The shaft runs in a printed bush and a 608 ball bearing and carries a
30 mm drum that lifts 3 kg on a cord.

```
beachmark run examples/geared_winch/main.asm.txt examples/geared_winch/loadcase.toml
```

The answer: nothing assessed is likely to fail in 50 hours. The nearest to its limit is the
motor stalling (reserve 1.9), then wear and root fatigue of the pinion teeth.

Not covered: friction between the teeth, the weight of the parts (without PartUp), the two
keys that fix the drum and gear, and pitting of plastic teeth.
