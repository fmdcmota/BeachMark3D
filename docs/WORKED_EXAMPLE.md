# Worked example: a slider-crank by hand

This works the sample in `examples/slider_crank` by hand, from the joint forces to the ranking. The last section compares every number with the program. `tests/test_worked_example.py` fails if they drift apart by more than 0.5%.

## 1. The machine

A motor turns a crank. The crank pushes a ram against a 30 N press force through a connecting rod.

| Quantity | Symbol | Value | From |
|---|---|---|---|
| crank throw | r | 15 mm | CAD |
| rod length between pins | L | 60 mm | CAD |
| main bearing: diameter, bush length | d0, b0 | 8 mm, 16 mm | CAD, load case |
| crank pin and wrist pin: diameter, bush length | d1, b1 | 5 mm, 8 mm | CAD |
| guide: width, length | w, g | 16 mm, 30 mm | CAD |
| rod section | | 10 mm x 8 mm | CAD |
| press force, always against the motion | F | 30 N | load case |
| speed | n | 60 rpm, so ω = 2π rad/s | load case |
| motor: Pololu 37D 70:1 12 V, stall torque | | 27 kg·cm = 2.648 N·m | [its maker](https://www.pololu.com/category/116/37d-metal-gearmotors), read 28 December 2026 |
| its speed with no load | | 150 rpm | the same |
| what its gearbox takes: all the time, for a moment | | 10 and 25 kg·cm = 0.981 and 2.452 N·m | the same |
| wanted life | | 200 h = 720,000 cycles | load case |
| wear allowed in each joint | | 0.3 mm | load case |
| friction, PLA on steel, dry | μ | 0.40 (0.11 to 0.55) | material table, a judgement within published values |
| heat conductivity of PLA | kc | 0.13 W/(m·K) (0.11 to 0.2) | material table |
| cooling by still air | h | 10 W/(m²K) (5 to 25) | assumed by the program |
| wear rate, PLA on steel, dry | k | 7e-5 mm³/(N·m) = 7e-14 m²/N (1e-5 to 1e-3 mm³/(N·m)) | material table, a judgement near a published median |

Left out here: weight and inertia. The ram has a mass of 5.4 g. Its largest acceleration is about r ω² (1 + r/L) = 0.74 m/s², which needs 0.004 N. That is nothing beside 30 N. The program includes both.

## 2. Geometry

Let θ be the crank angle from the line of the guide, and φ the angle of the rod to that line. Both ends of the rod must be at the same height above the line:

```
L sin φ = r sin θ
φ = asin( (r/L) sin θ ) = asin( 0.25 sin θ )
```

Differentiate for the speed of the rod's turning:

```
cos φ dφ/dt = 0.25 cos θ ω
dφ/dt = 0.25 ω cos θ / cos φ
```

The ram is at x = r cos θ + L cos φ. Differentiate, then use L sin φ = r sin θ:

```
v = -dx/dt = r ω sin θ + L sin φ dφ/dt
  = r ω ( sin θ + tan φ cos θ )
  = r ω sin(θ + φ) / cos φ
```

The joints rub at the relative speed of their two parts:

```
main bearing   ω                 crank against frame
crank pin      ω + dφ/dt         the rod turns the other way to the crank
wrist pin      |dφ/dt|           rod against ram
guide          v
```

## 3. Forces without friction

The rod carries force at its two pins only, so the force S lies along the rod. Balance the ram:

```
along the guide    S cos φ = F         S = F / cos φ
across the guide   N = S sin φ         N = F tan φ
```

The crank torque is the moment of S about the main bearing. The arm is r sin(θ + φ):

```
T = S r sin(θ + φ) = F r sin(θ + φ) / cos φ
```

This is F v / ω, as energy requires. At θ = 77.5°, near the peak:

```
sin θ = 0.97630           φ = asin(0.24407) = 14.127°
S = 30 / 0.96976 = 30.94 N
N = 30 x 0.25168 = 7.55 N
T = 30 x 0.015 x sin(91.627°) / 0.96976 = 0.4638 N·m
```

Check over a full turn: the work done is F times 4r, so the mean torque is 30 x 4 x 0.015 / 2π = 0.2865 N·m.

## 4. Forces with friction

**Friction in a pin.** In a loose bush, the contact point climbs until the total force acts at the friction angle, where tan(angle) = μ. The force then passes the pin centre at a distance ρ, the radius of the friction circle:

```
ρ = (d/2) sin(atan μ) = (d/2) μ / √(1 + μ²)
μ / √(1 + μ²) = 0.4 / 1.07703 = 0.37139

ρ0 = 4.0 mm x 0.37139 = 1.4856 mm      main bearing
ρ1 = 2.5 mm x 0.37139 = 0.9285 mm      crank pin and wrist pin
```

A pin that carries a force Q resists turning with a torque ρ Q.

**The rod.** Let Qx (along the guide) and Qy (across it) be the force between rod and ram, with Q = √(Qx² + Qy²). The crank drags the big end of the rod round with it, with torque ρ1 Q. While θ < 90° the wrist pin resists the rod's turning in the same sense, so both torques add. Past 90° the rod swings back, and the wrist torque changes sign. Take moments on the rod about the crank pin:

```
Qy L cos φ = Qx L sin φ + ρ1 Q ± ρ1 Q          (+ below 90°, - above)
```

**The ram.** Guide friction μN acts against the motion, together with F, and N = Qy:

```
Qx = F + μ Qy
```

Q appears on both sides, so repeat the two equations until they settle. At θ = 77.5°, starting from the values without friction, with (ρ1 + ρ1)/L = 0.030949:

| Pass | Qy = (Qx sin φ + 0.030949 Q) / cos φ | Qx = 30 + 0.4 Qy | Q |
|---|---|---|---|
| start | 7.551 | 30.000 | 30.936 |
| 1 | 8.538 | 33.415 | 34.489 |
| 2 | 9.511 | 33.804 | 35.117 |
| 3 | 9.629 | 33.852 | 35.194 |
| 4 | 9.643 | 33.857 | 35.204 |
| settled | 9.645 N | 33.858 N | **35.205 N** |

**The crank.** Take moments about the main bearing. The rod's force has two parts, each with its own arm, and the crank pin and main bearing add friction:

```
T = Qx r sin θ + Qy r cos θ + ρ1 Q + ρ0 Q
  = 33.858 x 0.015 x 0.97630        0.4958
  +  9.645 x 0.015 x 0.21644        0.0313
  + 0.0009285 x 35.205              0.0327
  + 0.0014856 x 35.205              0.0523
  = 0.6121 N·m
```

Friction has raised the peak torque from 0.464 to 0.612 N·m, by 32%.

**Round the cycle.** The same steps every 30° give the table below. On the way back the press force and the rod's tilt both change sign, so the second half turn repeats the first.

| θ | φ | Q (N) | Qy (N) | (dφ/dt)/ω | T (N·m) |
|---|---|---|---|---|---|
| 0° | 0° | 30.391 | 0.941 | 0.2500 | 0.0875 |
| 30° | 7.181° | 32.413 | 5.045 | 0.2182 | 0.3839 |
| 60° | 12.504° | 34.464 | 8.500 | 0.1280 | 0.5808 |
| 90° | 14.478° | 34.954 | 9.261 | 0 | 0.5899 |
| 120° | 12.504° | 33.720 | 7.301 | -0.1280 | 0.4543 |
| 150° | 7.181° | 31.842 | 3.980 | -0.2182 | 0.2621 |
| 180° | 0° | 30.000 | 0 | -0.2500 | 0.0724 |

Simpson's rule on these seven rows gives the means over a half turn:

```
mean Q                    = (30.391 + 4(32.413 + 34.954 + 31.842) + 2(34.464 + 33.720) + 30.000) / 18
                          = 32.98 N
mean Q (1 + dφ/dθ)        = 33.02 N        the crank pin's force, weighted by its rubbing speed
mean T                    = 0.3986 N·m
```

## 5. Will the motor turn it?

```
torque left at 60 rpm = 2.648 x (1 - 60/150) = 1.589 N·m
reserve = 1.589 / 0.6121 = 2.60
```

A motor gives less the faster it turns: here in a straight line from 2.648 N·m at standstill to nothing at 150 rpm. It has three more things to pass, each a reserve of its own:

```
to start:     2.648 / 0.654 = 4.05        friction at rest is 1.25 times that in motion
stays cool:   0.25 x 2.648 / 0.399 = 1.66  a quarter of the stall torque, held all day
its gearbox:  0.981 / 0.399 = 2.46        and for a moment 2.452 / 0.612 = 4.0; the lesser counts
```

The quarter is [Pololu's advice](https://www.pololu.com/product/3255/faqs); Robotis says a fifth for [one of its servos](https://emanual.robotis.com/docs/en/dxl/x/xl320/). The stall torque itself is worked out by the maker from lighter loads and is not reached in use.

## 6. Are the pins and the rod strong enough?

**Crank pin, shear.** It is held on both sides, so each cut carries Q/2. The peak shear stress in a round section is 4/3 of the mean:

```
area = π/4 x 5² = 19.635 mm²
τ = 4/3 x (35.37 / 2) / 19.635 = 1.20 MPa      Q peaks at 35.37 N, near 75°
```

The pin is hardened steel. With a yield stress of 1500 MPa, its shear yield is 1500/√3 = 866 MPa. The reserve is 721.

**Crank pin, bending.** Each side of the crank is taken as half the bush length, 4 mm, with a 0.2 mm gap:

```
M = (Q/2)(side/2 + gap + b1/4) = 17.68 x (2 + 0.2 + 2) = 74.3 N·mm
σ = 32 M / (π d³) = 32 x 74.3 / (π x 125) = 6.05 MPa      reserve 248
```

**Crank pin bush, pressure.**

```
p = Q / (d1 b1) = 35.37 / (5 x 8) = 0.884 MPa
```

The table allows PLA 10 MPa, so the reserve is 11.3.

**Rod.** The section is 10 x 8 mm. The pin friction ρ1 Q = 32.8 N·mm also bends it:

```
direct    35.37 / 80             = 0.442 MPa
bending   6 x 32.8 / (8 x 10²)   = 0.246 MPa
total                              0.688 MPa      reserve against yield 51 / 0.688 = 74
```

The stress reverses in each turn. The table gives PLA 11 MPa at a million cycles with a slope exponent of 4.4, so at 720,000 cycles it stands 11 x (1/0.72)^(1/4.4) = 11.9 MPa. The fatigue reserve is about 17.

Nothing here is close to breaking. This machine will not fail by strength.

## 7. How fast do the joints wear?

**Archard's law** says that the volume worn away is k times force times sliding distance. Divide by area: the depth worn at a point is k times the sum of pressure times sliding distance there.

**Pressure in a bush.** Taken as p0 cos α over the loaded half. Its resultant must equal Q:

```
Q = ∫ p0 cos α · cos α · b (d/2) dα   from -90° to 90°   = p0 b d π / 4
p0 = 4 Q / (π d b)
```

**Crank pin.** The bush is in the rod, and the force always lies nearly along the rod, so the same spot is loaded all through a half turn. The return stroke pulls instead, and loads the opposite side. In a half turn the pin slides (d/2)π past each spot, because the swing of the rod cancels out:

```
depth per cycle = k · 4/(π d1 b1) · (d1/2) π · mean Q(1 + dφ/dθ)
                = 7e-14 x 31,831 x 0.0025 π x 33.02
                = 5.78e-10 m
cycles to 0.3 mm = 3e-4 / 5.78e-10 = 519,000 = 144 h
reserve = 144 / 200 = 0.72
```

The crank-pin bush would wear out before the 200 hours are up.

**Main bearing.** The bush is in the frame. The force swings through only 14.5° in each half turn, so again one spot takes nearly all of it:

```
depth per cycle = 7e-14 x 4/(π x 0.008 x 0.016) x 0.004 π x 32.98 = 2.89e-10 m
reserve = 3e-4 / 2.89e-10 / 720,000 = 1.44
```

**Wrist pin.** It only rocks, by 14.5° and back in each half turn. Add up Q times the change in φ from the table:

```
31.402 x 7.181 + 33.439 x 5.323 + 34.709 x 1.974 + 34.337 x 1.974 + 32.781 x 5.323 + 30.921 x 7.181
  = 936.3 N·degrees = 16.34 N·rad
depth per cycle = 7e-14 x 31,831 x 0.0025 x 16.34 = 9.10e-11 m
reserve = 3e-4 / 9.10e-11 / 720,000 = 4.6
```

The crank pin has the same size and force as the wrist pin, but it wears 6.4 times faster, because it turns fully while the wrist pin rocks.

**Guide.** Qy presses the same face on both strokes. The wrist pin's friction torque ρ1 Q tilts the ram a little, so one end of the guide carries more than half: E = Qy/2 + ρ1 Q/g. Adding up E times the ram's travel over a half turn, in fine steps, gives 0.1404 N·m. The pressure at that end is 2E/(w g):

```
depth per cycle = 2 strokes x k x 2/(0.016 x 0.030) x 0.1404 = 8.19e-11 m
reserve = 5.1
```

## 8. Do the joints overheat?

All the friction power turns to heat. In the crank pin:

```
power = ρ1 ω x mean Q(1 + dφ/dθ) = 0.0009285 x 6.2832 x 33.02 = 0.1927 W
```

It has two ways out. One is through the bush. Take the housing as a cylinder of 3 pin diameters. The heat first has to pass through the plastic, from the pin's surface to the outside, and then into the air from the curved face and the two end rings:

```
through the plastic   ln 3 / (2π kc b) = 1.0986 / (2π x 0.13 x 0.008)          = 168.1 K/W
outside area          3π d b + 2π d² = 377.0 + 157.1                            = 534.1 mm²
into the air          1 / (h x area) = 1 / (10 x 534.1e-6)                      = 187.2 K/W
bush side                                                                       = 355.3 K/W
```

The other is along the steel pin and through the crank's two cheeks that hold it. These are PLA as well, 4 mm each, so 8 mm together, and give another 355.3 K/W. The two paths are side by side, so together they make half of that:

```
rise = 0.1927 x 355.3 / 2 = 34.2 °C
```

PLA is allowed 50 °C and the room is at 25 °C, so 25 °C is available. The reserve is 25 / 34.2 = **0.73**. The crank pin overheats.

It does not do so at once. Say it covers 95% of the rise in 10 minutes. Then the rise after a time t is 34.2 x (1 - exp(-t / 200 s)), and it passes 25 °C at

```
t = -200 x ln(1 - 0.730) = 262 s, about 4 minutes
```

The main bearing makes 0.0014856 x 6.2832 x 32.98 = 0.308 W. Each of its two paths, 16 mm long, has 84.1 K/W of plastic and 62.2 K/W into the air, so it rises 0.308 x 146.2 / 2 = 22.5 °C. The reserve is 1.11.

This is a rough model. The size of the housing, the cooling by air and the 10 minutes are all judgement.

## 9. The ranking

Two reserves are below 1, and almost the same. Heat comes first because it takes minutes, and wear takes days.

| Failure | Reserve by hand | Program |
|---|---|---|
| **crank pin overheats** | **0.73, after 262 s** | 0.730, after 262 s |
| crank-pin bush wears out | 0.72, after 144 h | 0.721, after 144 h |
| main bearing overheats | 1.11 | 1.110 |
| motor stalls | 2.60 | 2.595 |
| main-bearing bush wears out | 1.44 | 1.446 |
| wrist-pin bush wears out | 4.6 | 4.580 |
| guide wears out | 5.1 | 5.085 |
| crank-pin bush crushed | 11.3 | 11.31 |
| rod cracks from fatigue | 17 | 17.4 |
| rod yields | 74 | 74.0 |
| crank pin bends | 248 | 248 |
| crank pin shears | 721 | 721 |

Peak torque: 0.6121 N·m by hand, 0.6123 N·m from the program. Mean torque: 0.399 N·m from both.

## 10. How sure is the first place?

Not very. The friction could be nearly 4 times lower than the value used, the cooling twice as weak or 2.5 times as strong, and the wear rate 7 times lower or 14 times higher.

Estimate how often the crank pin wears out within 200 h. On the low side, the wear rate's 5th percentile is 7 times below the middle. A normal distribution has its 5th percentile 1.645 standard deviations below the middle:

```
spread of ln k           ln 7 / 1.645   = 1.18
joint-to-joint scatter   ln 1.5 / 1.645 = 0.25
together                 √(1.18² + 0.25²) = 1.21

It fails if the wear is more than 0.72 times the nominal:   ln 0.72 = -0.33
z = -0.33 / 1.21 = -0.27          chance = 1 - Φ(-0.27) = 0.61
```

The program, which also varies the load, friction and sizes, says 58% for wear, and 58% for overheating too. Something fails in 82% of its samples. Overheating at the crank pin comes first in 51% of all samples, and wear at the crank pin in 22%. If the friction or the heat is lower than taken here, wear is what is left. So the answer is "most likely the crank pin, by heat", and not "certainly".

Two cheap measurements would settle more than any better stress calculation: the friction of this pin in this bush, and its temperature after ten minutes of running.

## 11. What to change

**Wear.** The depth goes as 1/(d b) times d, so the diameter cancels out and only the bush length helps. To reach a reserve of 1.5, make the crank-pin bush 8 x 1.5 / 0.72 = 16.7 mm long.

**Heat.** A longer bush, with cheeks that grow with it, has more plastic to pass through and more surface to cool. At 19 mm:

```
through the plastic   168.1 x 8/19                 =  70.8 K/W
into the air          1 / (10 x (895.4 + 157.1)e-6) =  95.0 K/W
rise                  0.1927 x 165.8 / 2           =  16.0 °C       reserve 25 / 16.0 = 1.56
```

So 19 mm deals with both, and the program suggests the same. A pair that rubs and wears less, such as a bronze bush, or grease, would do far more.
