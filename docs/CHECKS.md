# Failure checks

This is the reference for every check in `src/beachmark3d/checks`. It gives what is calculated, what is assumed and where it should not be trusted.

## Reading the results

**Load reserve.** The reserve of a failure is the factor by which the loads could be multiplied before that failure just happens within the wanted life. Below 1 it fails. Some checks do not follow this exactly:

| Check | What the reserve really is |
|---|---|
| Overload, wear, PV | A multiple of the load |
| Hertz checks | A multiple of the load. Pressure grows as the square root of load, so the stress ratio is squared |
| Bearing life | (life / wanted life)^(1/p), a multiple of the load |
| Fatigue | A multiple of both mean and alternating stress |
| Overheating | Allowed temperature rise / calculated rise |
| Drive stall | Motor effort / peak effort needed |
| Screw drives back | Friction slope / lead slope. Not a multiple of load |
| Friction jam | 0 if it locks, otherwise infinite |
| Hub split | Strength / assembly stress. The working load does not change it |

**Life.** Every failure also gets a number of cycles. A cycle runs until every part is back where it began: one turn of the drive, or one sweep out and back. Behind reduction gears it is as many turns of the drive as that takes, and the report gives the number. Wanted cycles = wanted life / period. Overload fails on the first cycle or never. Heat failures are placed at 10 minutes of running (never later than 0.99 of the wanted cycles). Lives are compared in running time. The failure with the fewest cycles comes first. When two fail on the first cycle, the lower reserve comes first.

**Spread.** A value with a range is drawn from a lognormal on each side of its nominal value. The low and high ends are the 5th and 95th percentiles. A value with no range is exact. The default is 1000 samples plus the nominal case. Figures shown with a result are for the nominal case.

**Not assessed is never a pass.** A check with a missing input is listed as not assessed, with what it needs. It could fail before anything in the ranking.

**These results compare designs. They do not certify them.** Table values for wear and friction are very uncertain. No safety factor or code of practice is applied.

**Suggested changes.** Sizes are suggested only when the nominal reserve is below 1.5. They aim at 1.5 using a simple scaling rule. Run the tool again to check them.

## Symbols and common rules

- F force, T torque, M bending moment, SI units throughout.
- Sy yield strength, Su ultimate strength, Sf fatigue strength (amplitude at 10^6 fully reversed cycles), m Basquin slope, E modulus, ν Poisson ratio.
- Material properties and friction and wear pairs come from the table in `src/beachmark3d/data/materials.toml`. Your own `friction` and `wear_rate` replace the pair values. Without a value the check is not assessed.
- **Wear rate** k is volume lost per force and sliding distance (mm3/N/m), for both surfaces together. A table value is shared by all joints with the same pair. Each joint also gets its own scatter of up to 1.5 times (5th to 95th percentile).
- **Tilting moment.** At a pin or slider of engaged length L, the radial force F and tilting moment M become two end forces, F/2 + M/L and F/2 − M/L. Several checks use F_eq = 2 × the larger end force. F_eq = F when nothing tilts.
- **Goodman and Basquin**, used by all fatigue checks:

```
amp  = |high - low| / 2
mean = max((high + low) / 2, 0)          no credit for compressive mean
allowed = min(Sf * (N / 1e6)^(-1/m), Su)  N = wanted stress cycles
reserve = 1 / (amp / allowed + mean / Su)
life    = 1e6 * (Sf * (1 - mean / Su) / amp)^m
```

There is no endurance limit: the Basquin line carries on falling. This is cautious for steel. Source not read, standard textbook form.

## All checks

"Id" is how the result is named. "Inputs" are what you must give, in addition to the materials named. Sizes that have defaults are not listed here.

| Id | Failure | Applies to | Kind | Inputs that must be given |
|---|---|---|---|---|
| `<joint>.bush_pressure` | bush is crushed by the pin | `plain_pin` | overload | d, length, bush |
| `<joint>.pin_shear` | pin shears | `plain_pin` | overload | d, length, pin |
| `<joint>.pin_bending` | pin bends | `plain_pin` | overload | d, length, pin |
| `<joint>.pin_fatigue` | pin cracks from repeated bending | `plain_pin` | fatigue | d, length, pin |
| `<joint>.bush_wear` | bush wears past its limit | `plain_pin` | wear | d, length, pin, bush |
| `<joint>.overheating` | bearing surface overheats | `plain_pin`, `slider` | heat | sizes, both materials |
| `<joint>.pv` | bush is past its pressure x speed rating | `plain_pin` | heat | d, length, bush with a PV limit |
| `<joint>.slider_pressure` | slider face is crushed | `slider` | overload | width, length, runner |
| `<joint>.slider_wear` | slider wears past its limit | `slider` | wear | width, length, runner, rail |
| `<joint>.bearing_life` | bearing raceway pits | `rolling_bearing` | fatigue | C, and C0 for ball bearings |
| `<joint>.bearing_static` | bearing is dented by the peak load | `rolling_bearing` | overload | C0 |
| `<joint>.thread_pressure` | nut thread crushes | `power_screw` | overload | d, lead, length, nut |
| `<joint>.thread_wear` | nut thread wears out | `power_screw` | wear | d, lead, length, screw, nut |
| `<joint>.screw_buckling` | screw buckles | `power_screw` | overload | d, lead, free_length, screw |
| `<joint>.drives_back` | load drives the screw back | `power_screw` with `must_hold = "yes"` | function | d, lead, screw, nut |
| `<joint>.screw_overload` | screw yields | `screw` | overload | d, screw |
| `<joint>.thread_strip` | thread strips | `screw` | overload | d, length, nut |
| `<joint>.screw_fatigue` | screw cracks in the thread | `screw` | fatigue | d, preload, screw |
| (never calculated) | screw works loose; screw bending | `screw` | reported only | none can help |
| `<joint>.press_slip` | press fit slips | `press_fit` | function | d, hub_od, interference, length, shaft, hub |
| `<joint>.hub_split` | hub splits | `press_fit` | overload | d, hub_od, interference, shaft, hub |
| `<mesh>.a_tooth_bending`, `b_tooth_bending` | tooth breaks off or bends | gear | overload | gear sizes, a, b |
| `<mesh>.a_tooth_fatigue`, `b_tooth_fatigue` | tooth cracks at the root | gear | fatigue | gear sizes, a, b |
| `<mesh>.a_tooth_surface`, `b_tooth_surface` | tooth face dents | metal gear | overload | gear sizes, a, b |
| `<mesh>.a_tooth_wear`, `b_tooth_wear` | teeth wear thin | plastic or bronze gear | wear | gear sizes, a, b |
| `<name>.surface_yield` | contact surface yields | cam contact | overload | force, r1, r2, width, a, b |
| `<name>.pressure` | plastic surface is crushed | cam contact with a plastic | overload | force, r1, r2, width, a, b |
| (never calculated) | contact fatigue (pitting) | cam contact | reported only | none can help |
| `<part>.yield` | part yields | `link`, `shaft` | overload | from, to, section, material |
| `<part>.fatigue` | part cracks from fatigue | `link`, `shaft` | fatigue | from, to, section, material |
| `<part>.buckling` | link buckles | `link` in compression | overload | from, to, section, material |
| `<part>.eye` | an eye of the link tears | `link` | overload | eye_width, edge, thickness, pin d |
| `drive.stall` | motor stalls | drive | function | motor_torque or motor_force |
| `drive.jam` | friction locks the mechanism | drive | function | none |

"Gear sizes" are teeth_a, teeth_b, module, pressure_angle and face_width. Teeth, module and pressure angle can come from the design.

## Plain pin (`type = "plain_pin"`)

Sizes: d pin diameter, L `length` of bush bearing on the pin. Roles: `pin`, `bush`. Options: `support` = `single` or `double`, `pin_fixed_to` = `parent` or `child`, `lubrication`.

If `support` is not given the pin is taken as held at one end. If `pin_fixed_to` is not given the child part holds the pin and the parent part is the bush.

The checks use pin and bush loads from the solver. They treat the bush length as the whole bearing length. They ignore the clearance in the contact shape.

### Bush pressure

```
p = F / (d L) + 6 M / (d L^2)      largest value over the cycle
reserve = p_allow / p
p_allow = the lower of pressure_limit and Sy of the bush
```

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

arm is M / F_eq from the bending check. F is taken in the frame of the part holding the pin. Each point gets the Goodman rule above with its own highest and lowest stress. One stress cycle is counted per mechanism cycle, or per turn if the joint turns more than once per cycle. The turns use the mean turning speed.

It leaves out stress concentrations (grooves, shoulders, circlips), surface finish, size effect, fretting and shear. Sf is used as given in the table. So it is optimistic for a notched or rough pin.

Source: source not read, standard textbook form.

### Bush wear

```
p(angle) = 4 F_eq / (π d L) * cos(angle - load direction),   over the loaded half
sliding speed v = |turning speed| d / 2
depth per cycle = k * max over the bore of sum( p * v * dt )
cycles = wear_limit / depth
```

| Assumed value | Default | Range |
|---|---|---|
| `wear_limit` | 0.1 d | 0.05 d to 0.15 d |

All the wear of the pair is put on the bush. Pin wear is not calculated. Running-in, debris, temperature and lubricant loss are left out. k is nearly constant only in steady wear, and table values can be wrong by ten times. With clearance the contact arc is narrower and the peak higher than this.

Source: Archard, https://en.wikipedia.org/wiki/Archard_equation ; wear rate scatter, https://www.igus.co.uk/plain-bearing/wiki/wear-resistance . The 4F/(πdL) peak follows from integrating the cosine distribution.

### Overheating

```
power = mean over the cycle of mu / sqrt(1 + mu^2) * (|F_end1| + |F_end2|) * v
area  = 3 π d Lh + 4 π d^2         a housing of diameter 3d and length Lh
Lh    = L for a plastic pin; L plus the length of pin held (side, or 2 side) for a metal pin
rise  = power / (h * area)
reserve = (max_temp of bush - ambient) / rise
```

| Assumed value | Default | Range |
|---|---|---|
| `h` | 10 W/m2/K | 5 to 25 |
| `side` (metal pins) | half the bush length | exact |
| `[duty] ambient` | 25 degC | 15 to 35 |

A steady heat balance through the outside of a small housing. Heat carried further along the pin and the parts is ignored. So is the thermal time constant: a short run may never get hot. An enclosed joint runs hotter. Flash temperature at the contact is not included.

Source: source not read, standard textbook form.

### PV

```
PV = mean over the cycle of (|F_end1| + |F_end2|) * v, divided by d L
reserve = pv_limit / PV
```

Without a `pv_limit` for the bush material this is reported as not assessed. It is a cycle mean, so it does not replace separate limits on peak pressure and speed. No speed limit is checked.

Source: source not read, standard textbook form. The limits are material data.

## Slider (`type = "slider"`)

Sizes: w `width` of the sliding faces, L `length` guided. Roles: `runner` (taken as the short child part) and `rail`. The same w is used for both pairs of faces. A twisting moment about the slide direction is not included.

### Slider pressure

```
p = F / (w L) + 6 M / (w L^2)      for each of the two face directions
reserve = the lower of pressure_limit and Sy of the runner, divided by the largest p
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

Only the runner is checked. Rail wear is not. With a pure moment this pressure is one third of the straight-line edge pressure of the check above, so treat wear under large moments with care.

Source: Archard, https://en.wikipedia.org/wiki/Archard_equation .

### Slider overheating

Same method as for a pin, with:

```
power = mean of mu * (|F_end1| + |F_end2|) * |sliding speed|
area  = 8 w L + 6 w^2       a square sleeve of side 2w round a rail of side w
```

The limit is the `max_temp` of the runner. The defaults for `h` and ambient are as above. Source not read, standard textbook form.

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

Sizes: d outside diameter, `lead` travel per turn, `pitch`, `length` of nut engagement, `free_length`, `end_factor`. Roles: `screw`, `nut`. Option `must_hold`. Mean diameter dm = d − pitch/2. `lead` may come from the design.

| Assumed value | Default | Range |
|---|---|---|
| `pitch` | equal to the lead (single start) | exact |

Put the power screw on the joint that turns, or on the sliding joint of the nut. On a sliding joint the turns are worked out from the travel and the lead.

The screw body is checked for buckling only. Its stress under axial load and torque is not checked, and nor is its thread.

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
Euler   sigma = π^2 E / s^2                      if s >= sqrt(2 π^2 E / Sy)
Johnson sigma = Sy - (Sy s / (2 π))^2 / E        otherwise
reserve = sigma * π core^2 / 4 / peak |F|
```

| Assumed value | Default | Range |
|---|---|---|
| `end_factor` K | 1.0 (both ends pinned) | exact |

Without `free_length` it is not assessed. The whole axial load is treated as compression. Eccentricity, bent screws, whirling and torque are left out. The core diameter is that of a metric V thread; it is a close but not exact value for trapezoidal threads.

Source: https://en.wikipedia.org/wiki/Johnson%27s_parabolic_formula , https://mechanicalc.com/reference/column-buckling .

### Screw drives back

Only if `must_hold = "yes"` and there is an axial load.

```
reserve = (mu / cos 15°) / (lead / (π dm))
```

Below 1 the load turns the screw. Collar friction is not counted. Vibration can turn a screw that holds at rest. Source: https://edshare.gcu.ac.uk/3249/2/files_w11/EDA2_Power_Screws_Tut.pdf .

## Screw (`type = "screw"`)

Sizes: d, `pitch`, `length` engaged, `preload` per screw, `count`, `thread_factor`. Roles: `screw`, `nut`. Option `pull` = `positive` or `negative`: the sense of the joint axis that puts the screw in tension. Without it either sense does.

| Assumed value | Default | Range |
|---|---|---|
| `pitch` | ISO coarse pitch for M1.6 to M24. Other sizes are not assessed | exact |
| `count` | 1 | exact |

Loads are shared equally between the screws. No bolt pattern, prying or clamped-part stiffness is modelled. A printed part is taken at its across-layer strength unless its build direction is known to lie along the joint axis.

```
At = π/4 (d - 0.938194 pitch)^2
```

Source for At: https://roymech.org/Useful_Tables/Screws/Thread_Calcs.html . The coarse pitch list is source not read, standard textbook form.

### Screw yields

N is external tension per screw, V shear per screw, P preload. The reserve k solves

```
(P + k N)^2 + 3 (k V)^2 = (Sy At)^2
```

The preload is not multiplied. The screw takes the whole external load on top of the preload, and all the shear, with no help from clamping friction. Both err on the safe side. Torsion from tightening, bending and twisting moment are left out. Source not read, standard textbook form.

### Thread strips

```
dm = d - 0.649519 pitch
capacity = π dm L / 3 * 0.577 Sy(nut)     times the layer factor if printed
reserve = (capacity - P) / peak N
```

If P alone reaches capacity, reserve = capacity / P. Only the nut thread is checked. If the screw is weaker than the nut, a note says so.

Source: NASA RP-1228, https://ntrs.nasa.gov/citations/19900009424 . The 1/3 factor is in its text. The equation is an image there, so its exact form is inferred.

### Screw fatigue

Needs `preload`. N is taken per step; mean and amplitude come from its highest and lowest values.

```
alternating = Kf (N_max - N_min) / (2 At)
mean        = P / At + (N_max + N_min) / (2 At)
reserve = (1 - (P/At)/Su) / (alternating / allowed + external mean / Su)
```

| Assumed value | Default | Range |
|---|---|---|
| `thread_factor` Kf | 3.0 | 2.2 to 3.8 |

If no `pull` is given and the axial load reverses, two stress cycles are counted per mechanism cycle. Alternating shear and bending are left out. Source not read, standard textbook form (Shigley, bolted joints).

### Loosening and bending

These are reported as not assessed, never calculated. Loosening is reported when the shear on the joint reverses. Bending is reported when the tilting moment exceeds 0.05 × peak axial force × d.

## Press fit (`type = "press_fit"`)

Sizes: d fit diameter, `hub_od` D, `interference` δ (diametral), `length` L, `relaxation`. Roles: `shaft`, `hub`. Solid shaft, uniform thick hub.

```
s = (D^2 + d^2) / (D^2 - d^2)
p = δ / ( d [ (s + ν_hub) / E_hub + (1 - ν_shaft) / E_shaft ] )
```

Both parts must stay elastic. Surface roughness, centrifugal force and temperature change are left out. Creep uses one factor, not a time-dependent modulus.

Source: Shigley ch. 7, eq. 7-39 to 7-49, https://highered.mheducation.com/sites/dl/free/0070668612/365766/chapter07.pdf .

### Press fit slips

```
demand = sqrt( (2 T / d)^2 + Fa^2 )        largest over the cycle
capacity = mu p π d L
reserve = capacity / demand
```

| Assumed value | Default | Range |
|---|---|---|
| `relaxation` (plastic hub only) | 0.5 of the pressure remains | 0.25 to 0.8 |

Radial and tilting loads are left out, though they can work a fit loose. Creep of a plastic shaft is not included. The default relaxation is an engineering guess with no source.

### Hub splits

```
hoop = p s,  radial = -p
stress = sqrt(hoop^2 + hoop p + p^2)
reserve = Sy(hub) / stress
```

Uses the pressure as assembled, without relaxation. A printed hub is taken at its across-layer strength unless its layers are known to lie across the axis. The shaft is not checked.

## Gears (`[gear.<name>]`)

Spur gears, external or `internal = true`. Both gears, a and b, are checked. Sizes: teeth_a, teeth_b, module m, pressure_angle α, face_width b. Roles `a`, `b` are the materials.

W is the normal tooth force from the solver, Wt = W cos α. Warnings are added when the contact ratio is below 1.2, b/m is outside 3 to 16, there are under 17 teeth, or a gear has more than one mesh. Loadings from several meshes are not combined. In particular an idler's reversed bending is not treated.

Friction between the teeth is not in the load solver. It is added to the motor's load in the stall check. The bearings do not see it. The gear may be the part that turns on the joint or, as on a shaft, a part fixed to it; `part_a` and `part_b` name it when there is a choice. The teeth meet level with that part. Standard full-depth teeth with addendum m and no profile shift are assumed.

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
stress cycles from 0 to Kf * sigma, Goodman rule
engagements per cycle = turns of the gear per cycle, at least 1
```

| Assumed value | Default | Range |
|---|---|---|
| `fillet_factor` Kf | 1.45 | 1.3 to 1.6 |

The layer factor scales Su and Sf too. No surface, size or temperature factors. A gear that does not turn on its joint while its mate does is not assessed.

Source for Kf 1.4 to 1.5: https://mechanics.ju.se/MachineElements/gear-strength.html .

### Tooth face dents (metal gears)

```
r1 = z_a m sin α / 2,  r2 = z_b m sin α / 2      (r2 negative for a ring gear)
pmax from Hertz line contact with force Kv W over width b
reserve = (0.5 Sy / (0.30 pmax))^2
```

This is the onset of yield under the surface at the pitch point. It is not a pitting life. No friction or load sharing. For plastic gears flank fatigue is reported as not assessed.

The largest shear stress (0.30 pmax) is compared with 0.5 Sy, the Tresca rule. It puts first yield at pmax = 1.67 Sy. By von Mises, with ν = 0.3, it is at 1.79 Sy, so this is slightly cautious.

Source: Hertz at the pitch point, Shigley ch. 14 (URL above), and https://highered.mheducation.com/sites/dl/free/0071311130/365764/Ch03_Section19_Hertz_Contact_Stresses.pdf .

### Tooth wear (plastic and bronze gears)

Other metals are reported as not assessed. Bronze is recognised by the material name.

```
e1, e2 = addendum contact ratios of gear a and gear b
Hv = π (1/z1 + 1/z2) (1 - e1 - e2 + e1^2 + e2^2)     (1/z1 - 1/z2 for a ring)
pb = π m cos α                                        base pitch
l  = (rho_end^2 - rho_start^2) / (d cos α)            active involute length
depth per engagement = k F Hv pb / (b l)
cycles = wear_limit / (depth * engagements per cycle)
```

F is the tooth force averaged over the gear's travel. rho is the flank radius of curvature at the ends of the path of contact.

| Assumed value | Default | Range |
|---|---|---|
| `wear_limit` | 0.1 m | 0.05 m to 0.2 m |

This is the mean depth. Wear is larger near root and tip and near zero at the pitch point. All wear of the pair is counted on each gear in turn. Table rates are for dry running. Teeth that always meet the peak load wear faster.

Source: the same form as the VDI 2736 wear equation quoted in https://www.ebi.ac.uk/europepmc/webservices/rest/PMC11510993/fullTextXML . The expression for Hv is source not read, standard textbook form (Niemann). VDI 2736 itself was not read.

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
| `cycles_per_turn` (used only to state the number of contacts) | 1 | exact |

## Links (`[part.<name>]`, `type = "link"`)

A link is a straight prismatic bar from joint `from` to joint `to`. Section: `width` and `thickness` (thickness along the joint axis at `from`), or `d` for round. Loads are those of all joints on the part, external loads, weight and inertia, and gear tooth forces. A part with no mass has no weight or inertia. With no centre of mass it is taken at the part's origin; with no moment of inertia the effort of turning it faster or slower is left out. Internal forces and moments are found either side of every load point. A note appears if the loads do not balance to within 1%, or if the part is shorter than 5 times its size.

**No stress concentration is applied anywhere**, including at pin holes. Holes, notches, corners and printing defects are ignored. Deflection is not checked.

For a printed part:

- With a build direction (`layers`, or from the design): factor = min(1, layer_ratio / cos^2 θ), where θ is between the build direction and the line from `from` to `to`.
- Without one: an assumed factor.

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

Goodman rule on the normal stress at each outer point (4 corners, or 36 points round). Points that see tension have Sf and Su multiplied by the layer factor. One stress cycle per mechanism cycle is counted.

Shear and torsion are left out; a note appears if they are not small. No surface, size or notch factors. Source not read, standard textbook form.

### Link buckling

Only if the link is in compression at some time.

```
slenderness s = K L / r
in the plane of motion:  K = 1,         r = width / sqrt(12)     (round: d/4)
across it:               K = k_across,  r = thickness / sqrt(12)
Euler or Johnson as for the screw; the weaker direction governs
reserve = critical load / peak compression
```

| Assumed value | Default | Range |
|---|---|---|
| `k_across` | 1.0 (ends free to tilt; stiff ends give 0.65) | 0.65 to 1.0 |

The link is taken as straight and loaded through its joint centres. Initial bend, eccentric loads, lateral-torsional buckling, layer strength and creep are left out.

Source: https://en.wikipedia.org/wiki/Johnson%27s_parabolic_formula , https://mechanicalc.com/reference/column-buckling .

### Eye tears

Needs `eye_width` w, `edge` e, `thickness` t and the pin size d at each end joint that is not fixed. Each end is checked.

```
F = sqrt( max(pull outwards, 0)^2 + sideways^2 )     largest over the cycle
net = F / ((w - d) t)
tear = F / (2 e t)
reserve = factor * Sy / max(net, sqrt(3) * tear)
```

`edge` is the material between the pin hole and the end of the part, not the distance from the hole's centre.

No stress concentration, hoop bending or bearing pressure in the eye. A push into the link is taken not to load the eye. d is the pin diameter or bearing bore of the joint. For a bearing pressed into the eye, the real hole is the outer diameter, so this check is optimistic there.

Source: https://mechanicalc.com/theory/lug-analysis (it uses hole edge to end, and ultimate strengths).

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
tau = 16 |T| / (π d^3)
reserve = factor * Sy / (Kf * sqrt(sigma^2 + 3 tau^2))
```

### Shaft fatigue

At 36 points round the shaft:

```
alternating = sqrt( (Kf sigma_a)^2 + 3 (Kf tau_a)^2 )
mean        = sqrt( (Kf sigma_m)^2 + 3 (Kf tau_m)^2 )
Goodman rule with Sf * ka * factor and Su * factor
ka = min(a * Su[MPa]^b, 1)       metals only
ground a=1.58 b=-0.085;  machined a=4.51 b=-0.265;  hot rolled a=57.7 b=-0.718
```

- One stress cycle is counted for each turn of the shaft, or for each cycle of the mechanism if that is more.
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
extra effort = mu * Hv * tooth power / drive speed      Hv as for tooth wear, mu for dry teeth
```

Steps where the mechanism jams are left to the jam check. A motor's speed-torque curve and heating are not modelled.

| Assumed value | Default | Range |
|---|---|---|
| spread of `motor_torque` / `motor_force` | the value given | ±10% |

### Friction locks the mechanism

The solver finds the friction forces by iteration. The mechanism is jammed at a step if the friction grows past 10^4 times the loads without settling, or does not settle. Reserve is 0 if it jams anywhere in the cycle. No stick-slip, impact or elastic give is modelled, so a mechanism near the locking angle deserves a physical test.

## Other assumed values that affect every check

| Value | Default | Range |
|---|---|---|
| spread of each `[[load]]` with none given | the value given | ±20% |
| spread of a cam `force` with none given | the value given | ±20% |
| `[duty] ambient` | 25 degC | 15 to 35 degC |
| rolling bearing friction | 0.002 | 0.0015 to 0.003 |
| gravity | 9.80665 m/s2 along −z | exact |
| stiffness of each joint, where equilibrium does not fix the load | equal (engaged length 10 mm if none) | each varied 1/3 to 3 times |

Where a joint load depends on stiffness, the result carries a note saying so.

## What is not checked at all

Nothing below appears as a failure. Most of it is not listed as "not assessed" either.

**Heat and time**
- Tooth temperature of gears, plastic ones included (VDI 2736 root and flank temperature).
- Heating of rolling bearings, screws, press fits and cam contacts.
- Loss of strength or stiffness with temperature.
- Creep, except the single relaxation factor of a press fit in a plastic hub.
- Ageing, moisture, UV and chemicals.

**Dynamics**
- Impact, shock, backlash, vibration and resonance.
- Motion driven by a cam. Cam joint loads are reported as not assessed.

**Pins and sliders**
- Stress concentrations on pins.
- Wear of the pin and of the slider rail.
- The hole or wall that holds the pin, other than by a link eye check.
- Speed limits of bearing materials.
- Layer strength of a printed pin, bush or slider.

**Screws and fits**
- Crushing under the head, head pull-through, joint separation and slip of clamped parts.
- The screw's own thread stripping.
- Stress in a power screw from axial load and torque, and its thread strength.
- Stress in a press-fit shaft; fretting of a press fit.
- Glue, welds, snap fits, keys and splines.

**Gears**
- Pitting life and scuffing. Metal flank wear, except bronze.
- Helical, bevel and worm gears.
- Rim, web and hub of a gear.

**Parts**
- Stress concentrations at link holes, steps and corners.
- Deflection and stiffness.
- Any part not given as a `link` or `shaft`. Plates, brackets and frames can only be approximated as bars.

These are listed in the results as not assessed: moving joints with no interface, cam joints, fixed joints with no screw or press fit, fits with no sizes, parts not checked for strength, and features of the design that could not be used.
