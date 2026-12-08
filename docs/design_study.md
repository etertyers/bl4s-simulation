# Design study: shared pad, split pads, a segmented slab and two separate tiles

SAGE team, BL4S. Simulation: Geant4 11.4.3 with the `bl4s` package (commit of this branch). Reproduce with
`python -m bl4s design-study` (38 minutes on the sandbox Mac); the Designs tab of `python -m bl4s gui` shows the same
table and plots.

## What was compared
All designs: polystyrene + PPO + POPOP, 10 mm thick, two 7.13 x 7.13 x 0.7 mm SiPMs on 1 mm silicone pads, bare
scintillator surface (`configs/designs/`). A-E are one 50 x 50 mm slab with the SiPMs on top (8 mm apart, E 12 mm).
F is the Onshape assembly: two 50 x 50 mm tiles, so twice the area of A-E.

| | Design | Change |
|---|---|---|
| A | shared pad | current design: one 16 x 8 mm pad under both SiPMs |
| B | split pads, air gap | one pad per SiPM, 0.87 mm of air between them |
| C | split pads, opaque divider | B with an absorbing wall across the tile between the pads |
| D | segmented + split pads | slab cut in two by a 0.5 mm PTFE barrier, split pads, opaque divider |
| E | like D, wider spacing | SiPMs 12 mm apart |
| F | two tiles | two separate tiles 4 mm apart, a 3.6 x 62.6 x 20 mm PTFE barrier in the gap (0.2 mm air each side, 10 mm below the tiles), 8 x 8 mm pads and SiPMs on the bottom faces next to the barrier, 12 mm apart |

Sources: 1 GeV mu- beam on a grid of 24 hit positions (x = -20 ... 20 mm, y = 0, 10, 20 mm; 150 events each) and
3000 cosmic muons (cos^2 zenith, sea-level spectrum) per design. Same random seeds for every design.

F is wider, so its grid and cosmic source differ: the same relative positions across each tile (x = ±6, ±14, ±26,
±42 mm) and a cosmic plane of 134 x 80 mm instead of 80 x 80 mm.

## Metrics
Crosstalk X = photoelectrons in the other SiPM per photoelectron in the SiPM the hit is meant for (the segment that was
hit, or the nearest SiPM on the unsegmented tiles), split into optical leakage, particle leakage and SiPM-internal
(crosstalk, afterpulses, dark counts). Light yield = primary pe per MeV, both SiPMs. Uniformity = minimum over the
grid of the hit side's pe per MeV divided by the mean (1 = same signal anywhere on the tile). Values are means over the
grid positions with statistical errors. Definitions: `bl4s/design_study.py`.

## Result (ranked by total crosstalk, beam grid)
| Rank | Design | Optical | Particle | SiPM internal | **Total** | Cosmic total | Light yield (pe/MeV) | Uniformity |
|---|---|---|---|---|---|---|---|---|
| 1 | F | 0.000 | 0.0000 | 0.0002 | **0.00022 ± 0.00001** | 0.008 ± 0.002 | 456 | 0.90 |
| 2 | D | 0.000 | 0.0008 | 0.0005 | **0.0014 ± 0.0003** | 0.021 ± 0.006 | 235 | 0.56 |
| 3 | E | 0.000 | 0.0014 | 0.0006 | **0.0020 ± 0.0005** | 0.022 ± 0.007 | 222 | 0.60 |
| 4 | C | 0.763 | 0 | 0.075 | **0.838 ± 0.001** | 0.847 ± 0.011 | 533 | 0.77 |
| 5 | B | 0.794 | 0 | 0.078 | **0.871 ± 0.001** | 0.881 ± 0.010 | 622 | 0.80 |
| 6 | A | 0.809 | 0 | 0.079 | **0.888 ± 0.001** | 0.900 ± 0.009 | 618 | 0.81 |

![Crosstalk by component](plots/designs/crosstalk_by_component.png)

## Reading it
- **F ranks first on all three measures that separate the segmented designs.** Its beam-grid crosstalk is 0.02 %
  (SiPM-internal only), its cosmic crosstalk 0.8 % (D: 2.1 %), it collects 1.9 times D's light per MeV (74 % of A's)
  and its uniformity is the best of all (0.90). A likely reason for the light, not tested separately: the 0.2 mm air gap
  keeps total internal reflection on the tile face next to the barrier, where D's slab touches the PTFE and loses about
  5 % per reflection. The wider gap between tiles probably also lowers particle leakage.
- **Segmenting the slab is what removes crosstalk.** D and E leak about 0.1-0.2 % on the beam grid and about 2 % with cosmic
  muons, almost all of it particle leakage (0.019 of 0.021: tilted tracks cross the barrier and make light in the other segment). Without segmentation (A-C) the SiPMs read the same
  slab, so the other SiPM sees 84-89 % of the signal.
- **Pad changes alone barely help.** Splitting the pad (B) lowers crosstalk by 0.017 and adding an opaque wall (C) by 0.050
  against A, at a cost of 14 % light for C. The shared slab is the path, not the pad.
- **The price of segmentation is light.** D and E collect 36-38 % of A's light per MeV, and the signal drops to
  0.56-0.60 of the mean for hits far from the SiPM (hits at y = 20 mm, edges), against 0.81 for A.
- **Spacing:** E (12 mm) has the same crosstalk as D within errors (0.0020 ± 0.0005 vs 0.0014 ± 0.0003) and 5 % less light,
  so spreading the SiPMs gains nothing on crosstalk. Uniformity (min / mean) is 0.60 for E and 0.56 for D; I did not
  estimate an error on that number.

## Caveats
- F's zero optical leakage rests on the model: the barrier surface transmits nothing (real PTFE is somewhat
  translucent), nothing outside the tiles reflects light around it (the casing is not included), and the CAD barrier's
  rounded ends, outside the tiles, are modelled as a box.
- F has twice the area of A-E and its own grid positions and cosmic plane (above), so compare it per hit, not per
  detected muon.
- A-C have no segments, so their "crosstalk" is by construction the share of one slab's light seen by the other SiPM; it
  answers "can the two SiPMs be read independently?", not "how good is the barrier?".
- Optical constants (PTFE reflectivity 0.95, silicone pad, Rayleigh length, surfaces) are datasheet values or placeholders
  marked CONFIRM in `data/`. SiPM microcell saturation is not modelled (about 950 pe per SiPM per muon on A would saturate
  a 22k-cell device), which flatters the light yields of A-C.
- Divider walls span the whole tile; a divider only as long as the pads let 4 photons in 23,550 fly around its end
  (checkpoint 14). The result for D and E assumes the wall is built that way.
- Statistical errors only. Hit positions are on a grid, not uniform over the tile, and the beam is a pencil beam at normal incidence.
