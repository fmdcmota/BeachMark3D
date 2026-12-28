# How the numbers compare with other people's

**No physical test has been done.** Nothing here compares a prediction with a part that broke or wore. It shows that the program computes what textbooks and published examples compute, and where it does not. Friction, wear and printed strength are uncertain far beyond the last digit below. There is a [wear test you can run](../experiments/bush_wear/README.md).

50 cases: 42 agree to within 0.5 %, 8 differ, and each of those says why. In 4 of those the program is on the unsafe side, and the row says so.

The third column comes from outside the program (pages read 28 December 2026), the fourth from the program's own code. † marks a figure that no page printed: the test works it out from the source's formula or counts, with a wear rate (2e-14 m2/N) or a fatigue slope (5) chosen here. ‡ marks the 6 cases that agree although the last digit printed is not the same. `tests/test_published.py` writes this page and fails if it drifts.

| Area | Case [source] | Outside | Here | Difference |
|---|---|---|---|---|
| Gears | Tooth force along the line of action, 100 N m on 20 teeth of module 4 [1] | 2660 N | 2660 N | 0.0 % |
| Gears | Lewis bending stress, 20 teeth [1] | 97.05 MPa | 97.05 MPa | 0.0 % |
| Gears | Lewis bending stress, 30 teeth [1] | 87.05 MPa | 87.05 MPa | 0.0 % |
| Gears | Contact pressure at the pitch point [1] | 772 MPa ‡ | 771.5 MPa | -0.1 % |
| Gears | Contact ratio, 20 and 30 teeth [1] | 1.605 | 1.605 | 0.0 % |
| Gears | Speed factor of a cut metal gear at 5.655 m/s [2] | 1.927 | 1.927 | 0.0 % |
| Gears | Contact pressure, steel pinion on cast iron wheel (example 14-3) [2] | 511.5 MPa | 511.5 MPa | 0.0 % |
| Gears | Lewis form factor used for 18 teeth (example 14-1) [2] | 0.296 | 0.309 | +4.4 % **(1)** |
| Planetary | Carrier speed, ring held, sun at 3000 rpm [3] | 750 rpm | 750 rpm | 0.0 % |
| Planetary | Planet speed on its pin, ring held [3] | -2250 rpm | -2250 rpm | 0.0 % |
| Planetary | Ring speed, carrier held [3] | -1000 rpm | -1000 rpm | 0.0 % |
| Planetary | Tooth force, 4.48 N m out, three planets [3] | 33.2 N | 33.18 N | 0.0 % |
| Planetary | Force on a planet pin of the same stage [3] | 66.4 N | 66.37 N | 0.0 % |
| Bearings | Equivalent load of a 6210, 7 kN radial and 2.15 kN axial [4] | 7.09 kN | 7.088 kN | 0.0 % |
| Bearings | Rating life of that bearing at 3000 rpm [4] | 797 h | 796.6 h | -0.1 % |
| Bearings | The same under 10 kN radial [4] | 284 h | 283.7 h | -0.1 % |
| Bearings | Equivalent load of a 6308, 3.5 kN radial and 1 kN axial [5] | 3.78 kN | 3.783 kN | +0.1 % |
| Bearings | Life of the rating chosen to last 10 000 h (example 5) [5] | 10000 h | 10000 h | 0.0 % |
| Bearings | Static safety factor of a 6204 under 900 N [4] | 7.3 | 7.278 | -0.3 % |
| Screws | Tensile stress area, M5 [6] | 14.18 mm2 | 14.18 mm2 | 0.0 % |
| Screws | Tensile stress area, M8 [6] | 36.61 mm2 | 36.61 mm2 | 0.0 % |
| Screws | Tensile stress area, M12 [6] | 84.27 mm2 | 84.27 mm2 | 0.0 % |
| Screws | Thread torque tightening an M12 to 37.8 kN (52 % of the printed 89.1 N m) [7] | 46.3 N m † | 46.31 N m | 0.0 % |
| Screws | Torque to raise 6 kN on a two-start screw [8] | 20.22 N m | 12.74 N m | -37.0 %, unsafe with a collar **(2)** |
| Screws | Stress swing in a preloaded M12 bolt, load 0 to 20 kN [7] | 30 MPa | 118.7 MPa | +295.6 % **(3)** |
| Columns | Euler and Johnson meet: aluminium at slenderness 66.7 [9] | 162 MPa † | 162.2 MPa | +0.1 % |
| Columns | Johnson column, aluminium at slenderness 40 (their formula) [9] | 265.8 MPa † | 265.8 MPa | 0.0 % |
| Columns | What a pinned S355 tube of 707.5 mm2 can carry at slenderness 150 [10] | 58 kN | 65.17 kN | +12.4 %, unsafe **(4)** |
| Columns | The same tube at slenderness 75 [10] | 170 kN | 190.7 kN | +12.2 %, unsafe **(5)** |
| Press fits | Contact pressure, 72 um on a 60 mm shaft, hub 118 mm [11] | 93.4 MPa | 93.42 MPa | 0.0 % |
| Press fits | Hoop stress at the bore of that hub [11] | 159 MPa | 158.6 MPa | -0.3 % |
| Press fits | Von Mises stress at the bore [11] | 221 MPa | 220.7 MPa | -0.2 % |
| Press fits | Torque before it slips, 23 um before fitting, mu 0.15, 40 mm long [11] | 650 N m | 1013 N m | +55.8 %, unsafe **(6)** |
| Press fits | Contact pressure, aluminium pulley, 27 um left after smoothing [11] | 28.3 MPa | 28.25 MPa | -0.2 % |
| Press fits | Torque before that pulley slips [11] | 180 N m | 179.7 N m | -0.2 % |
| Contact | Half width, iron wheel on steel flat, 800 lbf (converted) [12] | 0.3084 mm ‡ | 0.3082 mm | 0.0 % |
| Contact | Peak pressure of the same contact [12] | 144.7 MPa | 144.7 MPa | 0.0 % |
| Contact | Largest shear under it [12] | 43.42 MPa ‡ | 43.4 MPa | 0.0 % |
| Fatigue | Safety factor of a shaft shoulder, DE-Goodman [13] | 1.62 | 1.622 | +0.1 % |
| Fatigue | Goodman safety factor of a second shaft [14] | 1.62 ‡ | 1.625 | +0.3 % |
| Fatigue | Its life with the bending moment doubled [14] | 5.67e+05 cycles ‡ | 5.69e+05 cycles | +0.4 % |
| Fatigue | Rainflow count of a repeating block, as full cycles of its largest swing [14] | 1.095 † | 1.095 | 0.0 % |
| Fatigue | Rainflow count of the ASTM E1049 history [15] | 1.149 † | 1.306 | +13.7 % **(7)** |
| Mechanisms | Largest crank moment of a slider-crank under 5 kN [16] | 664 N m | 664.2 N m | 0.0 % |
| Mechanisms | Rocker speed of a three-bar linkage, crank at 5 rad/s [17] | 3.782 rad/s | 3.782 rad/s | 0.0 % |
| Mechanisms | Rocker acceleration of the same linkage [17] | -20.66 rad/s2 | -20.66 rad/s2 | 0.0 % |
| Mechanisms | Crank speed of an offset slider-crank, slider at 2 m/s [17] | 16.45 rad/s | 16.45 rad/s | 0.0 % |
| Motors | Torque left at 3930 rpm, 0.15 N m stall and 5000 rpm [18] | 0.0322 N m ‡ | 0.0321 N m | -0.3 % |
| Wear | Flat slider: depth is k F s / area [19] | 0.0003333 um † | 0.0003333 um | 0.0 % |
| Wear | Pin turning in a bush: depth with the load spread over d x L [19] | 0.0006283 um † | 0.0008 um | +27.3 % **(8)** |

## Where they differ

**1. Lewis form factor used for 18 teeth (example 14-1).** The example says 18 teeth and then uses 0.296, which its own table gives for 16. The table gives 0.309 for 18, which is what is used here.

**2. Torque to raise 6 kN on a two-start screw.** The printed 20.22 includes 7.66 N m of collar friction, which is not counted here; the thread alone is 12.56 by their square-thread formula. The program takes a trapezoidal thread, whose 15 degree flanks add 1.4 %. Add a collar's torque yourself where there is one.

**3. Stress swing in a preloaded M12 bolt, load 0 to 20 kN.** The program ignores the stiffness of the clamped plates and puts the whole load on the screw. On a stiff joint like this one that overstates the swing four times. It errs on the safe side, but it can call a good bolted joint a failing one.

**4. What a pinned S355 tube of 707.5 mm2 can carry at slenderness 150.** The page gives two figures. Euler's load for a straight column is 65 kN, and the program's 65.17 agrees with that. The Eurocode 3 design resistance, which allows for a tube that is not quite straight, is 58 kN, and the program is 12 % above it: not on the safe side. It has no allowance for crookedness at any length.

**5. The same tube at slenderness 75.** The page gives the Eurocode 3 design resistance, which allows for a tube that is not quite straight. The program uses Johnson's parabola for a straight column, which is 12 % higher here: not on the safe side. Keep a reserve on a mid-length column.

**6. Torque before it slips, 23 um before fitting, mu 0.15, 40 mm long.** Pressing the parts together flattens the roughness and loses interference: by DIN 7190, as the page gives it, 0.8 times the sum of the two roughness depths, here 8.2 of the 23 um. The page's answer with that loss is 650 N m; 1010 without it. The program does not take the loss off, so it says 56 % more grip than there is: not on the safe side. Type the interference with the loss already taken off.

**7. Rainflow count of the ASTM E1049 history.** ASTM's example counts the history once, with half cycles at the ends. A mechanism repeats its cycle, so the program counts it as repeating, where the halves close into whole cycles.

**8. Pin turning in a bush: depth with the load spread over d x L.** A round pin does not press evenly on d x L. The program takes a cosine pressure over half the bore, whose peak is 4/pi = 1.27 times the mean, so its worst spot wears that much faster. That the pressure is a cosine is itself an assumption.

## Sources

1. [Jönköping University, gear strength, example 1](https://mechanics.ju.se/MachineElements/gear-strength.html)
2. [Shigley, ch. 14 (metric edition)](https://highered.mheducation.com/sites/dl/free/9814595284/1054140/Budynas_Chapter_14.pdf)
3. [Jönköping University, planetary gears](https://mechanics.ju.se/MachineElements/planetary-gears.html)
4. [Jönköping University, bearings](https://mechanics.ju.se/MachineElements/bearings.html)
5. [Koyo (JTEKT), applied calculation examples 2 and 5](https://www.jtekt.co.jp/products/bearing/en/support/bearing-knowledge/5-7000.html)
6. [Roymech, thread tables](https://roymech.org/Useful_Tables/Screws/Thread_Calcs.html)
7. [Jönköping University, bolted joints](https://mechanics.ju.se/MachineElements/bolts.html)
8. [Glasgow Caledonian University, power screws tutorial, question 1](https://edshare.gcu.ac.uk/3249/2/files_w11/EDA2_Power_Screws_Tut.pdf)
9. [Wikipedia, Johnson's parabolic formula](https://en.wikipedia.org/wiki/Johnson%27s_parabolic_formula)
10. [Jönköping University, buckling, example 1](https://mechanics.ju.se/SolidMechanics/Buckling.html)
11. [Jönköping University, shaft-hub joints](https://mechanics.ju.se/MachineElements/shaft-hub.html)
12. [Budynas and Nisbett, tutorial 3-19, Hertz contact](https://highered.mheducation.com/sites/dl/free/0071311130/365764/Ch03_Section19_Hertz_Contact_Stresses.pdf)
13. [Shigley, Mechanical Engineering Design, ch. 7, example 7-1](https://highered.mheducation.com/sites/dl/free/0070668612/365766/chapter07.pdf)
14. [Jönköping University, fatigue](https://mechanics.ju.se/SolidMechanics/Fatigue.html)
15. [MathWorks, rainflow counting after ASTM E1049](https://www.mathworks.com/help/signal/ref/rainflow.html)
16. [Jönköping University, virtual work, example 1](https://mechanics.ju.se/Kinetics/VirtualWork.html)
17. [Jönköping University, rigid body kinematics](https://mechanics.ju.se/Kinematics/RigidBodyKinematics.html)
18. [Jönköping University, transmissions](https://mechanics.ju.se/MachineElements/transmissions.html)
19. [Archard's law](https://en.wikipedia.org/wiki/Archard_equation)

## What this does not show

Most cases check one formula with its inputs given. Few follow a whole machine from drawing to failure, and no published answer was found for wear of a printed joint. Heat, layer strength, stress on a part's drawn shape and the ranking itself are not compared here; see [VALIDATION.md](VALIDATION.md) and [CHECKS.md](CHECKS.md).
