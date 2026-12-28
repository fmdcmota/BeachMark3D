# Failure checks

This is the reference for every check in `src/beachmark3d/checks`, for the loads behind them, for the ranking and for the trial of suggested changes. It gives what is calculated, what is assumed and where it should not be trusted.

## Reading the results

**Whether it works** comes first. Results of kind `works` (the motion, parts that hit, teeth, joint play, friction, the motor, a screw driven back) are not ranked. With p the share of samples in which one of them fails, leaving out those that rest on an unconfirmed default, the verdict is the first of these that fits:

| State | When |
|---|---|
| Won't | p of 50% or more; "probably" below 90% |
| Only just | some such result fails in 5% of samples or more, or at typical values |
| Can't say | something that could stop it was not checked |
| Only just | a typical reserve is below 1.3 |
| Works, by this estimate | otherwise |

A small gap (no clearance given for a joint, a part whose shape cannot be tested for hitting) does not stop "works", and the verdict names it. The search for parts that hit each other runs in the app only. On the command line a "works" or "only just" verdict says so in its first sentence. In the app, a search that failed leaves "can't say". So does a file that the design names and was not given: nothing at the missing part or its joints is ranked, and a verdict that does not work says that a part is missing. Nothing is ranked when the motion is blocked, the teeth do not mesh, the output does not move, or friction locks it in the typical case.

**Load reserve.** The reserve of a failure is the factor by which the loads could be multiplied before that failure just happens within the wanted life. Below 1 it fails. Some checks do not follow this exactly:

| Check | What the reserve really is |
|---|---|
| Overload, wear | A multiple of the load |
| Hertz checks | A multiple of the load. Pressure grows as the square root of load, so the stress ratio is squared |
| Bearing life | (life / wanted life)^(1/p), a multiple of the load |
| Fatigue | A multiple of both mean and alternating stress |
| Overheating, PV | Allowed value / value reached by the end of the wanted life (see Heat over time) |
| Drive stall | Motor effort left at that speed / effort needed there, the least of them |
| Motor start | Motor effort at standstill / effort to break away |
| Motor speed | Speed with no load / largest speed asked |
| Motor travel | Travel of the motor / travel of the motion |
| Motor overheats | Effort allowed all the time / effort asked all the time |
| Screw drives back | Friction slope / lead slope. Not a multiple of load |
| Friction jam | How many times as rough every joint may be before it locks; infinite beyond 1.5 |
| Hub split | Strength / assembly stress. The working load does not change it |
| Screw yields, if tightening alone yields it | Sy / tightening stress |
| Thread strips, if preload alone strips it | Strip load / preload |

**Life.** Every failure also gets a number of cycles. A cycle runs until every part is back where it began: one turn of the drive, or one sweep out and back. Behind gears it can be many turns of the drive (see The loads behind the checks), and the report gives the number. Wanted cycles = wanted life / period. Overload fails on the first cycle or never. Heat failures get the time from the warm-up curve below. Lives are compared in running time. The failure with the fewest cycles comes first. When two tie, the lower reserve comes first.

**Spread.** A value with a range is drawn from a lognormal on each side of its nominal value. The low and high ends are the 5th and 95th percentiles. A value with no range is exact. The default is 1000 samples plus the nominal case. Figures shown with a result are for the nominal case.

**Not assessed is never a pass.** A check with a missing input is listed as not assessed, with what it needs. It could fail before anything in the ranking.

**These results compare designs. They do not certify them.** Table values for wear and friction are very uncertain. No safety factor or code of practice is applied.

**Suggested changes.** A change is suggested only when the nominal reserve is below 1.5. It aims at 1.5 using a simple scaling rule and is then tried on the whole mechanism (see Trial of suggested changes).

**Weights.** A mass written in the design stays when a size or the material of its part is changed, unless it is written from other values that change with them. The result says so. `mass = "shape"` under `[part.<name>]` weighs the drawn shape instead, which needs the app, or the `[measured]` table that it saves.

Answers printed by others, beside what these formulas give here, are in [PROOF.md](PROOF.md).

## The working

A result in the report and in the app can be written out: what goes in and from where, each formula with its numbers, and the reserve. It uses the typical values. A figure that hides a sum or a peak over the cycle is one line "from the solver", with no formula. The formulas are worked out from the printed symbols, and a working whose last line is not the reserve to 0.5% is not shown.

Not written out yet: whether the motion is reached, whether teeth mesh, shaft fatigue, parts checked from their shape, press fits, contacts, a preloaded screw, screw fatigue and sideways load, and whether a screw is driven back.

## Numbers and reasons

For each input with a range, the whole machine is tested twice with it at the low and the high end and every other input typical, and the lowest reserve is shown, guessed results left out. It can change the answer if that reserve is on the other side of 1 from the typical one, or another failure has it. Inputs that act together are missed. A reason in `[why]`, keyed by the input, and the names in `[report]` (`project`, `author`, `date`, `revision`, `checked_by`) are text of 200 characters at most; no check reads them.

## Found by experiment

Friction and wear of a dry pair can be found at home and put into the setup as a `[[pair]]`
table (`experiments.py`). The range is 5 to 95%, as for every input, and replaces the built-in
one for every joint of that pair; the scatter between joints in the wear checks stays. A value
typed for one joint is kept there.

**Friction, by tilting.** `mu = tan(angle)`, or from the height `h` of the raised end of a strip
of length `L`, `angle = asin(h/L)`. With `n >= 3` readings of mean `m` and standard deviation
`s`, `s` not less than one step of the instrument (1 degree, or 1 mm) divided by sqrt(12):

    scatter = t s sqrt(1 + 1/n)     t: one-sided 95% Student value, n - 1 degrees of freedom
    carry   = 0.15 m                a flat strip is not a round pin (judgement)
    range   = m +- sqrt(scatter^2 + carry^2), not under 0.02

Sliding after a tap gives the running friction. Readings of the start of sliding give the factor
of friction at rest (`[drive].static_friction`, unless typed there): the ratio of the two means,
with t times their joint standard error, not under 1.

**Wear, by running one pin.** A short bush on the real pin with a weight `W` kg hung from it,
`F = 9.81 W`, run `s = pi d rpm 60 hours`. The play grows by `depth`:

    k      = depth pi d L / (4 F s)
    error  = 0.03 mm, or t times the standard error of repeated readings if that is more
    factor = 1 + sqrt((error/depth)^2 + 0.4^2)        0.4: running-in, one bush only (judgement)
    range  = k / factor .. k factor

No number is taken if `depth` is under 0.06 mm, or if PV of the test is above the material's.

## Symbols and common rules

- F force, T torque, M bending moment, SI units throughout.
- Sy yield strength, Su ultimate strength, Sf fatigue strength (amplitude at 10^6 fully reversed cycles), m Basquin slope, E modulus, ν Poisson ratio.
- Material properties and friction and wear pairs come from the table in `src/beachmark3d/data/materials.toml`. Your own `friction` and `wear_rate` replace the pair values. Without a value the check is not assessed.
- A property is drawn once per material, so two parts of one material share it. In each sample Su is never below Sy.
- **Wear rate** k is volume lost per force and sliding distance (mm3/N/m), for both surfaces together. A table value is shared by all joints with the same pair. Each joint also gets its own scatter of up to 1.5 times (5th to 95th percentile). A `wear_rate` you give has only its own range.
- **Tilting moment.** At a pin or slider of engaged length L, the radial force F and tilting moment M become two end forces, F/2 + M/L and F/2 − M/L. Several checks use F_eq = 2 × the larger end force. F_eq = F when nothing tilts.
- **Goodman and Basquin**, used by all fatigue checks:

```
amp  = |high - low| / 2
mean = max((high + low) / 2, 0)          no credit for compressive mean
allowed = min(Sf * (N / 1e6)^(-1/m), Su)  N = wanted stress cycles
reserve = 1 / (amp / allowed + mean / Su)
life    = 1e6 * (Sf * (1 - mean / Su) / amp)^m
life    = 0 if amp + mean >= Su           breaks at once
```

There is no endurance limit: the Basquin line carries on falling. This is cautious for steel. Source not read, standard textbook form.

**Stress cycles.** One cycle of a mechanism can hold several stress cycles, for instance many turns of a fast shaft. Wanted stress cycles = wanted mechanism cycles x stress cycles per mechanism cycle, and the life is divided by the same number. The swings in the history are paired off by rainflow counting. A swing over the whole range counts as one cycle. A smaller one counts as its share of the harm, (e / e_full)^m with e = amplitude / (1 - mean / Su) and m the Basquin slope. There is at least 1.

**Heat over time.** A heat check finds the final temperature rise, or PV value, and the share of it that is allowed. It climbs as `1 - exp(-3 t / 600 s)`: a time constant of 200 s, and 95% of the final rise after 600 s. The same time is used for every joint and gear. It is judgement.

```
share   = allowed / final
reserve = share / (1 - exp(-3 life / 600))     life = wanted running time, s
time to failure = -200 ln(1 - share)  s        never, if share >= 1
```

A short wanted life can end before the part is hot.

For pins, sliders, PV and plastic teeth, "final" is not the cycle mean. The friction power of each step is passed through the same 200 s time constant, in a cycle that has come to repeat, and the highest point is taken. For a cycle far shorter than 200 s that is the mean. A longer cycle heats under its load and cools between, so the peak is higher. The warm-up share is then applied to that peak, which is rough where the wanted life is not much longer than one cycle. Something already at or above its limit in the surrounding air has a reserve of 0, with or without friction.

**Runs and rests.** With `[duty] runs_for` and `rests_for` (both or neither, above zero, without a spread; a run holds at least one cycle and is no longer than `life`), the heat and PV checks take runs of `runs_for` with `rests_for` between. `life` stays running time, so nothing about wear or fatigue changes, and fatigue from starting and stopping is not counted. Cooling is given the same time constant as warming (judgement). With `on`, `off`, the time constant `tau`, and `share` = allowed / final:

```
f       = (1 - exp(-on/tau)) / (1 - exp(-(on+off)/tau))      highest point, as a share of final
reserve = share / (f (1 - exp(-n_all (on+off)/tau)))          n_all = life / on
fails if share < f:
  n    = ceil(-tau/(on+off) ln(1 - share/f))                  the run in which it gets there
  x0   = (1 - exp(-on/tau)) exp(-off/tau) (1 - exp(-(n-1)(on+off)/tau)) / (1 - exp(-(on+off)/tau))
  time = (n-1) on - tau ln((1 - share) / (1 - x0))            running time
```

For motor heat, tau is `warm_up`, the reserve is r / sqrt(f) and share is r^2. Where holding at an end is the larger demand, f is left out: the motor holds the load while it rests, so resting does not cool it. A result that would turn the other way with half or twice the time constant says that it rests on how fast the joint cools.

## All checks

"Id" is how the result is named. "Inputs" are what you must give, in addition to the materials named. Sizes that have defaults are not listed here.

| Id | Failure | Applies to | Kind | Inputs that must be given |
|---|---|---|---|---|
| `<joint>.bush_pressure` | bush is crushed by the pin, or the pin by the bush | `plain_pin` | overload | d, length, bush |
| `<joint>.pin_shear` | pin shears | `plain_pin` | overload | d, length, pin |
| `<joint>.pin_bending` | pin bends | `plain_pin` | overload | d, length, pin |
| `<joint>.pin_fatigue` | pin cracks from repeated bending | `plain_pin` | fatigue | d, length, pin |
| `<joint>.bush_wear` | bush wears past its limit | `plain_pin` | wear | d, length, pin, bush |
| `<joint>.pin_wear` | pin wears past its limit | `plain_pin` | wear | d, length, pin, bush |
| (never calculated) | faces that take the thrust | `plain_pin` | reported only | none can help |
| `<joint>.overheating` | bearing surface overheats | `plain_pin`, `slider` | heat | sizes, both materials |
| `<joint>.pv` | bush is past its pressure x speed rating | `plain_pin` | heat | d, length, bush with a PV limit |
| `<joint>.slider_pressure` | slider face is crushed | `slider` | overload | width, length, runner, rail |
| `<joint>.slider_wear` | slider wears past its limit | `slider` | wear | width, length, runner, rail |
| `<joint>.bearing_life` | bearing raceway pits | `rolling_bearing` | fatigue | C, and C0 for ball bearings |
| `<joint>.bearing_static` | bearing is dented by the peak load | `rolling_bearing` | overload | C0 |
| `<joint>.thread_pressure` | nut thread crushes | `power_screw` | overload | d, lead, length, nut |
| `<joint>.thread_wear` | nut thread wears out | `power_screw` | wear | d, lead, length, screw, nut |
| `<joint>.screw_buckling` | screw buckles | `power_screw` | overload | d, lead, free_length, screw |
| `<joint>.screw_core` | screw yields in its core | `power_screw` | overload | d, lead, screw, nut |
| `<joint>.drives_back` | screw is driven back by the load | `power_screw` with `must_hold = "yes"`; without the key, a thread that does not hold is only said, after the verdict | function | d, lead, screw, nut |
| `<joint>.screw_overload` | screw yields | `screw` | overload | d, screw |
| `<joint>.thread_strip` | thread strips | `screw` | overload | d, length, nut |
| `<joint>.screw_fatigue` | screw cracks in the thread | `screw` | fatigue | d, preload, screw |
| (never calculated) | screw works loose; screw bending | `screw` | reported only | none can help |
| (never calculated) | screws crack from repeated sideways load | `screw` | reported only | preload, then none can help |
| `<joint>.press_slip` | press fit slips | `press_fit` | function | d, hub_od, interference, length, shaft, hub |
| `<joint>.hub_split` | hub splits | `press_fit` | overload | d, hub_od, interference, shaft, hub |
| `<joint>.shaft_yield` | shaft yields under the fit | `press_fit` | overload | d, hub_od, interference, shaft, hub |
| `<mesh>.a_tooth_bending`, `b_tooth_bending` | tooth breaks off or bends | gear | overload | gear sizes, a, b |
| `<mesh>.a_tooth_fatigue`, `b_tooth_fatigue` | tooth cracks at the root | gear | fatigue | gear sizes, a, b |
| `<mesh>.a_tooth_surface`, `b_tooth_surface` | tooth face dents | metal gear | overload | gear sizes, a, b |
| `<mesh>.a_tooth_wear`, `b_tooth_wear` | teeth wear thin | plastic or bronze gear | wear | gear sizes, a, b |
| `<mesh>.a_tooth_overheating`, `b_tooth_overheating` | teeth overheat | plastic gear | heat | gear sizes, a, b |
| `<name>.surface_yield` | contact surface yields | cam contact | overload | force, r1, r2, width, a, b |
| `<name>.pressure` | plastic surface is crushed | cam contact with a plastic | overload | force, r1, r2, width, a, b |
| (never calculated) | contact fatigue (pitting) | cam contact | reported only | none can help |
| `<part>.yield` | part yields | `link`, `shaft`, `shape` | overload | from, to, section, material |
| `<part>.fatigue` | part cracks from fatigue | `link`, `shaft`, `shape` | fatigue | from, to, section, material |
| `<part>.buckling` | link buckles | `link` or `shape` in compression | overload | from, to, section, material |
| `<part>.eye` | an eye of the link tears | `link`, `shape` | overload | eye_width, edge, thickness, pin d |
| `<part>.eye_fatigue` | an eye of the link cracks | `link`, `shape` | fatigue | eye_width, edge, thickness, pin d |
| `<mesh>.mesh` | teeth do not mesh | gear | works | teeth, module, pressure angle |
| `<joint>.fit` | too tight to move | `plain_pin`, `slider` | works | clearance, unless drawn |
| `drive.stall` | motor stalls | drive | function | motor_torque or motor_force |
| `drive.jam` | friction locks the mechanism | drive | function | none |
| `drive.speed` | motor too slow to follow | drive | function | motor_speed |
| `drive.travel` | motor cannot turn that far | drive | function | motor_travel |
| `drive.gearbox` | motor's gearbox is overloaded | drive | function | gearbox_steady or gearbox_peak (turning joints) |
| `drive.start` | motor cannot start it, or friction at rest locks it | drive | function | motor_torque or motor_force |
| `drive.heat` | motor overheats | drive | heat | motor_torque and motor_speed, or a servo (turning joints) |

"Gear sizes" are teeth_a, teeth_b, module, pressure_angle and face_width. Teeth, module and pressure angle can come from the design.

## Does it work? (`motion.range`, `motion.output`)

These results (kind `works`) say whether the machine works at all. They are not ranked with the failures. A reserve below 1 means it does not; a pass has no limit. The motion alone decides them, so all samples agree.

**Can it make its motion?** (`motion.range`). The drive is followed from where the design is drawn to both ends of the sweep, or one turn of the slowest shaft each way for a drive that goes on and on. If the parts stop fitting together, the reserve is the travel reached over the travel asked (720 deg for one turn each way). Under 5% reached, it fits only as drawn. The reserve is 0 if a joint passes its limit, or if a sweep ends on a dead point. A dead point in mid travel or with a turning drive is not assessed: only the machine's own speed carries it through. No bigger motor is suggested for a dead point.

**Play.** A loop that does not close as if rigid is tried again with the play given at its joints. A closing joint may be left apart by up to the sum of half the clearance of each pin and slide round its loop. If that carries the drive all the way, the verdict says that the parts do not quite fit and how much of the play they take up; the reserve is the play over the play taken. The loads are those of the nearest fit, and no force from squeezing the play out is added. With no clearance given, the parts are rigid.

**Does the output move?** (`motion.output`). `[output] joint` names the turning or sliding joint the machine is for, and `travel` (optional) how far it should move. The reserve is 0 if nothing drives the joint: some motion left free by the drive turns or slides it at some step. Otherwise it is the largest less the smallest position over one cycle, divided by `travel`; from 0.98 up it passes. Without `travel`, only no movement at all fails. Without `[output]`, it passes if every joint moves with the drive and no part is left free, and says that no output is named; otherwise it is not assessed. A part on ball joints that can only spin about the line through them does not count as free. A part with a load that nothing drives or holds fails. Where gear teeth have no `[gear]` table, that is not assessed instead.

A design that does not fit together even as drawn is still an error.

**No loads.** If the parts do not fit together all the way, the output is not driven, or a loaded part is held by nothing, no load can be worked out. Nothing is ranked and no other check is run. The report and the app still get the motion as far as it goes.

## If it jams

A what-if beside the test, never part of the verdict. The largest load that works against the
motion on the output stands for the obstacle; with none there, 1 N (or 1 N m) is put against the
motion. At each step the loads are solved with that load as given (F) and doubled, at typical
values, with the machine moved a thousandth as fast so that no inertia is left. The motor's effort
goes straight with the force, e = a + bF, so it reaches the stall torque T at F = (T - a)/b. That
force is put back at each step and solved again, and the overload checks and the gearbox are run on
those loads. Without friction a slider crank gives F = T / (r sin q (1 + r cos q / sqrt(l^2 - r^2
sin^2 q))) (virtual work), which the tests compare with.

Limits: above 20 times the given load, as near the end of a stroke, only "more than" that force is
said, the checks are run at it, and a reserve above 1 is then an upper figure, not a pass: nothing
is said to be unbroken. With no load given, the limit is 20 times the middle force of the cycle. Friction is tried at its typical and its low value, and
the worse is shown. Pushing only: a blow at speed, a jam anywhere but at the output, current limits,
the flex of the frame and backlash are not counted, and nor are wear, heat or cracking. A servo is
taken at its stall torque.

## It broke

A what-if beside the test. The test is run on 1,000 samples (seed 1) and the failures at the joint,
gear pair or part named are looked at, of the kind that fits how it failed. "Seen coming" counts the
samples that fail within 1.5 times the hours given, and those that fail before them; an overload
happens at once or never. Then each input alone, at typical values, is made larger or smaller until
the reserve at those hours is 1 (regula falsi on the logarithm of the factor, up to 30 times either
way). Sizes are not asked about, as the drawing gives them. For wear the answer must agree with the
ratio of the lives, as Archard depth goes straight with the rate, and the tests compare the two.
"Take the wear rate from this break" sets rate = rate now x typical life / hours, no narrower than
0.75 to 1.33 of it.

Limits: nothing is ranked by likelihood, and one break puts all of the blame on whichever one input
is taken over. Print layers that did not bond, knocks, heat or damp around it and wrong parts are
listed as not looked at, with whatever the test could not assess there.

## Play at the output

With the drive held, each pin and slide is moved by its play in each direction across it, and the
movement of the output is read from the constraint rows of the mechanism (the pseudo-inverse of the
Jacobian at each step). A slide either shifts across by its play or tips by play / length each way,
so by twice that from side to side, whichever moves the output more. Roll about the slide's own
axis is not counted. Play = drawn or given clearance less what printing usually takes off (see
"Can it turn or slide freely?"), plus the depth worn after the hours given (the Archard depths of the
wear checks, added once). The worst case adds the joints; the likely figure is the root of the sum
of their squares. For a slider crank with one loose pin the ram's play is c / cos(f), where
sin(f) = r sin(a) / l, which the tests compare with.

Limits: play is taken as small against the parts, so nothing is said near a dead point. Gear
backlash, the play of nuts and of rolling bearings and the flex of the parts are not counted; where
one of these or a clearance is missing the figure is "at least". A load that turns round can wear a
hole on both sides.

## A weight that was not given

A part that moves and has no mass, or a mass and no centre, is weighed from its drawn shape and material, on a grid of 40 cells each way, and the loads are found once more with it. If what the motor must give, holding, running or starting, then differs by more than a tenth and by more than 5% of the motor's torque or force, or the parts lock where they did not (all judgement), the verdict is that it can't say, and says what to give. So it is where the design gives no size or material to weigh the part by. The weight worked out is never used in the results.

## Smallest gap while moving

Not a failure check: a figure to read. For each two parts that are not joined, not fixed together and not in mesh, and that move against each other, the smallest distance between their drawn facets over one cycle. The distance between two triangles is the least of the distances between their sides and from each corner to the other triangle, and 0 where one passes through the other (C. Ericson, [Real-Time Collision Detection](https://realtimecollisiondetection.net/), 2005, 5.1.5 and 5.1.9). Between two looks neither part moves further than they are clear of the smallest so far, so that no nearer place is stepped over by more than 0.05 mm.

Limits: round faces are drawn with flat facets, so that a gap between round faces differs from the drawn size by what the facets stand off it. Gaps beyond 25 mm are not looked for. Joined parts are left out, though one may pass close to the other away from the joint. Parts that touch or run into each other are named and not counted. Nothing bends, and no joint has play.

## Motors and servos (`[drive]`)

All of these are optional. A drive is taken to be a **servo** if it has `motor_travel`, a speed written as a time for 60 degrees, or "servo" in the name of its joint or part.

| Key | What it is | If left out |
|---|---|---|
| `motor_torque` or `motor_force` | Stall torque or force; `kg*cm` and `oz*in` are read as weights on an arm | Stall not assessed |
| `motor_speed` | Speed with no load, `"300 rpm"` or `"0.16 s/60 deg"`, spread ±10% | Same torque taken at every speed, which flatters the motor; listed as not checked: whether the motor is fast enough, and, unless it is a servo, whether it overheats |
| `at` | Where on the part a sliding drive pushes: a frame name or `[x, y, z]` | On the joint's axis, listed as assumed |
| `motor_travel` | How far a servo can turn or push | Not checked; for a servo or a linear actuator, listed as not checked: how far it reaches |
| `static_friction` | Friction at rest over friction in motion | 1.25 (1.0 to 1.6) |
| `continuous_share` | Share of the stall torque allowed all the time | 0.25 (0.2 to 0.3): Pololu advises keeping a steady load around 25% of stall torque or less (https://www.pololu.com/product/3255/faqs), Robotis a fifth or less for its XL-320 (https://emanual.robotis.com/docs/en/dxl/x/xl320/) |
| `gearbox_steady`, `gearbox_peak` | What the motor's gearbox takes all the time, and for a moment | not checked |
| `warm_up` | Time constant with which the motor warms | 5 min (1 to 20 min) |

**What was not given.** Where the motor's speed, or the stroke or travel of a servo or actuator, is missing, a verdict that says it works says in its first sentence that this was taken for granted. A linear actuator's heating is not worked out at all.

**Torque and speed.** Torque falls in a straight line, `T = T_stall (1 - w / w_no_load)`, and is compared with the need at each step at the speed there. Where the motor holds a load back, it is taken to have its stall torque. Steps faster than `w_no_load` are left to the speed check. A real servo under a heavy load slows down; the motion here does not.

**Starting.** The loads are solved again where the motion sets off (the start, and the far end of a sweep), barely moving, with every friction coefficient times `static_friction`. A drive that turns on and on may have stopped anywhere, so it is started from every step of the cycle and the worst is reported; that result always counts as a guess. To save time, the nominal case and 64 samples pick the worst steps, and the other samples are solved at those (judgement). Where the motor could start from no step at all, not knowing where it stopped does not matter. While `static_friction` is the default, this result is marked as resting on a guess, and alone never says that it will not move; where friction at rest locks it at the typical value, the verdict says that it may not move, and that friction at rest is assumed.

**Locking.** Every friction coefficient in the loads is multiplied by 1.5; if the mechanism then locks at any step or end of a sweep, the factor at which it first does is found by halving, to 1%. The reserve is that factor, divided in each sample by how rough the joint with most friction in the effort is against its nominal value, and kept on the side of 1 that the sample itself shows. A lock beyond 1.5 is not reported (the 1.5 is judgement). It is not assessed where a joint that moves under load has no friction value. The exception is a driven turning joint with no `[joint]` table: that is taken to be the motor's own bearing, which the rated torque allows for, and the results say so. For a driven slider, a push more than L/(2 mu) beside it locks it at any force, so a sliding drive without `at` cannot be passed: it is a gap that says so, unless that distance is 10 times the length of the slide or more (judgement). A slider whose load is more than half from tilting (judgement) is offered a guide 1.5 / factor times as long, or a push within L/(3 mu).

**Travel.** The motor is taken to be fitted so that its travel begins at one end of the sweep. A drive that turns on and on fails any travel.

**Where it gives out before the wanted life** at the typical values, the first sentence of the verdict says that it works but not for long.

**Too slow.** Where the speed takes more than half of the motor's torque where it falls short, the verdict says the motor is too slow, and offers a longer time or a faster motor, not a stronger one.

**Overheating.** The effort asked all the time is the larger of the mean over the cycle and the torque to stand still at an end of a sweep, averaged over both ways of coming to rest so that friction cancels. It assumes the motor stays powered there. The time to fail is `-warm_up ln(1 - reserve^2)`, from a cold start. This is a rough guide: heating really goes with the mean of the torque squared, so a peaky load is flattered, and only the maker's continuous torque is reliable.

**Gearbox.** The reserve is the lesser of `gearbox_steady` over mean torque of the cycle, and `gearbox_peak` over the largest torque while running. Friction at rest is not counted, and neither is a shock. Without either limit, nothing is said.

**Choosing a motor.** The app has a table of real motors and servos (`data/motors.toml`), each figure read on its maker's page, or for FEETECH on Pololu's, who sells them; the page and the date are kept with it, and a figure the page does not give is left out. Every one is put on the machine in turn: the motion and the loads are found once, and only the motor checks are run again, at typical values. Those where everything known has a reserve of 1.3 or more come first, the smallest stall torque first; then those with less to spare; then those where something cannot be said; then those that fail. A choice writes the motor's values into `[drive]`, with `motor` and `motor_source`, and typing over one of them drops the name. A servo of the ordinary kind cannot turn on and on; a gear motor in a sweep needs switches or an encoder, which the table does not ask about. Stall torques are mostly the maker's own reckoning, not a promise of what the motor gives in use.

**What takes the effort.** The stall and start results split the effort at its peak into weight, inertia, each load, the friction at each joint and between each pair of teeth. The parts add up to it; a negative one helps the motor. When a motor is short of torque (reserve below 1.5), the joint or mesh whose friction takes most of it is named, with its share, if that is a tenth or more. From half upwards that fix comes before a bigger motor (both shares are judgement).

## Eyes and thrust faces of an imported part

For a part that is checked from its shape, `eye_width`, `edge` and `thickness` are measured on its triangles and can be typed over. Rays run from the axis of the hole: across the line to the other joint and 30 degrees either way on both sides, and away from that joint and 30 degrees either way. Beside the hole and beyond it, the least material on any ray is taken, and the thickness is the least along the axis within both. `eye_width` is the hole and twice the lesser side. In the eye checks d in (w - d) t is the diameter of the drawn hole, or the pin and its clearance where no hole is drawn; never the pin alone. The eye checks then run as for a link (lug formulas: https://mechanicalc.com/reference/lug-analysis). An eye is not measured where there is no hole on the joint's axis, the hole is over 1 mm larger than the pin, a side of the hole is open, or the mesh is not closed. Slots and slit clamping eyes are not treated, and an eye that is thinner between two rays is not seen.

A thrust face is a ring where a pin's head or collar ends level with the face round the other part's hole. Its outside is the smaller of the head and the least reach of that face, looked at every 45 degrees.

## Infill and print direction

`infill`, `walls` and `line_width` under `[part.<name>]` of a printed part make its section a shell of thickness `walls x line_width` (left out: 2 walls of 0.4 mm) all round a core that counts as the share `infill x infill_share_counted` of solid. The last is an assumption, 0.5, sampled from 0 to 1. For a box of width w, thickness t and wall s, with wi = w - 2s, ti = t - 2s and c the core's share: area = w t - (1-c) wi ti, and second moment = (w t^3 - (1-c) wi ti^3)/12 (hollow sections, https://mechanicalc.com/reference/cross-sections). Round sections are the same with diameters d and d - 2s. Transverse shear is VQ/(Ib) at the neutral axis; torsion is raised by the ratio of polar second moments, which is rough. Buckling takes the reduced area and radius of gyration, and each ligament of an eye is a box. A part checked from its shape is treated so only where every cut is near a solid rectangle, and is otherwise not assessed. A weight worked out from the drawn shape has the voids taken off with the full infill share; a weight that was given is left as it is. Top and bottom layers are taken as thick as the walls, and the direction of printing does not move them. The bond of infill to walls, local crushing round pins and other stress peaks are not checked.

**Which way up to print.** Each printed link, shaft or shape-checked part is checked three times on the same loads with `layers` set to x, y and z, and the report gives the median of its lowest reserve for each. Only the strength across the layers (`layer_ratio`) differs: supports, warping and finish are not judged.

## Plain pin (`type = "plain_pin"`)

Sizes: d pin diameter, L `length` of bush bearing on the pin. Roles: `pin`, `bush`. Options: `support` = `single` or `double`, `pin_fixed_to` = `parent` or `child`, `lubrication`.

**Friction of a thrust along a pin.** A thrust F along the pin adds mu F r to its friction torque. r is that of the face it rubs on, under even pressure: 2/3 (R^3 - r0^3)/(R^2 - r0^2) for a ring from r0 to R. The face is `thrust_od` with `thrust_id` (the pin's diameter if left out). Without them, it is the drawn face where round walls of the two parts end level (within 0.6 mm), if that acts further out than the pin, or where the other part rests on the whole end of the pin with no bore (then r is 2/3 of its radius); else r is the pin's radius. The report says which was taken.

If `support` is not given the pin is taken as held at one end. If `pin_fixed_to` is not given the child part holds the pin and the parent part is the bush.

The checks use pin and bush loads from the solver. They treat the bush length as the whole bearing length. They ignore the clearance in the contact shape.

### Bush pressure

```
p = F / (d L) + 6 M / (d L^2)      largest value over the cycle
reserve = p_allow / p
p_allow = the lowest of pressure_limit and Sy, of the bush and of the pin
```

Both faces carry the same pressure, so the weaker surface sets the limit. If that is the pin, the failure is named "pin is crushed by the bush".

This is the projected pressure at the edge, with a straight-line pressure along the pin. It is not the peak of the pressure round the bore. A cosine distribution gives 4/π = 1.27 times p, and more with clearance. The wear check does use the cosine peak.

Source: projected pressure F/(dL), https://mechanicalc.com/theory/lug-analysis . The straight-line moment term is source not read, standard textbook form.

### Pin shear

```
V = F_eq          held at one end
V = F_eq / 2      held at both ends
tau = 4 V / (3 A),   A = π d^2 / 4
reserve = 0.577 Sy / tau
```

Source: https://mechanicalc.com/reference/beam-analysis . The 0.577 (von Mises) is source not read, standard textbook form. A printed pin is weaker across its layers. That is not applied.

### Pin bending

```
M = F_eq * (L/2 + gap)                 held at one end
M = F_eq / 2 * (side/2 + gap + L/4)    held at both ends
sigma = 32 M / (π d^3)
reserve = Sy / sigma
```

gap is between the bush and the support. side is the thickness of each support.

| Assumed value | Default | Range |
|---|---|---|
| `gap` | the `clearance` if given, otherwise 0.2 mm | exact |
| `side` (both ends held only) | half the bush length | exact |

The formula for two supports takes the load on each support as uniform. The source below takes it as triangular, with side/3 in place of side/2. The value here is higher, by about 20% when side = L/2 and gap = 0.

Source: https://rcet.org.in/uploads/academics/rohini_66824744342.pdf . No stress concentration, shear or layer strength is included.

### Pin fatigue

```
stress at 36 points round the pin = 32 (F . n) arm / (π d^3)
```

arm is M / F_eq from the bending check. F is taken in the frame of the part holding the pin. Each point gets the Goodman rule above with its own highest and lowest stress. Stress cycles are counted at each point, and are at least the turns of the joint per cycle, from the mean turning speed.

It leaves out stress concentrations (grooves, shoulders, circlips), surface finish, size effect, fretting and shear. Sf is used as given in the table. So it is optimistic for a notched or rough pin.

Source: source not read, standard textbook form.

### Thrust on a pin

Reported as not assessed when the largest force along the pin in the nominal case is more than 0.1 N and more than 5% of the largest radial force. The pressure, wear and heat on the faces that take it are not worked out.

### Rubbing speed

On a joint that only turns, v = |turning speed| d / 2. A plain pin may also sit on a joint that slides:

```
round ram (cylindrical)   v = sqrt( (turning speed * d/2)^2 + sliding speed^2 )
pin in a slot (pin_slot)  v = |sliding speed +/- turning speed * d/2|
```

In a slot the pin touches one wall, and the sign depends on which. Only the force across the slot presses on the wall. Friction mu N acts against the rubbing. On a round ram it takes a moment mu N r (w r)/v about the axis and a force mu N s/v along it, where w is the turning speed, r = d/2 and s the sliding speed. In a slot the solver takes the friction to oppose only the faster of turning and sliding at each step, and says so in a note; the checks use the full rubbing speed. Wear, overheating and PV all use v.

### Bush wear and pin wear

```
p(angle) = 4 F_eq / (π d L) * cos(angle - load direction),   over the loaded half
sliding speed v = the rubbing speed (below)
depth per cycle = k * max over the surface of sum( p * v * dt )
cycles = wear_limit / depth
```

The load direction is taken in the axes of the worn part, so a load that stays put on it wears one spot.

| Assumed value | Default | Range |
|---|---|---|
| `wear_limit` | 0.1 d | 0.05 d to 0.15 d |

The bush and the pin are each checked with all the wear of the pair put on that one. The exception: if one is a polymer and the other is not, only the polymer is checked. One `wear_limit` serves both. Running-in, debris, temperature and lubricant loss are left out. k is nearly constant only in steady wear, and table values can be wrong by ten times. With clearance the contact arc is narrower and the peak higher than this.

Source: Archard, https://en.wikipedia.org/wiki/Archard_equation ; wear rate scatter, https://www.igus.co.uk/plain-bearing/wiki/wear-resistance . The 4F/(πdL) peak follows from integrating the cosine distribution.

### Overheating

```
power = mu / sqrt(1 + (mu c)^2) * (|F_end1| + |F_end2|) * v, at each step
c     = the share of v that goes round the pin: 1 on a joint that only turns, 0 in a slot

bush path:  R_bush = ln 3 / (2 π k_bush L) + 1 / (h A_bush)
            A_bush = 3 π d L + 4 π d^2       plastic pin
            A_bush = 3 π d L + 2 π d^2       metal pin
pin path:   R_pin  = ln 3 / (2 π k_holder H) + 1 / (h A_pin)         metal pin only
            A_pin  = 3 π d H + 2 π d^2
H = side, or 2 side if held at both ends

R = R_bush                                   plastic pin
R = 1 / (1/R_bush + 1/R_pin)                 metal pin, two parallel paths
final rise = peak of the power over a repeating cycle (see Heat over time) * R
allowed    = lowest max_temp of bush and pin - ambient
```

The reserve and the time follow from Heat over time.

Each path is conduction through a wall from diameter d to 3d, then convection from the outside of that housing. k_bush is the `conductivity` of the bush. k_holder is that of the material of the part holding the pin; if it is not known, the bush's is used and a note says so. A surface with no `max_temp` is left out of the lowest.

| Assumed value | Default | Range |
|---|---|---|
| `h` | 10 W/m2/K | 5 to 25 |
| `side` (metal pins) | half the bush length | exact |
| `[duty] ambient` | 25 degC | 15 to 35 |

The drop along the pin and heat carried on into the other parts are ignored. No heat is taken to leave through a plastic pin. An enclosed joint runs hotter. Flash temperature at the contact is not included.

The suggestion is a longer bush, up to five times the present length, found by bisection. If that is not enough it says to use a material that conducts better, or grease.

Source: source not read, standard textbook form. The housing shape is judgement.

### PV

```
PV = (|F_end1| + |F_end2|) * v / (d L) at each step, peak over a repeating cycle
allowed = pv_limit of the bush,  final = PV           see Heat over time
```

So the reserve is pv_limit / PV, divided by the share of warm-up reached by the end of the wanted life. A bush over its limit fails after `-200 ln(1 - pv_limit / PV)` seconds.

Without a `pv_limit` for the bush material this is reported as not assessed. It is a heating average, so it does not replace separate limits on peak pressure and speed. If the peak rubbing speed of the nominal case is above the bush material's `speed_limit`, a note says so. It does not change the reserve.

Source: source not read, standard textbook form. The limits are material data, and several in the table are judgement.

## Slider (`type = "slider"`)

Sizes: w `width` of the sliding faces, L `length` guided. Roles: `runner` (taken as the short child part) and `rail`. The same w is used for both pairs of faces. A twisting moment T about the slide direction, which only a sliding joint that cannot turn carries, presses on faces w apart: 2|T|/w is added to the normal force before friction, on top of the side load (the upper bound, as which faces carry the side load is not known). It is in the friction, not in the pressure or wear of the faces.

**A guide without a length or a width.** Without L a tilting load adds no friction, and without w a twist adds none. The motion is then solved with sizes from 1 mm to 1 m, halving, to find the size under which friction locks it and the size under which the motor's force or torque no longer covers it (friction as when moving). If there is one, whether it works is not assessed, and the size to give and both figures are said. A width is only asked for where 2|T|/w would add more than 0.1 of the side load (judgement) with w taken as L, or 20 mm. A slider in a slot (`pin_slot`) slides along the slot. If its joint also turns, the rubbing from turning is not counted and a note says so.

### Slider pressure

```
p = F / (w L) + 6 M / (w L^2)      for each of the two face directions
reserve = the lowest of pressure_limit and Sy, of the runner and of the rail, divided by the largest p
```

Source: source not read, standard textbook form.

### Slider wear

```
on each of the four faces, p = 2 * (end force pressing that face, larger of the two ends) / (w L)
depth per cycle = k * sum( p * |sliding speed| * dt ),   worst face
cycles = wear_limit / depth
```

| Assumed value | Default | Range |
|---|---|---|
| `wear_limit` | 0.2 mm | 0.1 to 0.4 mm |

Only the runner is checked for wear. Rail wear is not. With a pure moment this pressure is one third of the straight-line edge pressure of the check above, so treat wear under large moments with care.

Source: Archard, https://en.wikipedia.org/wiki/Archard_equation .

### Slider overheating

```
power = mu * (|F_end1| + |F_end2|) * |sliding speed|, at each step
R     = 1 / (12 k_runner L) + 1 / (h A),   A = 8 w L + 6 w^2
final rise = peak of the power over a repeating cycle (see Heat over time) * R
allowed    = lowest max_temp of runner and rail - ambient
```

The runner is taken as a square sleeve of side 2w round a rail of side w. Its wall is w/2 thick and its mid-line is 6w round, which gives 1/(12 k L). A is its four outer faces and two ends. The reserve and time follow from Heat over time. The defaults for `h` and ambient are as for a pin. The suggestion is a longer runner, found as for a pin. Source not read, standard textbook form. The shape is judgement.

## Rolling bearing (`type = "rolling_bearing"`)

Sizes: C dynamic rating, C0 static rating, `f0`, d bore (used only for friction). Option `element` = `ball` or `roller`. Without it a ball bearing is assumed. A roller bearing is taken as cylindrical: any axial load above 1% of the radial load makes it not assessed. Tilting moments are ignored.

The solver takes bearing friction as 0.002 (range 0.0015 to 0.003) unless you give `friction`.

### Bearing life

```
ball:   P = Fr                  if Fa <= e Fr
        P = 0.56 Fr + Y Fa      otherwise      e, Y from the table against f0 Fa / C0
        p = 3
roller: P = Fr,  p = 10/3
P_m = (mean over revolutions of P^p)^(1/p)
L10 = (C / P_m)^p million revolutions
life = L10 * (ln(1/(1-u)) / ln(1/0.9))^(1/1.5)      u random, 0.5 for the nominal case
reserve = (life / wanted)^(1/p)
```

| f0 Fa/C0 | 0.172 | 0.345 | 0.689 | 1.03 | 1.38 | 2.07 | 3.45 | 5.17 | 6.89 |
|---|---|---|---|---|---|---|---|---|---|
| e | 0.19 | 0.22 | 0.26 | 0.28 | 0.30 | 0.34 | 0.38 | 0.42 | 0.44 |
| Y | 2.30 | 1.99 | 1.71 | 1.55 | 1.45 | 1.31 | 1.15 | 1.04 | 1.00 |

Values between are interpolated. Values outside are held at the end.

| Assumed value | Default | Range |
|---|---|---|
| `f0` | 14 | 13 to 15 |

**Nominal life is the median, not L10.** The median is 3.5 times L10, so a bearing whose L10 equals the wanted life has a nominal reserve of 1.52 (ball). The L10 figure is shown with the result.

A bearing that never turns gets no life check. One that swings less than 30 degrees gets a warning: it is likely to fret, which this does not cover. A load below 0.01 C gets a skidding warning; this is a rough rule, not the maker's minimum load formula. Clean, greased, aligned steel bearings are assumed. No allowance for lubricant, contamination, temperature, plastic or printed bearings.

Source: https://www.nsk.com/tools-resources/abc-bearings/dynamic-load-ratings-and-fatigue-life/ ; e, X, Y from the SKF catalogue, https://www.pkl.hr/download/lezajevi/6000_EN_01_DGBB.pdf . The Weibull slope 1.5 is source not read, standard textbook form. ISO 281 itself was not read.

### Bearing static load

```
ball:   P0 = max(0.6 Fr + 0.5 Fa, Fr)
roller: P0 = Fr
reserve = C0 / peak P0
```

Reserve 1 means a static safety factor of 1. Higher factors are often wanted for shock or quiet running.

Source: SKF catalogue, as above; see also https://coolenbearings.com/tech/rolling-bearings/bearing-size/bearing-size-selection-based-static-load . ISO 76 itself was not read.

## Power screw (`type = "power_screw"`)

Sizes: d outside diameter, `lead` travel per turn, `pitch`, `length` of nut engagement, `free_length`, `end_factor`. Roles: `screw`, `nut`. Option `must_hold`. Mean diameter dm = d − pitch/2, core diameter d − 1.226869 pitch. `lead` may come from the design (a `pitch` on the joint, or the `follows` that ties the nut's travel to the turn), and then both the solver and the checks use it. A `lead` in the load case that differs by more than 1% from the design's is an input error.

| Assumed value | Default | Range |
|---|---|---|
| `pitch` | equal to the lead (single start), only for a lead of at most 0.3 d | exact |

A single-start trapezoidal thread has a pitch of about 0.25 d at most, so a longer lead (such as 8 mm on a T8 screw) has several starts and the pitch cannot be guessed. Without `<joint>.pitch` the screw checks are then not assessed, and the solver leaves out the thread friction and says so in a note. The motor needs more than was found, so the stall check is not assessed either. A given pitch that leaves no core (1.226869 pitch ≥ d), or is longer than the lead, is an input error.

Put the power screw on the joint that turns, or on the sliding joint of the nut. Both give the same answers. On a sliding joint the turns are worked out from the travel and the lead. A screw on a joint that only turns, with no sliding joint tied to it by `follows`, has no known axial force, and its checks are not assessed.

**Thread force.** It acts on the screw's axis, so a screw beside its guide tilts the nut. The force F is that in the thread itself: the force of the constraint that ties the nut's travel to the turn (`thread_force` in the solver's result), for each nut. It is not the sliding joint's Fz, which also holds the guide friction and, if the drive is on that joint, the actuator. So guide friction adds to the thread load, and a nut moved by an actuator leaves the thread nearly unloaded. Without such a constraint, the drive on the joint stands for the screw, and failing that Fz is taken.

**Several nuts.** Every sliding joint tied to the screw's turn that travels along the screw's axis, or with the `lead` that was typed, is a nut on it (a self-centring vice has two; a rack on the same shaft is not one), each with friction from its own force and lead. A nut joint that has a power screw of its own is worked out there and not counted again. Nut pressure, nut wear and drives back are those of the worst nut. A slide that follows a nut along the same axis is a nut too, with that lead times the ratio, and the result says so: were the two tied by a bar instead, the first nut would carry both loads. A `lead` typed for a power screw on a nut's own joint is that nut's. On the turning joint of a screw with two leads it is one of them, and the design gives the other.

For buckling and the core, where the screw is held along its axis is not known. A length of screw then carries at most all the nut forces that point one way, F = max(sum of those one way, sum of those the other way): between two equal and opposite nuts the screw carries one nut's force, and beyond them none or that. The nut forces are all added if their joint axes cannot be compared. The torque is the sum of the raising torques of all nuts, which the length between the drive and the first nut carries.

**The thrust on the screw.** A nut is a sliding joint tied to a turning one, with its travel along the axis of the turn. Its force acts between the nut and the screw, so the bearing that holds the screw takes it. The bearing is the joint that turns the screw, or a `revolute` joint beside it. With the power screw itself on the turning joint there is no place to describe that bearing, and the report lists it as not assessed. It does the same where no `revolute` joint is seen to hold the screw.

The screw body is checked for buckling and for yield of its core. Its thread is not checked.

### Nut thread pressure

```
p = 2 F / (π dm L)          half the pitch is bearing on each turn
reserve = limit / p
```

limit is `pressure_limit` of the nut if it has one, otherwise Sy. All turns are taken to share the load evenly. The first turn carries much more. Source not read, standard textbook form.

### Nut thread wear

```
work = sum( |F| * angle turned in the step ) * dm / 2 / cos(helix angle)
depth per cycle = k * work / (π dm L / 2)
cycles = wear_limit / depth
```

| Assumed value | Default | Range |
|---|---|---|
| `wear_limit` | pitch / 8 (a quarter of the tooth) | pitch / 16 to pitch / 4 |

All wear is put on the nut. Table wear rates can be wrong tenfold. Heat is not checked. Source: Archard, https://en.wikipedia.org/wiki/Archard_equation .

### Screw buckling

```
core = d - 1.226869 pitch
slenderness s = K Lf / (core / 4)
λ = s / (π sqrt(E / Sy)),  Φ = (1 + α (λ - 0.2) + λ^2) / 2
sigma = Sy min(1, 1 / (Φ + sqrt(Φ^2 - λ^2)))
reserve = sigma * π core^2 / 4 / peak F
```

| Assumed value | Default | Range |
|---|---|---|
| `end_factor` K | 1.0 (both ends pinned) | exact |
| `imperfection` α | 0.49, a printed screw 0.76 | exact |

Without `free_length` it is not assessed. The whole axial load is treated as compression. Eccentricity, bent screws, whirling and torque are left out. The core diameter is that of a metric V thread; it is a close but not exact value for trapezoidal threads.

The curve is that of Eurocode 3 for a column that is not quite straight, as given with its
factors at https://mechanics.ju.se/SolidMechanics/Buckling.html . 0.49 is its curve c, which EN
1993-1-1 table 6.2 gives to solid sections (the table itself was not read). For a printed or
plastic column curve d, 0.76, is taken: the most careful one, with no source for printed
columns. Type `imperfection` for another section, such as 0.21 for a hot-finished tube. The
curves were fitted to steel; for other materials this is an assumption.

### Screw core

```
core = d - 1.226869 pitch
mu'  = mu / cos 15°
T    = F dm/2 * (lead + π mu' dm) / (π dm - mu' lead)      raising torque
sigma = F / (π core^2 / 4),   tau = 16 T / (π core^3),   T summed over the nuts
reserve = Sy / sqrt(sigma^2 + 3 tau^2)
```

F is the axial force in the screw and T is worked out from each nut's thread force, step by step; the reserve is at the worst step. It needs a friction value for screw on nut. If π dm ≤ mu' lead the thread cannot be turned and the reserve is 0. Collar friction, layer strength, stress concentration and fatigue are left out. Source not read, standard textbook form (Shigley ch. 8).

### Screw drives back

Only if `must_hold = "yes"` and there is an axial load.

```
reserve = (mu / cos 15°) / (lead / (π dm))
```

Below 1 the load turns the screw. Collar friction is not counted. Vibration can turn a screw that holds at rest. Source: https://edshare.gcu.ac.uk/3249/2/files_w11/EDA2_Power_Screws_Tut.pdf .

## Screw (`type = "screw"`)

Sizes: d, `pitch`, `length` engaged, `preload` per screw, `count`, `thread_factor`, `thread_friction`, `clamp_friction`. Roles: `screw`, `nut`. Option `pull` = `positive` or `negative`, see below.

**`pull`** is for a joint whose load stretches the screws one way only. It is the way the **second** part named in the joint is pulled away from the first: `positive` along the joint axis, `negative` against it. The joint axis is +z of the first frame named. With `fixed(base.seat, bar.left)` and z pointing from the base to the bar, a load that pulls the bar off the base is `positive`. Name the two the other way round and the base is the second part, pulled against the axis: `negative`. A load the other way is taken to press the two together and gives the screws no tension. The result names the two parts and the direction, and says how much tension was taken at most and when. Without `pull`, a load either way stretches the screws.

| Assumed value | Default | Range |
|---|---|---|
| `pitch` | ISO coarse pitch for M1.6 to M24. Other sizes are not assessed | exact |
| `count` | 1 | exact |

Loads are shared equally between the screws. No bolt pattern, prying or clamped-part stiffness is modelled. A printed screw or nut is taken at its across-layer strength (`layer_ratio`) unless its build direction is known to lie along the joint axis. Without a `preload` the yield and strip checks cannot pass a screw: they are listed as not assessed, unless the screw fails in more than 5% of samples even when taken as not tightened.

```
At = π/4 (d - 0.938194 pitch)^2
```

Source for At: https://roymech.org/Useful_Tables/Screws/Thread_Calcs.html . The coarse pitch list is source not read, standard textbook form.

### Screw yields

N is external tension per screw, V shear per screw, P preload. Tightening leaves a torsion stress tau:

```
torque = P (0.16 pitch + 0.58 mu_t (d - 0.649519 pitch))
tau    = 16 torque / (π (d - 0.938194 pitch)^3)
tightening stress = sqrt( (P/At)^2 + 3 tau^2 )
```

If that reaches Sy, reserve = Sy / tightening stress. Otherwise half of the torsion is taken to remain in service, and the reserve k solves

```
(P + k N)^2 + 3 (k V)^2 + 3 (tau At / 2)^2 = (Sy At)^2
```

at the worst step of the cycle.

| Assumed value | Default | Range |
|---|---|---|
| `thread_friction` mu_t (only with a preload) | 0.14 | 0.1 to 0.2 |

The preload is not multiplied. The screw takes the whole external load on top of the preload, and all the shear, with no help from clamping friction. Both err on the safe side. Bending and twisting moment are left out. A larger metric size is suggested, and also less preload if tightening passes 75% of yield. Source: the torque and the half torsion follow VDI 2230, source not read. The default friction is judgement.

### Thread strips

```
dm = d - 0.649519 pitch
capacity = π dm L / 3 * 0.577 Sy(nut)     times the layer factor if printed
reserve = (capacity - P) / peak N
```

If P alone reaches capacity, reserve = capacity / P. Only the nut thread is checked. If the screw is weaker than the nut, a note says so.

Source: NASA RP-1228, https://ntrs.nasa.gov/citations/19900009424 . The 1/3 factor is in its text. The equation is an image there, so its exact form is inferred.

### Screw fatigue

Needs `preload`. N is taken per step.

```
alternating = Kf (N_max - N_min) / (2 At)
external    = (N_max + N_min) / (2 At)
mean        = P / At + external
reserve = (1 - (P/At)/Su) / (alternating / allowed + external / Su)
reserve = Su At / P    if P / At >= Su
life: the Basquin line with alternating and mean
```

N is the number of wanted stress cycles. Stress cycles are counted on the tension history. Without `pull`, the history is worked out for each of the two senses (the tension is then zero while the force pushes), and the worse one counts, sample by sample. A screw with reserve below 1 is given at most 0.999 of the wanted life, and one with reserve 1 or more at least the wanted life.

A stress factor (`thread_factor`, `eye_stress_factor`, `stress_factor`, `fillet_factor`) multiplies the stress, so it must be 1 or more.

| Assumed value | Default | Range |
|---|---|---|
| `thread_factor` Kf | 3.0 | 2.2 to 3.8 |

Alternating shear, bending and the tightening torsion are left out. Source not read, standard textbook form (Shigley, bolted joints).

### Repeated sideways load

Looked at when the sideways force in x or in y swings, in the nominal case, by more than 5% of the largest force on the joint. Without a `preload` it is not assessed. With one, the grip per screw is `mu_c * max(P - N, 0)`. If the shear passes the grip at some step in more than 5% of samples, the joint slips and the screws' fatigue under that load is reported as not assessed. Otherwise nothing is reported.

| Assumed value | Default | Range |
|---|---|---|
| `clamp_friction` mu_c | 0.2 | 0.1 to 0.35 |

The default is judgement.

### Loosening and bending

These are reported as not assessed, never calculated. Loosening is reported when the shear on the joint reverses in x or y in the nominal case. Bending is reported when the tilting moment exceeds 0.05 × peak axial force × d.

## Press fit (`type = "press_fit"`)

Sizes: d fit diameter, `hub_od` D, `interference` δ (diametral), `length` L, `relaxation`, `roughness_shaft` Rz_s, `roughness_hub` Rz_h. Roles: `shaft`, `hub`. Solid shaft, uniform thick hub.

```
s = (D^2 + d^2) / (D^2 - d^2)
p = δ / ( d [ (s + ν_hub) / E_hub + (1 - ν_shaft) / E_shaft ] )
```

Both parts must stay elastic. Centrifugal force and temperature change are left out. Creep uses one factor, not a time-dependent modulus.

Source: Shigley ch. 7, eq. 7-39 to 7-49, https://highered.mheducation.com/sites/dl/free/0070668612/365766/chapter07.pdf .

### Press fit slips

```
demand = sqrt( (2 T / d)^2 + Fa^2 )        largest over the cycle
δ_left = max(δ - 0.8 (Rz_s + Rz_h), 0), and p is worked out with it
capacity = mu p π d L
reserve = capacity / demand
```

| Assumed value | Default | Range |
|---|---|---|
| `relaxation` (plastic hub only) | 0.5 of the pressure remains | 0.25 to 0.8 |
| `roughness_shaft`, `roughness_hub`, metal | Rz 6.3 um | 1.6 to 16 um |
| `roughness_shaft`, `roughness_hub`, printed | Rz 40 um | 20 to 100 um |

The loss of 0.8 (Rz_s + Rz_h) is DIN 7190 as given at https://mechanics.ju.se/MachineElements/shaft-hub.html ,
whose example uses Rz 4 and 6.3 um. The 2017 edition of the standard takes half as much; the older,
larger figure is kept. The metal values are an assumption around that example. The printed value
is an assumption with no measured source: about four times (as Autodesk's help takes Rz to Ra,
https://help.autodesk.com/cloudhelp/2026/ENU/Inventor-Help/files/GUID-F9D0D733-9283-4004-A87E-EA6810FA9D37.htm )
an average roughness near 10 um. Measure yours if the fit matters. With nothing left there is no
grip, and the result says so. The stresses in hub and shaft use the whole interference.

Radial and tilting loads are left out, though they can work a fit loose. Creep of a plastic shaft is not included. The default relaxation is an engineering guess with no source.

With a plastic hub on a metal shaft, a note gives the share of the interference that 30 K of warming would take away: `(100e-6 - 12e-6) * d * 30 / δ`. These are typical handbook expansion values. The reserve does not include it.

### Hub splits

```
hoop = p s,  radial = -p
stress = sqrt(hoop^2 + hoop p + p^2)
reserve = Sy(hub) / stress
```

Uses the pressure as assembled, without relaxation. A printed hub is taken at its across-layer strength unless its layers are known to lie across the axis.

### Shaft yields

```
reserve = Sy(shaft) / p
```

A solid shaft is squeezed by p from all sides, so its von Mises stress is p. Nothing in it is in tension, so a printed shaft keeps its full strength however it was printed, as links do in compression. Without the yield strength of the shaft it is not assessed. Once the shaft yields, the pressure and the grip are less than the formula says.

## Clutches and gears (`[clutch.<name>]`, `[shift]`)

A clutch holds part `b` to part `a` in turning, about the axis both turn on (`a = "world"` makes it a brake). `[shift]` lists what each gear engages, and `[drive] gear` says which gear a test runs in; a `[[load]]` with `gear = "first"` acts in that gear only. An engaged clutch is solved as a joint that holds that one turn and carries a torque; a free one is left out and carries none. A gear whose clutches leave the input unable to turn, or the output undriven, is refused by name. So is a gear that leaves out a one-way clutch but turns it the way it locks, since that clutch is there in every gear. The ratios and clutch torques are held against the Willis equation on a Simpson set in `tests/test_clutch.py`.

| Check | Reserve | Needs |
|---|---|---|
| Clutch slips | `n mu F (D + d) / 4` over the largest torque in the cycle: a lining that wears evenly acts at its mean radius (Shigley, Mechanical Engineering Design, ch. 16; [summary](https://en.wikipedia.org/wiki/Clutch), [derivation](https://engineeringlibrary.org/reference/clutches-and-brakes)) | `surfaces`, `od`, `id`, `friction`, `force` |
| Lining pressed past its limit | `pressure_limit` over `2 F / (pi d (D - d))`, the pressure at the inside | `force`, `od`, `id`, `pressure_limit` |
| One-way clutch loaded the way it runs free | fails outright if the torque turns it the free way at any step | `stops = "with_input"` or `"against_input"`, and a motor that turns one way |
| One-way clutch past its rating | `rating` over the largest torque | `rating` |

Assumed: the plates share the clamping force alike, the friction given is that at rest, and the clamping force is all that presses the plates (no return spring or oil pressure from spinning is taken off). Not worked out: the change from one gear to another, so neither its heat nor its shock; drag of free clutches; backdriving, where the output turns the input.

## Gears (`[gear.<name>]`)

Spur gears, external or `internal = true`. With `internal`, either gear may be the ring: it is the one with more teeth. Both gears, a and b, are checked. Sizes: teeth_a, teeth_b, module m, pressure_angle α, face_width b. Roles `a`, `b` are the materials.

**Side by side.** Where the drawn parts show teeth, the length along the shafts that both gears cover with them is found. With none, the teeth do not touch, whatever the distance of the shafts. With less than the face width, the smaller length is taken as the width in the gear checks. Where the teeth cannot be seen, the report says it was not checked.

**Planets that go in.** Planets between one sun and one ring fit only where the angle between two of them, times the teeth of sun and ring together, is a whole number of turns; for N planets evenly spaced, (sun + ring)/N is whole. It is checked against the positions as drawn, with 0.02 of a tooth and the backlash let pass, and a planet that does not fit fails its mesh with the ring. Compound and stepped planets are not checked.

W is the normal tooth force from the solver, Wt = W cos α with α the pressure angle you give, which is the tangential force at the standard pitch circle. The radii, contact ratios and speeds in these checks are the standard ones, not those at the real centre distance. Friction, wear and the meshing check work the contact ratio out in one way: the tips of a gear that reach past the base circle of the other do not count. Warnings are added when the contact ratio is below 1.2, b/m is outside 3 to 16, or there are under 17 teeth.

**A gear in several meshes.** A sun runs against every planet, a planet against the sun and the ring, an idler against two wheels. Meshes are of one gear if they name the same part with the same teeth and module. A flank is told by the sense of the torque that the tooth force puts on the gear. Each tooth is met once by every mesh, at the place round the gear where that mesh sits, and what meshes on the same flank do to it is added: wear depth (each mesh with its own load, sliding, wear rate and face width) and root stress cycles. The two flanks wear apart from each other. Root fatigue and tooth overheating are described below. Bending yield and face dents are peak loads, which do not add. If another mesh of the gear cannot be worked out, a wear, root fatigue or heat result that passes is left out as not assessed. Every mesh of the gear gives the same result for it. `wear_limit` and `h` belong to the gear, so it has one draw of each. Where meshes of one gear give different values, the smallest is used.

Friction between the teeth is not in the load solver. It is added to the motor's load in the motor checks; where the load drives the motor (effort against speed), it is taken off instead, as the teeth then take some of the load. It heats plastic teeth either way. The bearings do not see it. Gear friction and wear use the table values for dry running, unless you give `friction` or `wear_rate` on the mesh. The gear may be the part that turns on the joint or, as on a shaft, a part fixed to it; `part_a` and `part_b` name it when there is a choice. The teeth meet level with that part. Standard full-depth teeth with addendum m and no profile shift are assumed.

### Helical teeth (`helix_angle`)

A helix angle ψ above zero is a right-hand helix on gear a, below zero a left-hand one; the mate has the other hand, or the same in a ring gear. `module` and `pressure_angle` are then the normal ones, square to the tooth.

```
mt = module / cos psi,   tan at = tan an / cos psi     across the shaft
apart = mt (za + zb) / 2
Wt = W cos an cos psi,   Wr = Wt tan at,   Wa = Wt tan psi
zv = z / cos(psi)^3                                     for the form factor Y
contact ratio = that across the shaft + b sin|psi| / (pi module)
```

The push along the shafts goes to the joints like any load, so the bearings and shafts see it, with the tilting moment from its arm. Seen along the shaft a right-hand driver turning anticlockwise is pushed towards the viewer. Bending is that of the equivalent spur gear of zv teeth with no credit for the load being shared along the slanted teeth; flank stress, wear and heat are those of the spur gear across the shaft. Both are cautious and neither is the AGMA rating. Over 45 degrees the report says the formulas are not for it.

Source: Shigley ch. 13, the helical forces and the virtual number of teeth, as set out in https://www.me.psu.edu/sommer/me360/n13_helical_gears.pdf .

The flank radii are those across the shaft (transverse module). A part that runs in two meshes must be given one hand by both, or the teeth are said not to mesh. A thrust tilts the bearing it reaches; where that moment is more than the radial load at 5 mm (a judgement), the bearing is not passed: two spaced bearings, whose spacing is not known here, would take it.

### Tooth bending (yield)

```
Kv = (6.1 + v) / 6.1      metal gear, v pitch line speed in m/s
Kv = 1                    plastic gear
sigma = Kv Wt / (b m Y)
reserve = Sy * layer factor / sigma
```

Y is the Lewis form factor for 20 degree full-depth teeth (rack 0.485). It is interpolated in 1/N. Other pressure angles and under 12 teeth are not assessed. Ring gears use the outside-gear value, which is cautious. The whole force is put on one tooth at its tip. Radial compression and the fillet stress concentration are not included here.

The layer factor is `layer_ratio` for a printed plastic gear unless its build direction is along its axis. Kv is an empirical formula for cut metal teeth. No speed factor is proven for plastics.

Source: Shigley ch. 14, https://highered.mheducation.com/sites/dl/free/9814595284/1054140/Budynas_Chapter_14.pdf .

### Tooth root fatigue

```
peak = Kf * sigma
one  = largest Kv W on one flank over the cycle,  two = on the other
back = peak * min(one, two) / max(one, two)            0 if the load never reverses
stress swings from -back to peak, Goodman rule
wanted stress cycles = wanted mechanism cycles * engagements per cycle
life = 0 if peak >= Su
```

Engagements are counted from the gear's angle relative to the line that joins the two gear centres. For shafts that stand still that is its angle on its joint; on a planet carrier the line turns too, so a fixed ring gear is met once for each turn of the carrier. The same speed, relative to the line, is used for the pitch line speed, the sliding and the shares of the two flanks. The rest of the count follows the angle history: 72 positions round the gear are followed, each pass of a position through the mesh is counted, and the busiest position is used, with at least 1. A rocking gear so counts both the way out and the way back.

| Assumed value | Default | Range |
|---|---|---|
| `fillet_factor` Kf | 1.45 | 1.3 to 1.6 |

With several meshes, `one` and `two` are the largest of all of them, so a planet or an idler, loaded on one flank by one mate and on the other by the next, has a fully reversed root though neither load ever reverses. Each side of the tooth is taken in turn and the worse one counts. A side has one stress cycle for each pass through a mesh that loads its flank: the passes through meshes on the other flank supply the other end of the swing, not more cycles. A mesh with a smaller load on that flank counts as its share of the harm, (e / e_peak)^m, e being the Goodman amplitude of a swing from -back to its own stress.

The layer factor scales Su and Sf too. No surface, size or temperature factors. A pair that never turns against the line between its centres has no tooth fatigue or wear.

Source for Kf 1.4 to 1.5: https://mechanics.ju.se/MachineElements/gear-strength.html .

### Tooth face dents (metal gears)

```
r1 = z_a m sin α / 2,  r2 = z_b m sin α / 2      (the ring gear's radius is negative)
pmax from Hertz line contact with the largest Kv W over width b
reserve = (0.5 Sy / (0.30 pmax))^2
```

This is the onset of yield under the surface at the pitch point. It is not a pitting life. No friction or load sharing. For plastic gears flank fatigue is reported as not assessed.

The largest shear stress (0.30 pmax) is compared with 0.5 Sy, the Tresca rule. It puts first yield at pmax = 1.67 Sy. By von Mises, with ν = 0.3, it is at 1.79 Sy, so this is slightly cautious.

Source: Hertz at the pitch point, Shigley ch. 14 (URL above), and https://highered.mheducation.com/sites/dl/free/0071311130/365764/Ch03_Section19_Hertz_Contact_Stresses.pdf .

### Tooth wear (plastic and bronze gears)

Other metals are reported as not assessed. Bronze is recognised by the material name.

```
e1, e2 = addendum contact ratios of gear a and gear b, up to the other's base circle
Hv = π (1/z1 + 1/z2) (1 - e1 - e2 + e1^2 + e2^2)     (1/z1 - 1/z2 for a ring)
pb = π m cos α                                        base pitch
l  = (rho_end^2 - rho_start^2) / (d cos α)            active involute length
depth per engagement = k F Hv pb / (b l)
cycles = wear_limit / (depth * engagements per cycle)
```

F is the tooth force on one flank, averaged over the gear's travel, for whichever flank gives more. A note appears if the peak force is over 1.2 times the mean. rho is the flank radius of curvature at the ends of the path of contact.

| Assumed value | Default | Range |
|---|---|---|
| `wear_limit` | 0.1 m | 0.05 m to 0.2 m |

With several meshes, the depths that their passes take off one flank in a cycle are added, on the busiest tooth; the life is the wear limit over the larger of the two flanks' sums. This is the mean depth. Wear is larger near root and tip and near zero at the pitch point. All wear of the pair is counted on each gear in turn. Table rates are for dry running. Teeth that always meet the peak load wear faster.

Source: the same form as the VDI 2736 wear equation quoted in https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11510993/fullTextXML . The expression for Hv is source not read, standard textbook form (Niemann). VDI 2736 itself was not read.

### Tooth overheating (plastic gears)

```
power = mu * Hv * |W| cos α * pitch line speed, peak over a repeating cycle (see Heat over time)
area  = π d^2 / 2 + π d b               two faces and the rim, d = pitch diameter
final rise = 0.5 power / (h area)
allowed    = max_temp - ambient
```

The reserve and time follow from Heat over time. mu is `friction` on the mesh, otherwise the dry table value for the pair. Without one it is not assessed.

| Assumed value | Default | Range |
|---|---|---|
| `h` | 25 W/m2/K | 10 to 50 |

Each gear is given half the loss of each of its meshes, added up over all of them, even beside a metal one. This is the average temperature of the gear. The tooth flanks run hotter. A wider face is suggested, or, if it would pass 16 modules, grease or a metal gear (give `friction` to try grease). The method and `h` are judgement. It is not the VDI 2736 calculation.

### Do the teeth mesh?

Kind `works`: below 1 the machine does not work. a is the distance between the shafts as drawn, z1 the pinion, z2 the other gear.

```
a0 = m (z1 + z2) / 2     ra = m (z/2 + 1)     rb = m z cos(α) / 2     pb = π m cos α
cos αw = (rb1 + rb2) / a     s = a sin αw     u = sqrt(ra^2 - rb^2)
reserve = contact ratio = (min(u1, s) + min(u2, s) - s) / pb
ring (z2):  a0 = m (z2 - z1) / 2,  ra2 = m (z2/2 - 1),  cos αw = (rb2 - rb1) / a
            reserve = (u1 - max(u2 - s, 0)) / pb
```

The reserve is 0 if the tips do not reach each other (a >= ra1 + ra2; ring: a <= ra2 - ra1), or if the teeth wedge: 2 (a0 - a) tan α > `backlash` + 0.02 m (ring: a - a0 in place of a0 - a). `backlash` is how much thinner than standard the two teeth are together, 0 if not given. It is not read from the design. A ring with under 10 teeth more than its pinion, or whose tips reach inside its base circle (under 34 teeth at 20 degrees), is not assessed. The 0.02 m let pass, the 10 teeth and the 0.1 mm of play that the report asks of printed teeth are judgement. Standard involute teeth without profile shift are assumed.

## Stresses in one part (Results, Stress)

This is no check and takes no part in the ranking. It is a linear elastic finite element run of one part, asked for by hand, for comparing shapes.

**Loads** are those of the solver's nominal case at one moment, by default the step at which the forces on the part are largest (a moment counts as a force at the part's own length). On a hole or pin fitted to the joint, the force across the axis is a bearing pressure on the half that faces it, falling as the cosine of the angle; axial force and moments are an even part and one that grows with the distance. A gear tooth force or a given load goes on a spot of the surface round its point. Where a gear pair names only its joints, the tooth force is put on whichever part, rigidly joined to the one the joint carries, reaches out to where the teeth meet, and passes from it through the fixed joint. The part floats: what the loads leave over is its own mass times a rigid acceleration (inertia relief), so there is no support to add false stiffness. Its spin is added as a centrifugal pull. A part that stands on the ground is held by its lowest face.

**Method.** A grid of bricks over the part, each integrated over what lies inside the surface (a finite cell method [Parvizian, Duster and Rank](https://doi.org/10.1007/s00466-007-0173-y)), eight cornered bricks with incompatible modes ([Taylor, Beresford and Wilson](https://doi.org/10.1002/nme.1620100602)), conjugate gradients with a multigrid cycle. The grid is solved, then solved again with boxes 1.35 times shorter. A peak that moves by more than 15% between the two is said to be unsure. A peak within 1.6 boxes of a loaded face or of a sharp inner corner is said to be one, with the largest stress away from both beside it.

**Rounded inner corners.** A fillet of few boxes reads far too low on both grids alike: a bent flat bar with a 1 mm fillet showed 1.12 times nominal where [Peterson](https://www.wiley.com/en-us/Peterson%27s+Stress+Concentration+Factors%2C+4th+Edition-p-9781119532514) gives 2.06, with boxes of 1.19 mm. The radius is judged from the facets of the surface. Where it is under 3 boxes and the corner shows at least 0.3 of the peak, the peak is given as "over", the reserve as "less than", and neither is called settled. How much higher is not worked out. A corner that shows less than that is not flagged, so a note always says that small rounded corners read too low.

| Tested against (`tests/test_fe.py`) | Off by at most |
|---|---|
| Bar in pull | 0.01% |
| Cantilever square to the grid, 4 boxes deep: tip deflection (with shear), Mc/I | 1%, 2% |
| The same turned 30 degrees in the grid | 7%, 3% |
| Hole in a plate, 4 and 5 boxes to the radius: factor 3 - 3.14 r + 3.667 r^2 - 1.527 r^3 with r = d/W ([Peterson](https://www.wiley.com/en-us/Peterson%27s+Stress+Concentration+Factors%2C+4th+Edition-p-9781119532514), after Howland) | 5% |
| Thick ring under pressure, 7 boxes through the wall (Lame): at the bore, mid wall, outside; growth of the bore | 6%, 2%, 5%, 1% |
| L bracket: deflection and the stress of the flat arm; the corner is found and named | 4%, 8% |

Outside those cases expect stresses at curved faces to be out by some 10%, more where a wall has fewer than three boxes across it. A slot or gap narrower than a box is bridged. A sharp inner corner has no finite stress, and a printed one is weaker than any figure here. One isotropic material, small movements, no contact between parts and no preload or press fit pressure. Printed parts: if the print direction is known, tension across the layers is judged against layer_ratio times yield; if not, the figure says how much less the part would hold the weak way round.

## Can it turn or slide freely? (`<joint>.fit`)

Kind `works`, for `plain_pin` and `slider`. `clearance` is the play on the diameter of a pin, or across a guide with both sides together. For a pin drawn in its hole it is measured from the drawing if not given.

```
reserve = clearance / print_loss
with print_loss = 0:  no limit if clearance > 0, else 0
```

| `print_loss`, what printing takes off the drawn clearance | Default | Range |
|---|---|---|
| one side printed | 0.15 mm | 0.05 to 0.35 mm |
| both sides printed | 0.25 mm | 0.1 to 0.5 mm |
| neither | 0 | exact |

These values are judgement. Printed or not comes from the two materials. All joints of one kind share the draw, as one printer makes them all. `clearance_of = "parts"` says that the clearance was measured on the real parts, so nothing is lost. A result that rests on the default is marked as guessed. Joints with no clearance are listed together as not assessed.

## Cam contacts (`[contact.<name>]`)

The solver does not work out cam loads. You give `force`. Sizes: r1 radius of the cam, r2 radius of the follower (negative if hollow), `width`. Roles `a`, `b`. Use the smallest radius of curvature of the cam, where the force is highest.

```
1/R = 1/r1 + 1/r2
C = (1 - ν1^2)/E1 + (1 - ν2^2)/E2
half width a = sqrt( 4 (F/width) C / (π / R) )
pmax = 2 (F/width) / (π a)
```

`[contact] force` without a range gets ±20%. No friction, sliding, edge loading, lubricant or motion. A warning is given when the patch is over 0.1 of a radius or the width, or a hollow surface nearly fits.

Source: https://highered.mheducation.com/sites/dl/free/0071311130/365764/Ch03_Section19_Hertz_Contact_Stresses.pdf .

### Contact surface yields

```
reserve = (0.5 Sy / (0.30 pmax))^2         Sy of the weaker surface
```

The same Tresca rule as for gear faces. With friction, yield starts earlier and nearer the surface.

### Plastic surface is crushed

Only if a surface is plastic.

```
reserve = (limit / pmax)^2       limit = pressure_limit, else Sy, of the plastic
```

Plastics creep, so a held load can dent below this. Source not read, standard textbook form.

### Contact fatigue

Always reported as not assessed: no surface fatigue data is built in.

| Assumed value | Default | Range |
|---|---|---|
| `cycles_per_turn`, contacts per cycle of the mechanism (used only to state the number of contacts) | 1 | exact |

## Springs (`[spring.<name>]`)

```toml
[spring.return]
kind = "push"            # push, pull or twist
a = "frame"              # the part each end is on, or "world"
a_at = "hook"            # a frame of that part, or ["0 mm", "20 mm", "5 mm"]
b = "lever"
b_at = "eye"
wire = "music"           # music, hard_drawn, oil_tempered, chrome_vanadium, stainless
wire_d = "1.2 mm"
coil_d = "10 mm"         # mean diameter
coils = 14               # active
preload = "3 N"          # force as drawn; or free_length
```

A twist spring has `joint` and `free_angle` in place of the two ends. A typed `rate` replaces the one from the wire; without the wire the spring still loads the mechanism, and the spring itself is listed as not assessed. A pull spring takes `initial_tension`. `ends = "ground"` shortens the solid length, and `support = "flat"` is for a push spring whose ends sit on flat parallel faces.

The force follows the ends through the cycle and enters the loads, the motor's effort and the time simulation. A spring past its free length gives no force. The formulas and table values are Shigley, Mechanical Engineering Design, chapter 10, as in [these course slides](https://www.philadelphia.edu.jo/academics/mgogazeh/uploads/DESIGN%202%20CH10.pdf) and [these](https://web.itu.edu.tr/~halit/Makel/Ch_10_slides_m.pdf):

| Check | Rule |
|---|---|
| Rate | `G d^4 / (8 D^3 Na)`; twist `E d^4 / (10.8 D Na)` per turn |
| Permanent set | `8 F D / (pi d^3)` times Wahl's factor, against 45, 50 or 35% of the wire strength `A / d^m`; twist: bending with eq. 10-43 against 78, 87 or 61% |
| Fatigue (push and pull) | Zimmerli's 241 and 379 MPa, Goodman line, strength at the number of swings wanted between 1,000 and a million |
| Coils close | solid length `(Na + 3) d`, or `(Na + 2) d` with ground ends |
| Folding (push) | eq. 10-10, both ends free to tilt unless `support = "flat"` |

Not assessed or left out: the hooks of a pull spring, fatigue of a twist spring, the spring's own weight and surge, the knock as a loose spring takes up, and a rod or tube that would guide it.

## Ball joint (`type = "ball_joint"`)

The joint's first part is the socket, which opens along the joint's z; the second carries the ball. Give `d`, the `ball` and `socket` materials, and if wanted `swing` (largest tilt of the stem), `pull_out` (force that pulls the ball out), `wear_rate` and `wear_limit`.

| Check | Rule | Limits |
|---|---|---|
| Pressure | cosine pressure over half the ball, so the peak is `6 F / (pi d^2)`, against the lower pressure limit or yield strength | a socket that cups less than half the ball carries less |
| Wear | Archard, `k` times peak pressure times sliding distance, at one spot | worn out at 0.05 `d` (assumed, 0.02 to 0.1); a part free to spin between two balls is taken not to spin |
| Tilt | angle between the z axes of the joint's two frames, against `swing` | |
| Pull-out | largest force out along the socket's z, against `pull_out` | a force across the opening is not counted |

Friction and heat in a ball joint are not worked out, and are listed as not assessed.

## Links (`[part.<name>]`, `type = "link"`)

A link is a straight prismatic bar from joint `from` to joint `to`. Section: `width` and `thickness` (thickness along the joint axis at `from`), or `d` for round. Loads are those of all joints on the part, external loads, weight and inertia, and gear tooth forces. Parts fixed to it pass their loads on where they are joined. A part with no mass has no weight or inertia. With no centre of mass it is taken at the part's origin; with no moment of inertia the effort of turning it faster or slower is left out. Internal forces and moments are found either side of every load point. A note appears if the loads do not balance to within 1%, or if the part is shorter than 5 times its size.

**No stress concentration is applied anywhere**, including at pin holes. Holes, notches, corners and printing defects are ignored. Deflection is not checked.

For a printed part:

- With a build direction (`layers`, or from the design): factor = min(1, layer_ratio / cos^2 θ), where θ is between the build direction and the line from `from` to `to`.
- Without one: an assumed factor.
- A `layer_factor` you give replaces layer_ratio, or the assumed factor. On a part that is not printed it is an error.

| Assumed value | Default | Range |
|---|---|---|
| `layer_factor` (build direction unknown) | sqrt(layer_ratio) | layer_ratio to 1.0 |

The factor applies to tension. Compression keeps full strength.

```
round:       sigma = 4N/(π d^2) +/- 32 M/(π d^3)
             tau   = 4V/(3A) + 16 |T|/(π d^3)
rectangle w x t:
             sigma = N/(wt) +/- 6 M2/(w t^2) +/- 6 M3/(t w^2)
             tau   = 1.5 V/(wt) + |T| (3 + 1.8 short/long) / (long short^2)
```

### Link yield

```
reserve = smallest of  factor * Sy / sqrt(sigma^2 + 3 tau^2)      factor only where sigma >= 0
```

The peak shear is added at the outer points, which is cautious. Source: beam theory, source not read, standard textbook form.

### Link fatigue

Goodman rule on the normal stress at each outer point (4 corners, or 36 points round). Sf of a metal link is multiplied by the surface factor ka, as for shafts. Points that see tension also have Sf and Su multiplied by the layer factor. Stress cycles are counted at each point.

| Assumed value | Default | Range |
|---|---|---|
| `surface_factor` (metals, no `finish` given) | machined value of ka | exact |

Shear and torsion are left out; a note appears if they are not small. No size or notch factors. Source not read, standard textbook form.

### Link buckling

Only if the link is in compression at some time.

```
slenderness s = K L / r
in the plane of motion:  K = 1,         r = width / sqrt(12)     (round: d/4)
across it:               K = k_across,  r = thickness / sqrt(12)
the column curve of the screw check, with its imperfection factor; the weaker direction governs
reserve = critical load / peak compression
```

| Assumed value | Default | Range |
|---|---|---|
| `k_across` | 1.0 (ends free to tilt; stiff ends give 0.65) | 0.65 to 1.0 |

The link is taken as straight and loaded through its joint centres. Initial bend, eccentric loads, lateral-torsional buckling, layer strength and creep are left out.

Source: see Screw buckling.

### Width of a measured link

Where it is measured from a drawing, `width` is that of the narrowest section between the two pin holes, read off the finished solid and taken over the whole length, not only the middle. Where the depth is not the same all over (a cut part of the way through, or round ends deeper than the bar), `width` is all of the section that has any material and `thickness` the least depth of it anywhere between the holes, both marked as guesses, so that neither the area nor the stiffness either way is overstated. A link made of several solids joined is measured the same way if they are all extruded in one direction; otherwise it is listed as not assessed. The width is also a guess where the section sits to one side of the line between the holes, because the bar then bends as well, which no check here adds.

### Eye tears

Needs `eye_width` w, `edge` e, `thickness` t and the pin size d at each end joint that is not fixed. Each end is checked. Without `eye_width` and `edge` the eyes are reported as not assessed. In the formulas below d is the diameter of the hole, not of the pin: the drawn hole where there is one, and otherwise the pin and its clearance.

```
F = sqrt( max(pull outwards, 0)^2 + sideways^2 )     largest over the cycle
net = F / ((w - d) t)
tear = F / (2 e t)
reserve = factor * Sy / max(net, sqrt(3) * tear)
```

`edge` is the material between the pin hole and the end of the part, not the distance from the hole's centre.

Where they are measured from a drawing, w and e are read off the finished solid, so that later cuts count: w on the section across the eye through the centre of the hole, towards each end of it and at any feature or corner level with it, e on lines from the hole towards the end, through its centre and near each side of it, taking the least. The pull is taken to divide equally between the two sides of the hole, so w is the hole plus twice the lesser side: a notch or a flat on one side is not made up by material on the other. Where a cut goes only part of the way through the thickness, the size given is the one that keeps the area of what is left, so that (w - d) t and 2 e t are the areas that are there. It is marked as a guess, because the stress is then not even over the depth. So is a size whose shape cannot be checked.

No stress concentration, hoop bending or bearing pressure in the eye. A push into the link is taken not to load the eye. d is the pin diameter or bearing bore of the joint. For a bearing pressed into the eye, the real hole is the outer diameter, so this check is optimistic there.

Source: https://mechanicalc.com/theory/lug-analysis (it uses hole edge to end, and ultimate strengths).

### Eye cracks

```
F(t)  = the force on the eye at each step, as above
sigma = kt F(t) / ((w - d) t)
Goodman rule from the lowest to the highest sigma, Sf and Su times the layer factor
```

| Assumed value | Default | Range |
|---|---|---|
| `eye_stress_factor` kt | 3.5 | 2.5 to 5.0 |

kt is judgement. Stress cycles are counted on the size of the force. So a sideways load that reverses is not seen as a swing; a note appears when the sideways part is over 0.3 of the force. There is no surface or size factor. A wider eye is suggested.

## Parts checked from their shape (`[part.<name>]`, `type = "shape"`)

For an imported part with load at two joints. No size is given: the part is cut through where it is drawn.

```toml
[part.coupler]
type = "shape"
from = "crank on pin[0]"   # any moving joint of the part, or of a part fixed to it
to = "rocker on pin[2]"
layers = "z"               # printed parts, as for a link
```

`from` and `to` of a link or shaft may also name a moving joint of a part that "No movement" joints hold to this one, such as a pin pressed into it. Its load is taken where that joint is.

A newly imported part is offered this way when it, with what is fixed to it, has two moving joints that are not on one line.

**Cuts.** 41 planes square to the line from `from` to `to`, spread over the stretch between the joints and on to any load beyond them, leaving out what lies within the radius of each joint's hole (else its pin) plus 0.5 mm: the eyes have their own check. Each hole through the part is cut through its middle too. Loads are those of a link; between two loads N, V and T are constant and M is linear.

```
of a cut, from its edges (a to b, material at the left), origin at its centroid:
w   = ay bz - by az
A   = sum w / 2
Syy = sum w (ay^2 + ay by + by^2) / 12        Szz the same in z
Syz = sum w (ay bz + 2 ay az + 2 by bz + by az) / 24

moments carried from the line to the centroid (cy, cz) of the cut:
M2' = M2 - cz N        M3' = M3 + cy N        T' = T - (cy V3 - cz V2)
stress at (y, z) = N/A + p y + q z     with   [Syy Syz; Syz Szz] [p q] = [-M3'  M2']
```

The stress is taken at the outermost corners of every cut at every step. The move to the centroid is what a straight bar leaves out: a bent or one-sided part is pulled crooked.

- **Bends or yields** (`<part>.yield`): as for a link, shear 1.5 V/A and twist added by von Mises, the layer factor on tension.
- **Cracks from repeated load** (`<part>.fatigue`): Goodman as for a link, on the normal stress alone.
- **Buckles** (`<part>.buckling`): the Eurocode 3 column curve (see Screw buckling) with the smallest principal second moment of any cut, K = 1, the length between the joints.
- **Eyes**: as for a link, if `eye_width`, `edge` and `thickness` are given; otherwise listed as not assessed.

Twist is worked out only for a cut that is near a solid rectangle: in one piece with no hollow, sides at most 3 to 1, filling at least 0.8 of the rectangle with the same moments of area. Then `tau = |T'| (3 + 1.8 short/long) / (long short^2)`.

| Assumed value | Default | Range | Where |
|---|---|---|---|
| `bend_factor` | 1.2 | 1.0 to 1.5 | a cut at a bend or step, both strength checks |
| `hole_factor` | 2.0 | 1.5 to 3.0 | a cut through a hole, cracking only |
| `layer_factor`, `surface_factor` | as for a link | | |

A bend or step is where the centroid moves by more than a quarter of the depth from one cut to the next, or where the direction the centroids run turns by more than 0.25 rad within one depth either side. Winkler's curved bar gives the size of the first factor: the straight formula reads a rectangle 7% low at a bend radius of 5 depths, 20% at 2 and 52% at 1.

**Can't say**, with the reason, for: a mesh that is not closed or has a gap the reader named; more than one separate solid; loaded joints at a third place; plates and shells (a cut wider than the joints are apart and more than 5 to 1); a twist over a quarter of the largest bending moment where the section is not near a rectangle; nothing between the two holes to cut; a part that was not imported.

**What it leaves out.** Parts that run well across the line between their joints (the arms of a C, a sharp elbow) are cut aslant, which reads low, by up to half at 45 degrees; the result says when this is so. No stress concentration at shoulders, grooves or inner corners. A notch between two cuts is not seen. Parts fixed to it add no section. Nothing about how it bends out of shape, or about plates, contact or glued joints. A cut in several pieces is taken to bend as one. Only the cuts that can be the worst are followed in every sample, and the answer may be 0.2% high for it.

**What a pane should show.** Each result has `places[<mode>]` with `body`, `at` (the middle of the cut, mm, world, at the first step) and `cut`, a list of closed outlines, each a list of [x, y, z] in the same frame: draw them as thin lines that move with `body`, and no colour map over the part. `said` of the result is the sentence to show ("Coupler is most loaded ... from ...: ... MPa. The section there is ... mm²."). For the setup, an imported body in the design carries `end_joints`, the names that "Joint at one end" and "Joint at the other" should offer for it (the list today holds only joints of the part itself, so a pin held in the part is missing from it).

## Shafts (`[part.<name>]`, `type = "shaft"`)

A straight round bar of diameter d between `from` and `to`, loaded as for a link. Loads on parts fixed to it, such as wheels and drums, enter the shaft where they are joined to it. Stresses turn with the part, so a load fixed in space reverses. Layer factor as for links. Kf is used for both bending and torsion. Shear across the shaft, deflection, slope at bearings, critical speed, keyways as such and fretting are left out.

| Assumed value | Default | Range |
|---|---|---|
| `stress_factor` Kf | 1.5 (a modest step, groove or cross hole) | 1.0 to 2.5 |
| `layer_factor` | as for links | layer_ratio to 1.0 |
| `surface_factor` (metals, no `finish` given) | machined value, ka below | exact |

### Shaft yield

```
sigma = 4 |N| / (π d^2) + 32 sqrt(M2^2 + M3^2) / (π d^3)
tau = 16 |T| / (π d^3) * s
s = max(factor / min(layer_ratio, 1), 1)        printed shafts, otherwise 1
reserve = factor * Sy / (Kf * sqrt(sigma^2 + 3 tau^2))
```

Torsion shears planes along and across the axis alike, so a printed shaft has its layers in shear however it was printed. s makes the torsion strength layer_ratio x Sy. It is used in fatigue too.

### Shaft fatigue

At 36 points round the shaft:

```
alternating = sqrt( (Kf sigma_a)^2 + 3 (Kf tau_a)^2 )
mean        = sqrt( (Kf sigma_m)^2 + 3 (Kf tau_m)^2 )
Goodman rule with Sf * ka * factor and Su * factor
ka = min(a * Su[MPa]^b, 1)       metals only
ground a=1.58 b=-0.085;  machined a=4.51 b=-0.265;  hot rolled a=57.7 b=-0.718
```

- Stress cycles at each point are the largest of: the turns of the shaft per cycle (from the joints `from` and `to`), the swings of the bending and axial stress, and the swings of the torsion stress. A swing whose range is under half that of the other (torsion taken times √3) is not counted. There is at least 1.
- A `surface_factor` you give wins over `finish`.
- ka is fitted to steels. A note is added for metals with E below 150 GPa.
- No size, reliability or temperature factor. There is no surface factor for plastics.

Source: DE-Goodman and yield, Shigley eq. 7-7 and 7-15, https://highered.mheducation.com/sites/dl/free/0070668612/365766/chapter07.pdf ; surface factor, https://mechanics.ju.se/SolidMechanics/Fatigue.html .

## Drive

### Motor stalls

```
reserve = motor effort / largest |effort| over one cycle
```

Effort is torque for a turning drive, force for a sliding one. It comes from the solver and includes weight, inertia, loads and joint friction. Friction between gear teeth is added as a share of the power passed on:

```
extra effort = mu * Hv * tooth power / drive speed      Hv as for tooth wear, mu for dry teeth or `friction` on the mesh
```

Steps where the mechanism jams are left to the jam check. A motor's speed-torque curve and heating are not modelled.

| Assumed value | Default | Range |
|---|---|---|
| spread of `motor_torque` / `motor_force` | the value given | ±10% |

### Friction locks the mechanism

The solver finds the friction forces by iteration (see The loads behind the checks). A step is jammed if the friction reached by raising it from zero runs away before it is full, or if a joint load passes 10^4 times the largest load without friction. Reserve is 0 if it jams anywhere in the cycle. No stick-slip, impact or elastic give is modelled, so a mechanism near the locking angle deserves a physical test.

## Other assumed values that affect every check

| Value | Default | Range |
|---|---|---|
| spread of each `[[load]]` with none given | the value given | ±20% |
| spread of a cam `force` with none given | the value given | ±20% |
| `[duty] ambient` | 25 degC | 15 to 35 degC |
| rolling bearing friction | 0.002 | 0.0015 to 0.003 |
| gravity | 9.80665 m/s2 along −z, or as `[gravity]` gives `direction` and `strength`. Said in every report, and at the top where another axis would change the answer at typical values | exact |
| stiffness of each joint, where equilibrium does not fix the load | equal (engaged length 10 mm if none) | each varied 1/3 to 3 times |

Where a joint load depends on stiffness, the result carries a note saying so.

## The loads behind the checks

The solver (`solver.py`, `kinematics.py`) takes the mechanism through one cycle and finds the load at every joint and the effort at the drive, for every sample. Parts are rigid. It uses 72 steps a cycle by default, more for fast shafts, up to four times as many. A note says when a shaft turns too often for every turn to be followed.

**Schedules.** The steps are all equally long. There are as many as it takes for each peak and dip of each `schedule` to be applied at a step (within 2% of its largest value) and for the mean over the steps to be within 5% of the schedule's own, so that a short peak is neither missed nor given too long. A note gives the number. A schedule that needs more than 1000 steps (or four times those asked for, if that is more) stops the run.

**The ends of a sweep.** A step is at the middle of its interval, so none falls on either end of a sweep, and near a dead point the load is largest just there. The two ends are therefore solved as well, each as the drive arrives and as it leaves, with friction and the loads against the motion pointing that way. These extra states count wherever a largest or smallest load is looked for: overload, fatigue stresses and load swings, the motor's peak effort and jamming. They count for nothing that is averaged, summed or counted over the cycle (wear, heat, bearing life, turns and tooth engagements), which stay on the equal steps, since a state with no time of its own would distort them. An end that is itself a dead point has no finite load: it is left out and named as a dead point.

**Dead points.** Where the links of a linkage come into one line, the balance of forces is singular and the load that would be needed grows without limit. It is found from the smallest singular value of the constraint matrix (lengths taken in units of the mechanism's size), followed down between the steps to where it dips: below 0.001 of its usual value it is a dead point. A joint, gear or drive whose load grows there is listed as not assessed, with the drive position, and results on it that pass are left out. A dead point that nothing pushes against is not reported.

**Dependence on the steps.** The loads are solved a second time, at nominal values, with the steps moved on by about half a step (0.49, so as not to land on a round angle). Where the peak force or moment on a joint, or the peak effort, changes by more than a fifth, it is listed as not assessed for that reason, as above. A schedule is read the same in both.

**Flat linkages.** A linkage whose turning axes are all parallel is best drawn with every joint frame in one plane, even where the links lie in layers to pass each other. How far a pin reaches out is then given as `gap` under `[joint.NAME]`, which the pin bending check uses. With the frames at the heights of the layers, each loop carries tilting moments through its pins. Parts that are rigid on short bushes make much of these: the loads at the two ends of a bush, the friction and the heat all rise, and friction can then truly lock the mechanism (a jam). Where the turning joints of a linkage with a loop are more than 0.5 mm apart along their axes, a note says by how much, and what share of F_eq (see Tilting moment) at the worst joint comes from tilting.

**Loops drawn open.** Where the two frames of a `close` are more than 0.1 mm or 0.1 deg apart as the design places the parts, `beachmark show` and the run say by how much, and which joints were turned or slid, from what to what, to close it. A linkage can often be put together in two ways, so look that it is the one you mean. `show` has no drive to go by and holds the first joint from the ground; the run holds the driven joint.

**Joint limits.** A `limit` on a joint in the design is compared with the motion, with 0.01 deg or 0.01 mm to spare. A drive that takes its own joint past it stops the run, and so does a drive that turns on and on at a joint with a limit: the machine cannot make that motion, so its loads would mean nothing, and it is known before anything is solved. Any other joint that passes its limit at a step, or at an end of a sweep, is listed as not assessed, with how far, where in the cycle and the drive position. The force at the stop is not worked out. `beachmark init` offers the limits of the driven joint as the sweep.

**Cycle length.** A sweep is one cycle. A continuous drive with gears runs for the turns that bring every shaft back. If that is more than 12, and more than the slowest shaft needs for one turn, only that one turn of the slowest shaft is taken. The limit is 200 turns of the drive.

**Sweeps.** A sweep starts and stops smoothly, as half a cosine: at time t of a stroke of length T the joint is at `start + (stop - start) (1 - cos(π t / T)) / 2`, and the way back is its mirror. The largest acceleration is `π² |stop - start| / (2 T²)`, about a quarter more than speeding up and slowing down evenly would take.\n\n**Speed.** The motion is worked out once for all samples, so `speed` and `stroke_time` take one value and a spread on them is refused. Inertia forces go with the square of the speed, so one factor on the loads cannot stand for it. Run the lowest and highest speed as two cases.

**Load schedules.** A `[[load]]` acts at its full size all cycle unless it has a `schedule`: pairs of [fraction of the cycle, factor on the load], such as `[[0, 0], [0.5, 0], [0.5, 1], [1, 1]]` for a load that acts only in the second half. The fractions run from 0 to 1 and must not fall. The factor runs in a straight line between pairs and holds its first and last value outside them; two pairs at one fraction make a step. A cycle here is one turn of the driven joint, or for a sweep one stroke out and one back, so with gears it repeats with every turn of the drive. 0 is the start of the sweep, or for `speed` the pose drawn in the design. The loads are taken at the solver's steps, and there are enough of them for every peak (see Schedules below).

**Gears.** The ratio comes from the teeth. Where the design also ties two of the joints with a `follows`, the two ratios are compared, and a difference of more than 1% or of sign is an error. This covers joints that mesh with each other and trains whose gears all turn on one part. The pitch circles share the real distance between the shafts, and the tooth force acts at the operating pressure angle α_op:

```
cos α_op = cos α * made_for / apart          α_op = 0 if that is 1 or more
made_for = m (z_a + z_b) / 2,  or m |z_b - z_a| / 2 with a ring gear
```

A note appears if the distance is off by more than 0.05 m (m the module). Shafts that are more than about 1 degree from parallel are an error: only spur gears can be solved. Parts whose design has gear teeth but that no `[gear.NAME]` uses are listed as not assessed.

**Friction.** It acts at joints with an interface, a friction value and the sizes needed. A note names the joints left without.

| Joint | Friction torque or force |
|---|---|
| plain pin | d/2 * ( mu / sqrt(1 + mu^2) * (\|F_end1\| + \|F_end2\|) + mu \|Fz\| ); on a joint that also slides, a moment and a force (see Rubbing speed) |
| slider | mu (\|F_end1\| + \|F_end2\|) |
| rolling bearing | mu Fr d/2 |
| power screw | \|Fz\| dm/2 * (tan(phi + λ) - tan λ) raising, (tan(phi - λ) + tan λ) lowering |

A power screw's Fz here is the thread force, one term for each nut. Here λ = atan(lead / (π dm)), phi = atan(mu / cos 15°) and dm = d - pitch/2, the pitch diameter. Without `length`, the radial force replaces the two end forces. Friction adds to the loads that cause it, so there can be more than one balance. The one taken is the one reached as friction grows from zero. If that path runs away first, the step is jammed. Near a reversal the friction is eased to zero.

**Loads that equilibrium does not fix.** Where the split between joints depends on stiffness, each joint's stiffness is varied from 1/3 to 3 times in 16 draws, besides the nominal draw with all alike. The solver reports for each joint the largest change as a share of the joint's peak load, capped at 100%. Above 2% the result carries a note.

## Bevel gears

A gear pair whose shafts are not parallel and have no `worm_diameter` is a straight bevel pair. The axes must cross, at any angle, and each joint sit on its own gear's side of the crossing. `module` is that at the large end of the teeth.

```
tan ga = sin S / (zb / za + cos S),   gb = S - ga        S: angle between the shafts
R = m za / (2 sin ga),   mm = m (1 - b / (2 R))           the module half way along the face
Wr = Wt tan a cos g,   Wa = Wt tan a sin g                on each gear, with its own g
```

The force acts at the middle of the face on the pitch cones, so each shaft gets its radial and axial push. Bending, flank stress, wear and heat are those of the spur gear on the back cone (Tredgold): z / cos g teeth of module mm. Left out: spiral teeth (not assessed), mounting errors, whether the cone apexes meet as drawn, and the AGMA rating factors. Without a face width the force is taken at the large end. Over b = R / 3 a warning is given.

Sources: Shigley ch. 13 and 15; a worked example that the test follows, https://gennonotes.github.io/EMEC-4438/EngDes2-W12.pdf .

## Worm and wheel

A gear pair with `worm_diameter` is a worm (gear a, `teeth_a` starts) and a wheel (gear b). The shafts are square to each other and pass by. `module` is the wheel's (the worm's axial one), `pressure_angle` the normal one, `hand` right or left.

```
tan g = za m / d1                          lead angle
W = Wt / (cos a cos g - mu sin g)          normal force, worm driving; Wt on the wheel
efficiency = (cos a - mu tan g) / (cos a + mu / tan g)
sliding = w1 d1 / (2 cos g),   lost = mu W x sliding
the wheel cannot turn the worm if  mu >= cos a tan g        (with must_hold = "yes")
wheel bending = Kv Wt / (b m cos g Y(z2))
wear depth per cycle = k W x sliding distance / (z2 b 2 m / cos a)
```

Friction is part of the force between the teeth that the load solver works with, so the motor's torque, the bearing loads and a worm that must be driven downwards all come out of it. The solver uses the nominal friction figure; without one the drive is not passed. A wheel that drives a self-locking worm has no motion to solve. Heat is the whole friction loss against the surfaces of wheel and worm in open air; a metal wheel is allowed 90 degC. Not assessed: the wheel's flank pitting life, and wear of hard metal wheels. Not checked: the worm's thread and its bending, and that the drawn teeth fit (only the distance of the shafts). Friction at rest and under vibration differs; a worm is not a brake.

Sources: efficiency and self-locking, https://roymech.org/Useful_Tables/Drive/Worm_Gears.html ; forces, Shigley ch. 13 and 15.

## Belt and chain drives (`[belt.<name>]`)

For two turning joints on parallel shafts where one `follows` the other and they turn the same way (an open drive). Sizes: `type` (flat, v, toothed or chain), `joint_a`, `joint_b`, `diameter_a` (pitch diameter at joint a; the `follows` ratio gives the other), `tension` Ti in each run at rest, `friction` mu, `groove_angle`, `strength` (breaking load) and `tooth_force`.

```
sin b = (ra - rb) / C                    lean of the straight runs
T1 - T2 = driving force Fe               solved with the joint loads
T1 + T2 = 2 max(Ti, |Fe| / 2)            a run cannot push
slip, flat:  T1/T2 = exp(mu (pi - 2 |b|))
slip, V:     T1/T2 = exp(mu (pi - 2 |b|) / sin(groove / 2))
reserve (slip)  = 2 Ti (ratio - 1) / ((ratio + 1) Fe)
reserve (break) = strength / T1
reserve (teeth) = tooth_force / Fe
```

Both runs pull on both shafts along their own lines, so the forces and moments close and follow the shafts if they move. Assumed where not given: mu 0.3 (0.25 to 0.5) for a flat belt; for a V belt an effective 0.5123 (sampled 0.45 to 0.5123), the Gates figure used in Shigley ch. 17, which already holds the wedging in the groove (0.3 over sin 19 degrees would give 0.92, and is not taken); a 38 degree groove where a V belt's own friction is given; and no tension for a chain. A flat, V or toothed belt without `tension` is not assessed. A belt or chain whose breaking load is under 7 times the tight pull is not passed: fatigue may decide there, and it is not worked out (for belts the factor is this program's own choice, taken over from chains). Left out: the belt's weight at speed, its stretch, wear and flex cracking, chain wear, and the unevenness of a chain on few teeth. Idlers and tensioners are not modelled, so a drive with one has a different wrap.

Sources: Shigley ch. 17; capstan rule and V grooves, https://mechanicsmap.psu.edu/websites/7_friction/7-7_belt_friction/beltfriction.html ; factor 7 for chains, https://www.iwis.com/en-en/expertise-technology/testing-analysis/drive-systems-testing/tensile-strength .

## Run-up and impact

`dynamics.py` follows the same mechanism through time: the loads are given and the motion is found. The solver above is not changed by it. Typical values only; parts and joints are stiff, with no play.

- **Steps.** [Semi-implicit Euler](https://en.wikipedia.org/wiki/Semi-implicit_Euler_method). The free motions are those the joints allow; friction and loads against the motion are impulses no larger than they can be, so a joint sticks until overcome. The run is repeated with half the step, and the report says how far the peaks moved. Above 2% it says they are rough.
- **Motor.** Torque falls [in a straight line](https://hades.mech.northwestern.edu/index.php/Brushed_DC_Motor_Theory) from stall to nothing at the no-load speed; driven backwards it gives no more than at stall. A servo or a sweep has no run-up of its own. The rotor's inertia is counted only if given. Without it, the first jolt of a motor far stronger than its load is left out of the peaks, as its size cannot be known.
- **Joint forces.** Teeth (spur and helical) and the two runs of a belt or chain load the shafts through the same formulas as in the solver above, and the program is tested to give the same figures both ways. A belt or rack known only as a `follows` has no known force: the run says that it is missing.
- **What arrives.** A weight meets a part along gravity on a spring and damper that only pushes, while the drive is held. For a part that is held still and no damping the peak is [1 + sqrt(1 + 2h/δ)](https://www.mechref.org/mf/Impact) times the weight, δ being the sag under the weight at rest, and the program is tested against this. The stiffness of a part itself is not worked out.
- **End stop.** A spring and damper on one joint's angle or travel.
- **Checks at the peak.** The strength checks for a single overload are run again at the steps where a force, moment or push is largest. No fatigue or wear is taken from them.

## Belts, chains and racks without their sizes

A `follows` between two turning joints, or between a turning joint and a slide that runs across its axis, passes a torque on but says nothing of pulleys or a pinion. The force that carries it, and the pre-tension of a belt, load the bearings on both sides and cannot be worked out. On each side the bearing or guide in line with the tied joint, and a shaft or link there, is listed as not assessed. A result there that fails in more than 5% of samples all the same is kept, with a note. So is the motor's stall check where those bearings add friction. The confidence is then never "clear". Joints in line that turn alike (ratio 1) count as one shaft, and need no force.

To have a side of a belt or chain assessed, give the drive a `[belt.<name>]` table. For a rack or a drum, give the force as a `[[load]]` on the part with `pull_of = "<the joint that follows>"`. Two slides tied to each other are not looked at.

A load `against_motion` at a point that never moves, or a moment on a part that never turns, has no direction. It stops the run with a message, so that it is never left out of the results.

## A joint that carries no load

A safety net for loads that are lost on the way. A pin, bearing, guide or press fit is listed as not assessed if it carries no force or moment across it at any time, but something should load it: a torque or drive force passes through it, or a `[[load]]` is typed on the part that moves on it. Its passing results are left out and the confidence is not "clear". A joint with neither, such as an idler that nothing touches, is taken to be unloaded and is not mentioned. The bearing of a screw is not looked at, as two nuts that push against each other rightly leave it unloaded. A shaft under a pure couple is listed too: on paper its bearings carry nothing, but a real torque mostly comes from a force at a radius, and that force loads them.

## Joints from SolidWorks mates

`solidworks/beachmark3d-mates.swb` is a macro that writes `<assembly>.mates.json`. **It has not been run in SolidWorks**: it was written from the API help ([mate entities](https://help.solidworks.com/2018/english/api/sldworksapi/Get_Mates_and_Mate_Entities_Example_VB.htm), [macro types](https://www.codestack.net/solidworks-api/getting-started/macros/types/)), whose pages could be read only in part. The reader has been tested on files written as the macro should write them.

The file: `{"format": "beachmark3d-mates", "version": 1, "solidworks", "assembly", "components": [...], "mates": [...]}`. A component: `name`, `file`, `suppressed`, `fixed`, `transform` (16 numbers of IMathTransform: rotation by rows of axis images, then translation in m), `material`, `mass` (kg), `volume` (m3); a sub-assembly has `assembly` and `flexible` instead. A mate: `name`, `type` (swMateType_e), `suppressed`, `entities` of `component`, `kind` (0 point, 1 line, 2 circle, 3 plane, 4 cylinder) and `params` (point in m, direction, two radii), with `minimum` and `maximum` for distance and angle mates and `ratio` for gear mates.

- Each mate stops some motions of one part against another; the motions left to a pair give the joint (turning, sliding, both, ball, none). Concentric with a coincident face is turning.
- A round pin that can only spin in one part is taken as held there, in the part the shapes say where they say one.
- Read: coincident, concentric, parallel, perpendicular, distance, angle, width, lock, hinge. Named and not turned into a joint: slot, tangent, gear (its ratio is given), cam, rack and pinion, screw and every other kind.
- Assumed: entities are given in the axes of the assembly (if more cylinders fit in the component's axes, those are used). The numbers of mate types 11 to 13 are not confirmed by what could be read.
- An axis that lies on no round face of both parts, or a kind that differs from what the shapes say, is marked to be asked.
- A material is taken only where its name means one material of the library. A mass is taken only where the part has a material in SolidWorks and its volume agrees within 1% with the STEP file.
- Limits of a distance mate become the travel of a slide. Angle limits are named and not taken over, as their sense cannot be told from the mate.

## The bench test of a bush (`compare-test`)

`experiments/bush_wear/` is a rig to build; `weartest.py` puts the growth of the bore up and down
beside the predicted 5, 50 and 95 % wear depth, taken as growing evenly with running time. No
running-in, creep, moisture or out-of-round print is in the model. A reading is taken as good to
0.03 mm; less wear than 0.06 mm is called too small to read. The wear rate that a result stands
for is the table value scaled by measured over typical depth (Archard's law is linear in it).

## Weigh it against SolidWorks

For each imported part: the volume read from the STEP file (the divergence theorem over its triangles, only where every face was read) and that volume times the density of the chosen material, beside what SolidWorks gives. Volumes within 1% are "the same shape". With a mass alone, a difference of more than 1% may be the density or the shape, and the density it would mean is shown. It changes no result.

## Ranking

Results of the kind `works` are not ranked. A failure happens in a sample if its reserve is below 1. The first in a sample is the one with the fewest cycles, then the lowest reserve. In a sample where nothing fails, the one with the lowest reserve takes its place. The nominal case is left out of all shares, unless it is the only one.

**Lead share** is the share of all samples in which a failure comes first, on the likelier side. If something fails in at least half of the samples, only those where something fails are counted for it. Otherwise only those where nothing does. So the shares add up to the share of samples on that side. Failures are ordered by lead share, then by the share of all samples in which they fail, then by median reserve. Ranges are the 5th, 50th and 95th percentiles.

**Confidence.** Let "sure" be the larger of the share that survives and the share in which something fails.

In the table, the lead share is divided by "sure": it is the share within the likelier side.

| Level | Sure | And, if something fails in at least half |
|---|---|---|
| clear | at least 0.9 | lead share at least 0.7 |
| leaning | at least 0.65 | lead share at least 0.45 |
| too close to call | below 0.65 | lead share below 0.45 |

The lower of the two levels applies. With no samples it says "nominal values only". When sure is below 0.65 the verdict says it could go either way. When the lead share is below 0.45 it names the second failure too. These levels are judgement.

**Time.** The time in the verdict is the median over the samples in which the failure it names comes first, so samples in which it never happens do not enter it. The JSON gives it as `first_after`, with its 5th and 95th percentiles. Every report gives that failure's row the same time, and keeps the median over all samples as `life.overall` in the JSON. The other rows give the median over all samples.

**Influences.** For each input, the outcomes (which failure leads, and whether any fails) of the third of samples with the lowest values are compared with the third with the highest. A difference counts only if it is larger than in 200 random shuffles.

## Trial of suggested changes

`trial.py` puts each suggested size into the mechanism, solves the loads again and runs every check again, all at nominal values.

- A screw diameter is tried at up to three standard sizes from the suggested one upward. Other sizes are tried as suggested, then further the same way, until the reserve reaches 97% of 1.5.
- No size is offered that nobody would make. A length is at most 4 times the diameter of its joint, a face width 16 modules, a pin no wider than an eye around it, an eye width or edge 4 times its pin, and any other size 4 times, or a quarter of, what it is now. The motor's torque or force has no limit. Where the reserve cannot be reached within the limit, the report says that no size alone is enough and how much would be needed.
- A face width is given to every mesh that shares a row of teeth with the one named, as one wheel cannot have two widths.
- If that overshoots 1.8, a size nearer the present one is looked for (not for screws).
- A suggestion is dropped if it does not raise that failure's reserve by a tenth, if it lowers the weakest reserve of all failures by more than 1%, or if it cannot be solved.
- The result says how far the reserve rose, whether that is enough on its own, and names another failure the change brings below 1.5 (and at least a tenth down).
- Suggestions are given for the first three failures in the ranking that have one that works, looking no further than the first eight.
- Advice without a size, such as grease, is not tried.
- A new module makes the wheels larger, so the shafts must be further apart, and the result says how far. The design's shafts are not moved: the tooth force is scaled to the new base circle and the other loads are left as they were. Meshes that share a wheel get the new module together.
- A new screw lead also changes how far the nut travels in a turn, with the drive left as it is. A lead finer than the pitch is tried as a single-start thread. A new module names any other mesh between the same two shafts, which needs the same distance.

A new size does not change a part's mass or inertia.

## Sweeps, the best value and the map

`sweep.py` changes one value, a size of a part or a figure of the setup, and runs every check again at each. All of it is at **typical values**: no spread is drawn, so a curve looks surer than the results are. Nothing here says that nothing fails, only that what was checked stays above 1×, and what was not assessed is said with the answer. The app then looks whether parts run into each other: first at the value it recommends, then at the ends of the range, then at the rest while you wait, and it says which values it looked at. The command line has no shapes of the parts and does not look. A test at the chosen value answers both.

**Why its figure differs from the test's.** The test gives the median of its samples (400 in the app); the study takes every input at its typical value, because sampling each point costs four to eight times as long. The two differ, by up to a quarter in the examples. Where they do, the study says both beside its answer.

- Each value is read, solved and checked as a test does it for its nominal case, so the present value gives the same numbers. In the app the parts are weighed again at each size; `beachmark sweep` keeps the weights that the setup file holds, and says so.
- A value that cannot be made or solved is a gap in every line, with the reason. A result that is not assessed at a value has no point there, and is never drawn as holding.
- The lines drawn are those among the two lowest at any value, six at most. Copies that come out the same everywhere are one line.
- "From 11.5 mm every failure that was checked stays above 1×": between two values each reserve is taken as straight on log scales of both, and the figure is where the last line below 1 passes it. The change of the weakest is found the same way, where two lines meet. "More gains nothing" means the lowest reserve rises by less than 5% from there to the end of the range.
- **Best value.** Seven values over the range, then halving between the last that falls short and the first that reaches the reserve asked for, down to about a hundredth of the range. It reports only values it has tested. A window narrower than a sixth of the range between two of the first seven can be missed.
- **Map.** Seven values each way, one cell for each pair that was tested. Nothing is worked out between them: a line along the edge of two cells says that 1×, or 1.5×, is passed somewhere between those two, and no more. The sentence with the map does take each reserve as straight on log scales between two values, as for a curve.
- **Materials** (app only). One part, with its copies, is given each material of the table in turn and tested; its mass follows the density. Materials named for a joint or a gear pair in the setup stay as they are. A material for which more could not be assessed than for the others is never named as the best.
- While a chart is pointed at, the app draws the parts at that size. A size that moves parts is not drawn, and the app says so.

`beachmark sweep main.asm.txt loadcase.toml rod.thick 6 24 --csv out.csv`, with `--at-least 1.5` to search (`--only crank_pin` judges one place) or `--against drive.speed 30 120` for a map.

## Several jobs for one machine (`[case.<name>]`)

```toml
[case.climbing]
share = 0.3                       # or hours = "60 h", in every job
drive = {speed = "30 rpm"}        # what differs from [drive]
load.work.force = "60 N"          # the load called work; `off = true` leaves it out

[case.cruising]
share = 0.7
```

A job may change the drive, the loads (a new name with a `body` adds one) and `ambient`, `runs_for`, `rests_for` and `starts` of the duty. Shares add up to 1. Each job is solved and checked by itself for the whole running time wanted, with the same samples of every input, and each failure is then joined:

| Failure | Rule |
|---|---|
| Wear | Depths add up by the hours of each job (Archard is linear): 1/t = sum of share/t_job |
| Fatigue | Miner's sum, 1/t = sum of share/t_job; reserve = (sum of share r_job^-m)^(-1/m), m the slope of the S-N line |
| Bearing life | The same with m = 3 (balls) or 10/3 (rollers), which is the equivalent load over the jobs |
| Overload | The worst job, those with no share too |
| Heat, and whether it works | The worst job that has a share |

Source: Miner's rule, https://en.wikipedia.org/wiki/Fatigue_(material) ; mean equivalent load of a bearing, https://www.jtekt.co.jp/products/bearing/en/support/bearing-knowledge/5-4000.html (its equations are pictures there and were not read). Checked by hand sums in `tests/test_cases.py`.

Limits: Miner's rule takes no account of the order of the loads. With a mean stress the joined fatigue reserve is close, not exact; the running time is the sum as written, and the reserve is kept on the same side of 1. A job with a steady stress does no harm and only sets a limit of its own on the reserve. The swing from the load of one job to that of the next is not counted, since how often the machine changes job is not said: where the jobs differ in load or way, it is listed as not assessed. Heat is that of the job run by itself: heat left over from the job before is not carried. Changes are not tried, another way down is not tried, and parts are tried against each other in one job's motion only. The motion and the loads shown are those of the job with the largest share.

## Starts and stops (`[duty] starts`)

The number of starts in an hour of running; with `runs_for` and no `starts`, one for each run. Each is one stress cycle from the stress at rest (none; a screw keeps its preload) to the highest and lowest of the running machine, on the Goodman and Basquin lines of the fatigue check, added to the damage of running by Miner's rule, at each point of the part. A part whose stress is steady while it runs has no other swing.

Assumed: the whole load goes off when it stops (a weight that stays on would make the swing smaller), and a start puts no more on the parts than running does. What a stalled motor can put on them is not counted here. Gear teeth and bearings get nothing more.
## Standard parts, your own materials and your printer's fit

**Bearings in the parts table** (`data/parts.toml`): C and C0 are the lower of the figures of NSK (https://www.nsk.com/engineering/6000-dgbb-sr.html and its deep groove tables) and Koyo (https://koyo.jtekt.co.jp/en/products/detail/print.php?pno=608), and the speed is the lower of their grease limits, all read on 28 December 2026. "Which bearing lasts" runs the bearing life and static checks above once for each bearing, with every input at its typical value: a bearing lasts when its L10 life reaches the hours, C0 holds the largest load and the joint does not turn faster than the grease limit. It is a choice by rating, not a check of fits, seals or housing. Screws (ISO 261, 4762, 4032), dowel pins (ISO 8734), bronze bushes and round bar give sizes only.

**A material of your own** is a material of the table with the figures you typed put over it. A typed figure with no limits of its own is taken as uncertain, in share, as the figure it replaces; everything else, friction and wear against other materials included, stays that of the copied material. Figures for printed parts should be measured on printed pieces.

**The printer's gauge** is one 8 mm pin and seven holes 0.05 to 0.5 mm over, printed flat. The clearance your printer loses lies between the largest hole that held the pin and the smallest that let it turn; the middle is taken. It speaks for round holes printed upright, with that material and those settings. A printed pin gives the loss with both sides printed, a metal rod that with one side printed. It replaces the usual assumption in "Can it turn or slide freely?", sliders included.

## Mechanisms drawn in the program

The motion shown while drawing comes from the drawn pose: every pin holds two places together, a slide holds a block on its line, and gears turn as the ratio of their teeth. It is followed round in steps of 5 deg. Where no step can be taken, the motor cannot go right round and is set to swing between the two ends instead. For a four-bar this is said with [Grashof's rule](https://en.wikipedia.org/wiki/Four-bar_linkage): the shortest and longest bars together must not exceed the other two together.

Assumed in the files written: printed pins 0.4 mm smaller than their bores, pins held on one side only, a wear limit of 0.3 mm, and, for a shaft in two ball bearings, a mild steel 8 mm shaft in 608 bearings (C 3.45 kN, C0 1.37 kN, f0 12; take the figures of the bearing you buy). Motor torque, running time and loads are written only when given. Parts are put in layers by their outlines in plan view over the motion; the app's own clash check on the solids is the second look. Pins have no retaining heads, so how the parts are held on along their pins is not drawn or checked.

## Targets (`[target]`)

A target of reserve and share holds when at least that share of the samples have every checked
failure at or above the reserve, all in the same sample. It is never met while anything is not
assessed or only part worked out; it is not met if what was checked already falls short, unless
a load is left out. A failure that rests on an unconfirmed guess can only make it "can't say".
Mass targets take the typical masses, without their spread. Printed parts are those whose
material is a printed one. This counts results and adds no physics, so it has no source; the
tests count the shares by hand.

## What is not checked at all

Nothing below appears as a failure. Most of it is not listed as "not assessed" either.

**Heat and time**
- Tooth root and flank temperature of gears by VDI 2736. Only the mean rise of a plastic gear is found.
- Heating of rolling bearings, screws, press fits and cam contacts.
- Loss of strength or stiffness with temperature.
- Creep, except the single relaxation factor of a press fit in a plastic hub.
- Ageing, moisture, UV and chemicals.

**Dynamics**
- Impact, shock, backlash, vibration and resonance.
- Motion driven by a cam. Cam joint loads are reported as not assessed.

**Pins and sliders**
- Stress concentrations on pins.
- Wear of the slider rail.
- Pressure, wear and heat on the thrust faces of a pin.
- The hole or wall that holds the pin, other than by the link eye checks.
- Speed limits of bearing materials, beyond the note with the PV check.
- Layer strength of a printed pin, bush or slider.

**Screws and fits**
- Crushing under the head, head pull-through, joint separation and slip of clamped parts.
- The screw's own thread stripping.
- A power screw's thread strength, and fatigue of its core.
- Fretting of a press fit.
- Glue, welds, snap fits, keys and splines.

**Gears**
- Pitting life and scuffing. Metal flank wear, except bronze.
- Helical, bevel and worm gears.
- Rim, web and hub of a gear.

**Parts**
- Stress concentrations at link holes, steps and corners.
- Deflection and stiffness.
- Any part not given as a `link` or `shaft`. Plates, brackets and frames can only be approximated as bars.

**Limits of the load case and the loads**
- A load acts at a point that moves with its part. A force at a point fixed in the world, such as a cord over a pulley, has to be given as a force plus a moment.
- The motor's own bearings cannot be described.
- Two coaxial bearings share a little of a tilting moment, which the bearing checks then leave out.
- There is no lubrication option for gears.
- The eye fatigue check has no surface factor and misses a sideways load that reverses.
- The thrust faces of pins are not assessed.
- Many table values are judgement. They are tagged so in `materials.toml`.

These are listed in the results as not assessed: moving joints with no interface, cam joints, fixed joints with no screw or press fit, fits with no sizes, parts not checked for strength, toothed parts that no gear mesh uses, and features of the design that could not be used.

## Sizes on the drawing sheet

Overall sizes are the extents of the drawn triangles along the view's axes, and a diameter is that of a circle of sharp edges on a joint's axis. Both are checked against boxes and rings of known size (`tests/web/sheet.test.mjs`, `drawing.test.mjs`). They say what was drawn, not what a print will measure, and carry no tolerance.
