# bl4s-simulation

## Project
Geant4 simulation that predicts optical crosstalk in a homemade plastic scintillator for the SAGE CERN Beamline for Schools (BL4S) team. A particle hits the tile; the sim tracks scintillation light to each SiPM and reports how much signal shows up in the "wrong" detector. The design is a rough draft, so everything physical is a config parameter.

Baseline geometry (from Onshape, `cad/Scintillator_Pad_SiPM.step`, metres in file): slab 50 x 50 x 10 mm (z -10..0 mm), optical pad 16 x 8 x 1 mm on top (z 0..1), two SiPMs 7.13 x 7.13 x 0.7 mm at x = -4 and +4 mm on the pad. Optional segmentation of the slab into N segments with barriers between them.

## Stack
- C++17 Geant4 11.x (multithreaded) built with CMake: physics, geometry, ROOT ntuple output via G4AnalysisManager.
- Python 3.11: YAML config + validation (pydantic), sweep runner, analysis (uproot, numpy, pandas, matplotlib), tests (pytest).
- GUI: Streamlit + Plotly (browser app, pure Python, reuses config/runner/analysis).
- One conda-forge environment via micromamba (`environment.yml`). ROOT itself is not needed.

## Setup (sandbox Mac)
```
brew install micromamba gh
micromamba env create -f environment.yml && micromamba activate bl4s-sim
cmake -S sim -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
```
Env vars I supply: `NTFY_TOPIC`. At the start of each task check it is set and `gh auth status` passes; if not, notify me (or tell me in the session if ntfy itself is unavailable) and stop.

## Commands
- Build: `cmake --build build -j`
- Run: `python -m bl4s run configs/<name>.yaml` (validates, writes macro, runs `build/bl4s_sim`, writes `out/<run_id>/`)
- Sweep: `python -m bl4s sweep configs/sweeps/<name>.yaml`
- Analyse: `python -m bl4s analyse out/<run_id>` (crosstalk table + plots in `out/<run_id>/plots/`)
- GUI: `python -m bl4s gui` (opens the browser app; user presets saved in `configs/`)
- Test: `pytest -q` (focused: `pytest -q tests/test_<area>.py`)

## Architecture
- `sim/` C++ Geant4 app. `DetectorConstruction` builds boxes from a generated geometry macro/JSON; `materials/` and `surfaces/` read property tables; `PrimaryGenerator` samples primaries from `source.json` (beam, cosmic, Sr-90; GPS was dropped in cp4 because its user histograms were not reproducible in MT); `SteppingAction` records optical photons reaching a SiPM face (event, sipm id, time, wavelength, origin segment, origin process, whether the creating charged particle crossed a segment boundary).
- `bl4s/` Python package: `config.py` (schema + validation), `runner.py`, `sipm.py` (PDE from CSV, dark counts, internal crosstalk, gain spread, threshold), `analysis.py`, `plots.py`, `cli.py`.
- `bl4s/gui/` Streamlit app: config<->controls mapping, Plotly 3D geometry and event views, background run manager, results and A/B compare. No physics here, only calls into `config`, `runner`, `analysis`, `sweep`.
- `data/materials/*.yaml`, `data/surfaces/*.yaml` (UNIFIED presets: ptfe, esr, al_foil, tyvek, paper, bare), `data/sipm/*.csv|yaml`, `configs/` example runs.
- `bl4s/step.py` (cp15): STEP <-> config via conda-forge gmsh/cadquery, part-name role mapping YAML, metres->mm. `configs/designs/` presets A-E. `bl4s/gui/` has a Design dropdown and Designs tab.
- `cad/` Onshape STEP exports.

## Conventions
- Units: mm, ns, MeV, nm in all configs; convert once at the C++ boundary with CLHEP units.
- Every output stores its config, git commit and random seed so any run can be repeated exactly.
- Fail loudly: invalid config, missing data file, or geometry overlap stops the run with a clear message. Never substitute silent defaults.
- Crosstalk is reported as optical leakage, particle leakage, SiPM internal crosstalk, and total, each with a statistical uncertainty.
- Keep physics constants in data files with a source comment, not in code.

## Scope
v1: parametric geometry with optional segmentation and barriers; material library (polystyrene+PPO+POPOP default, PVT, resin); scintillation + Birks; bulk absorption and Rayleigh; generic thin coupling layer (index, thickness, absorption); UNIFIED surface presets; sources: configurable beam, cosmic muons (cos^2), Sr-90/Y-90; SiPM response from CSV; photoelectrons + threshold; crosstalk matrix; sweeps; static event pictures; design variants (list of coupling pads, dividers, SiPM spacing, presets A-E); STEP/STL mesh import and STEP round trip with Onshape (import-step, export-step); design study (A-E ranked); interactive browser GUI (3D geometry, settings, runs, 3D events, results, A/B compare).

Out of scope: Qt/desktop viewer, WLS sheets, light guides, ESP32 or front-end electronics model, casing geometry, LUT-Davis tables.

## Plan
Work from PLAN.md, one checkpoint per task, in order. Append to its progress log when done.

## Definition of done (per checkpoint)
Acceptance criteria in PLAN.md met, `pytest -q` passes, plots for the checkpoint saved under `docs/plots/` and listed in the PR, PR opened and notification sent.

## Working rules
- Plan before big changes. Ask (by notification) before adding dependencies outside `environment.yml` or touching anything outside the repo.
- Do not launch subagents or parallel agents unless I explicitly ask. Work in the main session.
- Don't explore the codebase broadly. Read only files needed for the current checkpoint; use targeted searches.
- Don't re-read files you just wrote. Don't paste large outputs (logs, lockfiles, big diffs, ROOT dumps); check exit codes and print only relevant lines.
- Run focused tests for what changed; run the full suite before opening a PR. Keep test runs small (about 100 events).
- Don't commit `out/`, `build/` or ROOT files (keep them in `.gitignore`).
- One checkpoint per task: after the PR is opened and the notification sent, stop.
- If the work will take far longer than the checkpoint planned, stop and notify me instead of pushing through.

## Git & GitHub
- Work on the branch Emdash created for the task. Don't create or switch branches; never commit to `main`.
- At task start: `git fetch origin`; if the branch isn't based on the latest `origin/main`, rebase onto it first.
- Commit as you go. When done: push, then `gh pr create`. Title = checkpoint name. Body: goal, what changed, how it was verified (tests and commands run), plots, open issues.
- After opening the PR: notify, then stop and wait for my review and merge.

## Notifications
Title: `bl4s-simulation`. Never write the topic value into any file.
```
curl -s -H "Title: bl4s-simulation" -H "Tags: <tag>" -d "<message>" "https://ntfy.sh/$NTFY_TOPIC" || true
```
Send when: a PR is opened (checkpoint name + PR URL, tag `white_check_mark`); you are blocked or need a decision (what you need, tag `warning`); the whole project is done (tag `tada`). Notification failures must never stop the work.
