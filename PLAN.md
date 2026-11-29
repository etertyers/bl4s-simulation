# PLAN: bl4s-simulation

Each checkpoint = one Emdash task. Every checkpoint's done criteria also include: `pytest -q` passes, checkpoint plots in `docs/plots/`, **open a PR and notify**, then stop and report what changed and how it was verified.

## 1. Environment and skeleton
Goal: buildable Geant4 app and Python package on the sandbox Mac.
Acceptance:
- `environment.yml` (geant4, cmake, compilers, python 3.11, uproot, numpy, pandas, matplotlib, pydantic, pyyaml, pytest) creates the env from scratch.
- `sim/` builds; `build/bl4s_sim run.mac` fires 100 muons (1 GeV) through a 50x50x10 mm polystyrene box, MT on, seed from macro, writes a ROOT ntuple of energy deposit per event.
- `python -m bl4s --help` works; `.gitignore` covers build/, out/, *.root.
- Test: mean energy deposit is in a physically sane range and the most probable value is roughly 1.5 to 2.5 MeV for 10 mm of plastic.
Depends on: none.

## 2. Config, validation and parametric geometry
Goal: geometry and materials come entirely from YAML.
Acceptance:
- pydantic schema for geometry (slab, segments N x M, barrier thickness and gap, pad, SiPM size/positions, coupling layer), materials, surfaces, source, run (events, threads, seed).
- Invalid configs (negative size, SiPM off the pad, overlapping parts, missing data file, unknown preset) are refused with a clear message; tests cover each.
- `configs/baseline.yaml` reproduces the Onshape tile; Geant4 overlap check passes for baseline and a 2x1 segmented variant.
- Material library files: polystyrene_ppo_popop (default), pvt, resin, with sources noted.
Depends on: 1.

## 3. Optical physics and photon recording
Goal: scintillation light tracked to the SiPMs with origin tags.
Acceptance:
- G4OpticalPhysics with scintillation, Birks quenching, bulk absorption, Rayleigh; Cerenkov on but tagged.
- UNIFIED surface presets (ptfe, esr, al_foil, tyvek, paper, bare) and the generic coupling layer applied from config.
- Ntuple of photons reaching each SiPM: event, sipm, time, wavelength, origin segment, process, particle-leakage flag.
- Tests: photons produced = yield x quenched energy within stats; perfectly absorbing barrier gives zero optical leakage; a centred hit on the baseline tile splits about 50/50 between the two SiPMs.
Depends on: 2.

## 4. Sources
Goal: beam, cosmic and Sr-90 sources selectable in config.
Acceptance:
- Beam: particle, momentum, spot size, divergence, hit position.
- Cosmic muons: cos^2 zenith distribution, sea-level spectrum approximation (documented).
- Sr-90/Y-90 beta spectrum from a data file, source position and collimator radius.
- Tests: generated distributions match their inputs (mean energy, angle) within tolerance.
Depends on: 3.

## 5. SiPM response and crosstalk analysis
Goal: photoelectrons, threshold and the crosstalk matrix.
Acceptance:
- `data/sipm/onsemi_6mm.csv|yaml` default; PDE vs wavelength, fill factor, gain spread, dark count rate, internal crosstalk, afterpulsing probability, integration window, threshold.
- `python -m bl4s analyse` outputs crosstalk matrix X(i->j) split into optical, particle, SiPM-internal and total with uncertainties, light yield (pe/MeV), pulse-height spectra; summary CSV.
- Tests: zero PDE gives zero pe; internal crosstalk off makes that component zero; matrix diagonal is 1.
Depends on: 4.

## 6. Sweep runner
Goal: scan any parameter and plot crosstalk vs it.
Acceptance:
- Sweep YAML lists parameter paths and values; runner makes one run per point, each with stored config, commit and seed; reruns are bit-identical.
- Example sweeps: barrier preset, coupling index (air 1.0 to grease 1.46), hit position across the tile.
- Baseline point runs 10,000 events in about 5 minutes or less; report the actual time.
Depends on: 5.

## 7. Event pictures
Goal: static images of single events for the proposal.
Acceptance:
- Option to store trajectories for a few chosen events; Python renders 3D PNGs (geometry outline, charged track, a sample of photon paths coloured by fate).
- Example images in `docs/plots/` for a centred and an edge hit.
Depends on: 6.

## 8. Mesh import from Onshape
Goal: optional STEP/STL parts in the geometry.
Acceptance:
- STL import via CADMesh (or STEP converted to STL with a documented tool in the env), with material and surface per part from config.
- Mesh version of the baseline tile gives the same crosstalk as the parametric one within uncertainties.
- Docs: how to export from Onshape (one STL/STEP per part, mm).
Depends on: 7.

## 9. GUI shell and 3D geometry view
Goal: `python -m bl4s gui` opens a browser app that draws the tile from a validated config.
Acceptance:
- `bl4s gui` CLI command launches Streamlit (`bl4s/gui/app.py`); `streamlit` and `plotly` added to `environment.yml`.
- Plotly 3D view renders slab, segments, barriers, pad, coupling layer and SiPMs from any config in `configs/` (parametric; mesh parts shown by bounding box); rotate/zoom, colour by material, transparency toggle, hover labels.
- Invalid config shows the validation message instead of a figure.
- Tests (headless, no browser): figure builder returns the expected traces/extents for baseline and seg2x1 (box count, bounds match config); `streamlit.testing` AppTest loads the app without exceptions.
Depends on: 8.

## 10. Settings panel and presets
Goal: edit every physical parameter in the GUI, 3D view updates live.
Acceptance:
- Controls generated from the pydantic schema: material dropdown (library), wrapping/barrier preset, coupling medium (air, grease, silicone pad, mineral oil, tape, custom index), segmentation, SiPM model, source (beam/cosmic/Sr-90, particle, energy, hit position), events, seed.
- Hit position can be picked by clicking on the tile in a top-down view.
- Validation errors are shown live next to the controls; Run stays disabled while invalid.
- Save/load named presets as YAML in `configs/`.
- Tests: config -> controls state -> config round-trips unchanged for all example configs; invalid input yields an error and no figure crash; preset save/load is lossless and refuses unsafe names.
Depends on: 9.

## 11. Run and 3D event display
Goal: run a small simulation from the GUI and look at single events in 3D.
Acceptance:
- Run button launches `bl4s run` in a background process with progress bar and cancel; UI stays responsive; run dir is the normal `out/<run_id>/`.
- Event picker, 3D display of charged tracks plus a capped sample of photon paths coloured by fate (SiPM 1, SiPM 2, absorbed, escaped), layer toggles.
- Tests: run manager launches, reports progress, and cancels a 100-event run; track loader returns fate-labelled paths for a finished run; photon cap is respected.
Depends on: 10.

## 12. Results and A/B compare
Goal: read results in the app and compare designs.
Acceptance:
- Crosstalk matrix with optical/particle/SiPM-internal/total breakdown and uncertainties, light yield, pulse-height spectra, reusing `analysis.py`.
- Compare two saved configs or two runs side by side (difference with propagated errors).
- Launch a one-parameter sweep from the GUI (reusing `sweep.py`) and plot it.
- Tests: results loader matches `analyse` CSV numbers for a 100-event run; compare difference and error propagation checked on known values; GUI sweep builds the same sweep spec as the CLI.
Depends on: 11.

## 13. Polish and docs
Goal: usable and robust for the team.
Acceptance:
- Export the 3D view and plots as high-resolution PNGs.
- README user guide with screenshots (`docs/plots/gui/`).
- Headless tests for GUI logic: config <-> controls round-trip, run launching, result loading.
- Graceful errors, no tracebacks in the UI: failed run, missing data file, no Geant4 build (message says how to build).
Depends on: 12.

## 14. Design variants in config
Goal: each SiPM can have its own coupling pad, with dividers and configurable SiPM spacing; preset designs A-E.
Acceptance:
- `geometry.pads` list (size, position, material per pad) replaces the single pad; old configs (`pad`, `pad.per_sipm`) still load and give identical geometry.
- `geometry.dividers` between pads: air gap, reflective preset, or opaque; configurable SiPM spacing.
- Validation refuses a SiPM not fully on a pad, and overlapping pads/dividers/parts, with clear messages.
- Preset configs: A shared pad (current); B split pads with an air gap; C split pads with an opaque divider; D segmented slab with PTFE barrier and split pads; E like D with wider SiPM spacing.
- GUI: Design dropdown loads A-E, all controls still editable.
- Test: design D with an absorbing barrier and an opaque divider gives zero optical leakage (first investigate the cp12 open issue: absorber leakage 0.04-0.065 with separate pads).
Depends on: 13.

## 15. Onshape round trip
Goal: STEP in, config out, and back to Onshape.
Acceptance:
- Direct STEP import, converted with a conda-forge tool (gmsh or cadquery; approved to add to `environment.yml`); units handled (Onshape STEP is metres).
- Parts mapped to roles (scintillator, pad, sipm, barrier, reflector) by part name, with a small mapping YAML for names that do not match.
- `python -m bl4s import-step cad/<file>.step` generates a config; `python -m bl4s export-step configs/<name>.yaml` writes a STEP for Onshape.
- Tests: export baseline, re-import, same geometry and same crosstalk within errors; `cad/Scintillator_Pad_SiPM.step` imports as the baseline tile.
- README: short Onshape section.
Depends on: 14.

## 16. Design study
Goal: compare designs A-E for the proposal.
Acceptance:
- Designs A-E run with cosmic muons and the beam on a grid of hit positions.
- Ranked table (crosstalk by component, light yield, uniformity) and comparison plots in `docs/plots/designs/`.
- GUI Designs tab shows them.
- `docs/design_study.md`: one-page summary for the proposal.
Depends on: 15.

## 17. Cleaner Onshape export
Goal: exports that open in Onshape already named, coloured and editable.
Acceptance:
- `export-step`: every part named by role and index (Scintillator segment 1, Barrier 1, Pad 1, Divider 1, SiPM 1, ...) in the merged STEP's PRODUCT entries, with per-role colours; gmsh/OCC log output hidden, only the final file path printed.
- `python -m bl4s export-featurescript configs/<name>.yaml` writes `cad/<name>.fs`, a FeatureScript feature in the style of `cad/Features.txt` (named, coloured bodies via setProperty, dimensions as feature parameters defaulting to the config values).
- No new dependencies (cadquery is not added; it downgraded Geant4).
- Tests: exported STEP names round-trip through `import-step` with no mapping YAML; the generated `.fs` contains every part with dimensions matching the config. Both in the README's Onshape section.
Depends on: 16.

## 18. Static showcase site
Goal: a self-contained static site for Cloudflare Pages that shows precomputed results, no server and no Python in the browser.
Acceptance:
- `python -m bl4s build-site configs/site.yaml` writes `site/` (gitignored): plain HTML/JS, Plotly.js from a pinned CDN version.
- `configs/site.yaml` lists the grid: designs A-E x barrier preset x coupling medium x source (cosmic, beam), about 60 combinations by default; the estimated runtime is printed before anything runs.
- Per combination, small JSON files (each well under 25 MB, aim under 2 MB): geometry, 3 example events (charged tracks + capped photon paths by fate), crosstalk breakdown with errors, light yield, pulse-height spectra.
- Page: design / barrier / coupling / source dropdowns switching instantly (options that were not computed are disabled); rotatable 3D view with event picker and layer toggles; results panels; design-comparison table; About (BL4S, what crosstalk means); note that optical constants are provisional until bench measurements; works on phones.
- Cached run outputs are reused: rerunning `build-site` skips combinations already computed.
- Tests: build-site on a 2-combination config gives valid JSON and HTML, every file under 25 MB; headless Playwright test: page loads, a dropdown change updates the view.
- README: build, preview (`python -m http.server -d site`), deploy (`npx wrangler pages deploy site --project-name bl4s-simulation` after `npx wrangler login`). Not deployed by the agent.
Depends on: 17.

## 19. Two-tile design (design F)
Goal: simulate the design in the Onshape assembly `cad/design-v3/Full_Assembly.step`.
Acceptance:
- Geometry: several separate scintillator bodies (`tiles`), each with its own position; barriers as independent boxes of any size and position (may extend past the tiles and below them); pads and SiPMs on any face of a tile (this design: bottom); air gaps between tile and barrier.
- `import-step`: assemblies (instance transforms applied), duplicate names get unique ids (`SiPM 1 #1`, `#2`) with a warning, an `ignore` role so the case, ESP32 parts and wires are skipped by default and listed; `--include-case` imports Walls and Bottom as passive PLA parts through the mesh path.
- `configs/designs/F.yaml` generated from the assembly: 2 tiles 50 x 50 x 10 mm, 4 mm apart; barrier 3.6 x 62.6 x 20 mm centred in the gap; 8 x 8 x 1 mm pads and 7.13 mm SiPMs on each bottom face next to the barrier, 12 mm apart.
- F in the GUI Design dropdown, the design study (A-F rerun) and the static site grid.
- Tests: F import matches those dimensions; F with an absorbing barrier has zero optical leakage; old configs and designs A-E load unchanged.
Depends on: 18.

## Progress log
<!-- Append 2-3 lines per checkpoint: date, checkpoint, what was done, PR link, open issues. -->
- 2026-11-13, Checkpoint 1 (Environment and skeleton): env, Geant4 app (100 x 1 GeV mu-, 50x50x10 mm polystyrene, MT, ROOT edep ntuple), `bl4s` CLI stub, tests. 100 events: mean 1.92 MeV, MPV 1.62 MeV. PR: see GitHub (branch `cp1-environment-skeleton`). Open: conda env needed `expat`/`zlib` dev packages plus explicit CMake paths on macOS; ntfy skipped (NTFY_TOPIC unset).
- 2026-11-14, Checkpoint 2 (Config, validation and parametric geometry): pydantic schema + loud refusals, YAML-driven geometry (segmentation, barriers, pad, SiPMs, pad-to-SiPM coupling layer), material/surface data files, Geant4 overlap check passes for baseline and 2x1 (fatal on overlap). 20 tests pass. PR stacked on #1 (branch `cp2-config-geometry`). Open: resin is epoxy placeholder (confirm); coupling/surface optics are used from cp3; ntfy skipped (NTFY_TOPIC unset).
- 2026-11-15, Checkpoint 3 (Optical physics and photon recording): G4OpticalPhysics (scintillation + Birks, absorption, Rayleigh, Cerenkov tagged), UNIFIED surface presets and coupling layer from config, `photons`/`events` ntuples in `sim.root` with origin segment, process and particle-leak flag; CMake now uses only `$CONDA_PREFIX` (no /opt/homebrew libs, checked after link) and README documents env setup. 32 tests pass; baseline 100 events takes 9 s (about 11 events/s). PR: see GitHub (branch `cp2-config-geometry`). Open: barriers are opaque (reflect or absorb), so optical leakage only happens through the shared pad, air or contact between segments; optical numbers are BC-408/EJ-200 datasheet values or placeholders (resin, Rayleigh, pad, wraps) marked CONFIRM; 10,000 events would take about 15 min at this speed (cp6 target is 5 min).
- 2026-11-16, Checkpoint 4 (Sources): `source.type` beam/cosmic/sr90 (pydantic discriminated union), spectra as data files with generating scripts (`data/sources/*.csv`), `primaries` ntuple, `run.optical` switch, cp4 plot. GPS replaced by an in-house per-thread generator (`PrimaryGenerator.cc` + `source.json`): GPS user-defined theta histograms gave a different direction for one event between two identical MT runs (seed 777, event 378). 45 tests pass. PR: "Checkpoints 4-8" (branch `cp2-config-geometry`). Open: cosmic spectrum is the vertical one at all angles; beam `momentum_MeV` needs a mass in `data/particles.yaml`.
- 2026-11-16, Checkpoint 5 (SiPM response and crosstalk analysis): `data/sipm/onsemi_6mm.csv|yaml` (datasheet values, CONFIRM marks), `bl4s/sipm.py` (PDE, window, Borel internal crosstalk, afterpulses, dark counts, gain spread, threshold), `bl4s/analysis.py` + `analyse` CLI (matrix split direct/optical/particle/sipm with delta-method errors, pe/MeV, pulse heights, CSVs), `hit_segment` in the events ntuple. 54 tests pass. Baseline 100 events: 906 pe/MeV, X(0->1) total 1.00 (shared pad); seg2x1 hit at x=-10: X(0->1) = 0.048, all optical via the pad. Open: ~950 pe per SiPM per muon means microcell saturation (22k cells) matters and is not modelled; SiPM-internal component is attributed to the receiving SiPM.
- 2026-11-16, Checkpoint 6 (Sweep runner): `bl4s/sweep.py` + `sweep` CLI (grid/zip over dotted paths, every point validated first, per-point run dir with config/geometry/source/provenance, `sweep.csv`, crosstalk-vs-parameter plot), example sweeps barrier_preset / coupling_index / hit_position (100 events per point, 25-40 s each sweep), SiPM response now sorts photons so reruns are bit-identical regardless of thread order. Baseline 10,000 events: 531 s wall (8.8 min, 8 threads, 19 events/s, 48M photon rows, 1.2 GB) vs the 5 min target; disabling ROOT compression changed nothing, the time is photon tracking in the bare slab. Open: speed-up options are fewer stored photon columns or a C++-side PDE pre-filter (would fix the SiPM model at run time).
- 2026-11-16, Checkpoint 7 (Event pictures): `pictures.events`/`photon_sample` config -> `pictures.json` -> `TrackingAction` writes a `tracks` ntuple (vector columns, fates, suspended tracks stitched), `bl4s/pictures.py` + `pictures` CLI render 3D PNGs; `docs/plots/cp7_event_centred.png`, `cp7_event_edge.png`. 80 tests pass. Open: pictures are static matplotlib 3D (no occlusion), photon sample is the first N created, not a random sample.
- 2026-11-16, Checkpoint 8 (Mesh import from Onshape): in-repo STL reader (`sim/src/StlReader.cc`, binary + ASCII, G4TessellatedSolid, loud failures on missing/empty/open/inverted meshes) instead of a CADMesh dependency; `meshes.parts`/`meshes.replace` config, `bl4s/mesh.py` (STL read/write, bounding boxes), `configs/baseline_mesh.yaml` with `cad/stl/baseline/*.stl`, `docs/onshape_export.md`. Mesh baseline matches the parametric one within errors (60-event test). 80 tests pass; all checkpoints done. Open: STEP is not converted in the env (export STL from Onshape); tessellated-solid navigation is slower than boxes for fine meshes.
- 2026-11-23, Checkpoint 9 (GUI shell and 3D geometry view): `python -m bl4s gui` launches Streamlit (`bl4s/gui/launch.py`, `app.py`); `geometry_view.py` builds Plotly Mesh3d boxes from `build_geometry` (colour by material or kind, transparency, labels, part filter, hover info); validation errors shown instead of the figure; streamlit, plotly, python-kaleido added to `environment.yml`. 87 tests pass (7 new, incl. `AppTest` load). Plots: `docs/plots/gui/cp9_geometry_*.png` (kaleido renders of the figure, not browser screenshots). Open: mesh parts drawn as bounding boxes; running tests regenerates the cp4/cp5 PNGs (left uncommitted).
- 2026-11-23, Checkpoint 10 (Settings panel and presets): `bl4s/gui/settings.py` (control state <-> config dict, preserves fields without controls; options read from `data/`), `data/coupling_media.yaml` (air, grease, silicone pad, mineral oil, tape, custom; values CONFIRM), sidebar controls, live validation with the 3D view updating, click-to-pick hit position (Plotly selection), preset save/load in `configs/` (name whitelist, no silent overwrite). 111 tests pass (24 new). Open: the Run button is present but disabled until cp11; no real-browser screenshots because the connected Chrome (`a6311811...`) is not the Browser 1 device ID in CLAUDE.md, so plots are kaleido renders; picking via real click not exercised (AppTest sets the selection state).
- 2026-11-23, Checkpoint 11 (Run and 3D event display): `bl4s/gui/runmanager.py` (background `bl4s_sim` process, progress from `/run/printProgress` lines in sim.log, cancel kills the process group, one run at a time), `runner.prepare()` split out of `run()`, `bl4s/gui/events3d.py` (Plotly charged tracks + capped photon paths by fate: SiPM 1, SiPM 2, absorbed, escaped, other; layer toggles, event picker), Run/Cancel buttons + progress fragment + Events tab in the app. 121 tests pass (10 new, real 100-event runs). Open: `run.printProgress` now written into every macro (progress is approximate: last started event id); photon sample is the first N created; no real-browser check of the progress bar (AppTest cannot tick the fragment timer).
- 2026-11-23, Checkpoint 12 (Results and A/B compare): `bl4s/gui/results.py` (matrix/breakdown/pulse-height figures from `analyse`, A - B difference with quadrature errors, light-yield difference, one-parameter sweep spec written and validated by the CLI loader, sweep plot), `RunQueue` (run A then B), `SweepManager`, Results / Compare A/B / Sweep tabs; analysis starts on request (the 10k-event run made the app hang). New config option `pad.per_sipm` (one separate pad per SiPM, no shared pad; `tests/test_pad_per_sipm.py`). 138 tests pass. Open: the requested physics test (`tests/test_physics_barrier.py`: absorber optical leakage == 0 and PTFE - absorber > 3 sigma) was NOT added because the simulation contradicts it: with separate pads, 300 events, X_optical(0->1) = 0.029 (bare slab, PTFE barrier), 0.040 (bare, absorber), 0.053 (absorber slab, PTFE), 0.065 (absorber slab, absorber barrier). Absorber is not zero and not below PTFE; needs a decision or a look at how light gets from segment 0 to SiPM 1 here (the old cp3 zero-leakage test uses a 3-segment tile with both SiPMs over the centre segment).
- 2026-11-23, Checkpoint 13 (Polish and docs): `bl4s/gui/export.py` (2x PNG export button on every figure via kaleido), `safe_main` (unexpected errors shown as a message), missing-build / missing-data-file / failed-run messages, README GUI guide with headless-Chromium screenshots (`scripts/gui_screenshots.py`, playwright-python added to `environment.yml`, `docs/plots/gui/cp13_app_*.png`), sweep tab warns when the coupling index cannot matter. 147 tests pass (9 new). Open: the checkpoint 12 barrier physics test (absorber optical leakage == 0, PTFE > absorber) is still missing because the simulation gives 0.04-0.065 for absorbers; the global `~/.claude/CLAUDE.md` Browser 1 line was not touched (the repo CLAUDE.md has no such line).

- 2026-11-23, Checkpoint 14 (Design variants in config): `pads` list (size, `position` or `at_sipm`, material), `dividers` (air / reflective / opaque, thickness, `span` pads|slab, surface preset; built as `divider` volumes with Geant4 border surfaces to world, segments and pad/SiPM parts), `sipm.spacing`/`count`; validation for SiPM not fully on a pad, overlapping pads, bad dividers; `pad`/`pad.per_sipm` configs unchanged (same boxes, tested). Presets A-E in `configs/designs/`; GUI Design dropdown plus SiPM spacing and divider-type controls; plots `docs/plots/cp14_design_a..e.png` (kaleido). 168 tests pass (21 new, incl. design D absorbing barrier + opaque divider = 0 leaked photons, air-divider control > 0, Geant4 overlap check on A-E). Findings: the cp12 "absorber leaks 0.04-0.065" was real light, not a bug: pads were 0.87 mm apart in air (pad -> air -> pad), and a divider only as long as the pads still lets 4 of 23,550 photons fly round its end (slab top -> air -> SiPM side); a wall spanning the slab (`span: slab`) gives 0. Designs C-E use `span: slab`. Open: designs A-C have an unsegmented slab so their segment crosstalk is not defined (hit segment = 0 only); the divider is a ptfe-material wall with the surface preset doing the optics.
- 2026-11-23, Checkpoint 15 (Onshape round trip): `bl4s/step.py` on conda-forge `python-gmsh` (OpenCASCADE reader; target unit forced to mm, so Onshape's metre files convert; added to `environment.yml`), roles by part-name rules plus a mapping YAML (exact name, `re:` regex, optional material/surface, `ignore`), `import-step` (config with frame shift report, no silent overwrite) and `export-step` (one named STEP product per part, files merged from per-part OpenCASCADE output because gmsh drops names on write). `cad/Scintillator_Pad_SiPM.step` imports as exactly the baseline boxes; every config in `configs/` and `configs/designs/` exports and re-imports to the same geometry; design D export -> import -> 60-event run gives identical analysis tables (same seed). README Onshape section, `docs/onshape_export.md` updated; plots `docs/plots/cp15_*.png`. 185 tests pass. Open: boxes only (curved parts are refused and pointed to the STL route); materials, surface presets and the source are not carried through STEP (defaults on import); the exported STEP was read back with gmsh, not opened in Onshape itself. Env note: I first tried `cadquery`, but it downgraded geant4 11.4.3 -> 11.4.2 and hdf5 2.2 -> 1.14, which broke the built `bl4s_sim` (libhdf5.320); I removed it and restored geant4 11.4.3 / hdf5 2.2 before any test run on the new env, so nothing was run on 11.4.2.
- 2026-11-23, Checkpoint 16 (Design study): `bl4s/design_study.py` + `python -m bl4s design-study` (designs A-E, 24-position beam grid x 150 events and 3000 cosmic muons each, same seeds; 125 runs, 21 min), common metric for segmented and unsegmented tiles (hit side, crosstalk by optical / particle / SiPM-internal / total, pe/MeV, uniformity = min/mean), ranked table `docs/plots/designs/ranking.csv`, per-run `runs.csv`, four plots in `docs/plots/designs/`, Designs tab (`bl4s/gui/designs.py`), one-page summary `docs/design_study.md`. Ranking by beam-grid total crosstalk: D 0.0014, E 0.0020, C 0.838, B 0.871, A 0.888; D/E give 36-38 % of A's light and uniformity 0.56-0.60 vs 0.81. 192 tests pass (7 new). Open: A-C have no segments, so their crosstalk is the share of one slab's light seen by the other SiPM (stated in the summary); SiPM saturation is not modelled; uniformity has no error estimate; optical constants still carry CONFIRM marks.
- 2026-11-24, Checkpoint 17 (Cleaner Onshape export): `export-step` names parts `Scintillator segment n`, `Barrier n`, `Pad n`, `Coupling n`, `SiPM n`, `Divider n` (`Reflective divider n` for reflective ones, so `import-step` still sees the divider type with no mapping YAML) and writes a STYLED_ITEM colour per role into the merged STEP (read back by OpenCASCADE in a test); OCC progress text is silenced at file-descriptor level and the command prints only the path. New `bl4s/featurescript.py` + `export-featurescript` writes `cad/<name>.fs` in the style of `cad/Features.txt`: every length is a feature parameter with the config value as default, corners are arithmetic on those parameters, bodies are named and coloured with setProperty. Tests (`tests/test_cp17_export.py`) evaluate the generated corner expressions and compare them with `build_geometry` for baseline, seg2x1, designs A-E, a reflective-divider and a coupling-layer variant. Open: the .fs and the coloured STEP were checked by parsing and by gmsh/OpenCASCADE, not opened in Onshape (no FeatureScript compiler here); segment counts, divider count and which pad hosts which SiPM are fixed when the file is generated (only lengths are parameters); `cad/Scintillator_Pad_SiPM.step` still has the old role-less names (unchanged, it is the Onshape original); env: `python-gmsh` was missing from the local env and was installed from the existing `environment.yml` entry (geant4 11.4.3 and hdf5 2.2.0 unchanged).
- 2026-11-24, Checkpoint 18 (Static showcase site): `bl4s/site.py` + `python -m bl4s build-site configs/site.yaml [--dry-run] [--force] [-o dir]` writes `site/` (gitignored): `bl4s/site_assets/` (index.html, app.js, style.css; Plotly.js 4.1.1 from the pinned CDN URL, the version bundled in the env's plotly) plus `data/<run key>/{geometry,events,results}.json`. Grid in `configs/site.yaml`: 5 designs x 3 barriers (ptfe, esr, absorber) x 2 couplings (grease, air) x 2 sources = 60 combinations, 36 distinct simulations (the barrier does nothing in unsegmented A-C, so they share a run); estimate printed first (22 min), actual full build 461 s; site is 2.8 MB, largest file 0.10 MB. Runs and payloads cached in `out/site_cache/` (second build: 0 to run). Page: 4 dropdowns (uncomputed options disabled, `exclude:` supported), 3D view with event picker and layer toggles, crosstalk with errors, light yield, pulse heights, ranked design comparison, About, provisional-constants note, URL-hash state, phone layout. 207 tests pass (7 new incl. headless Chromium: load, design change, disabled option, layer toggle, no sideways scroll at 390 px). Plots: `docs/plots/site/cp18_site_desktop.png`, `cp18_site_phone.png`. Not deployed. Open: not checked on a real phone or against the live CDN (the test serves the same Plotly version from the installed package); no SRI hash on the CDN script; beam runs use one hit point (-12, 0); 300/600 events give large errors for design D/E (crosstalk ~1e-3 with 20-30 % relative error); `site.yaml` is excluded from the GUI preset list.
- 2026-11-28, Checkpoint 19 (Two-tile design F): `tiles` + `barriers` config (any box, any position), pads/SiPMs with `tile` and `face`, barrier surface also from pads/SiPMs for independent barriers; `import-step` handles the assembly (placements applied, duplicate names numbered with a warning, `ignore` role listed, `--include-case` = Walls/Bottom as PLA meshes); `configs/designs/F.yaml`, GUI, design study A-F (38 min) and site grid (72 combinations, 48 runs). A-E and old configs build identical geometry (`tests/golden_geometry.json`). 240 tests pass. F: beam crosstalk 0.00022 (SiPM-internal only), cosmic 0.008, 456 pe/MeV, uniformity 0.90. PR: see GitHub (branch `cp19-two-tile-design`). Open: the assembly STEP is not committed (user's file; two import tests skip without it); the CAD barrier has rounded ends, imported as its bounding box; F's zero optical leakage assumes an opaque barrier and no casing reflections; F uses a scaled beam grid and a larger cosmic plane; PLA properties are placeholders (CONFIRM); no FeatureScript export for tiles; casing runs checked with 5 events only.
