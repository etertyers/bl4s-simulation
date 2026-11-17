# bl4s-simulation

Geant4 simulation of optical crosstalk in a plastic scintillator for the SAGE BL4S team. See `CLAUDE.md` and `PLAN.md`.

## Setup (macOS)
The micromamba root is `~/.local/share/mamba` and the environment is `bl4s-sim` inside it. Never create environments under `/opt/homebrew`.
```
brew install micromamba gh
export MAMBA_ROOT_PREFIX=$HOME/.local/share/mamba            # add to ~/.zshrc
micromamba env create -n bl4s-sim -f environment.yml          # once; creates ~/.local/share/mamba/envs/bl4s-sim
micromamba activate bl4s-sim                                  # every new shell (sets CONDA_PREFIX)
cmake -S sim -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
```
Without an activated shell, prefix commands with `micromamba run -n bl4s-sim`, e.g. `micromamba run -n bl4s-sim cmake --build build -j`.

Build isolation: `sim/CMakeLists.txt` requires `$CONDA_PREFIX` (it stops with an error if the env is not active), searches only that prefix,
and ignores `/opt/homebrew` and `/usr/local`, so Geant4, expat, zlib, freetype and friends come from the env. A post-build step fails the build
if `otool -L build/bl4s_sim` lists anything under `/opt/homebrew`, and `tests/test_cp3_optics.py` checks the same. After switching environments,
rebuild from scratch (`rm -rf build`).

`environment.yml` includes the `expat` and `zlib` dev packages. Without their headers, CMake picks the older macOS SDK copies and Geant4 refuses to configure.

## Run
```
python -m bl4s run configs/baseline.yaml                    # validate, write out/<run_id>/, run bl4s_sim
python -m bl4s run configs/seg2x1.yaml --geometry-only      # geometry + Geant4 overlap check only
python -m bl4s --help
pytest -q
```
Each run directory holds `config.yaml`, `geometry.json`, `run.mac`, `provenance.json` (git commit, seed) and `sim.log`.
Python validates the YAML and writes `geometry.json`; `bl4s_sim <geometry.json> <macro>` only reads that JSON.

## Optical physics (checkpoint 3)
`bl4s_sim` runs FTFP_BERT plus `G4OpticalPhysics`: scintillation with Birks quenching, bulk absorption, Rayleigh scattering and boundary processes.
Cerenkov is on and its photons are tagged. Optical properties live in the data files (each value has a source or a CONFIRM note):
`data/materials/*.yaml` (`optics:` block: refractive index, absorption and Rayleigh length, scintillation yield/spectrum/time constants, Birks constant)
and `data/surfaces/*.yaml` (UNIFIED presets `ptfe, esr, al_foil, tyvek, paper, bare`, plus `absorber`, a perfect absorber for diagnostics).
A wrap preset is an opaque reflector (reflect with probability `reflectivity`, otherwise absorb); `bare` is a polished interface to air.
`slab` is applied between the scintillator and air, `barrier` between a segment (or an air gap) and a barrier. The coupling layer between pad and SiPM
takes its index, thickness and absorption length from the config.

Each run writes `sim.root` with two ntuples:
- `events`: `event_id, edep_MeV, edep_quenched_MeV, n_scint_photons, n_cerenkov_photons`
- `photons` (one row per photon transmitted into a SiPM face, before any PDE): `event_id, sipm, time_ns, wavelength_nm, origin_segment, process (1 scintillation, 2 Cerenkov), particle_leak`
  (`origin_segment` -1 means created outside the slab, e.g. Cerenkov in the pad; `particle_leak` = the creating charged particle had already visited more than one segment).
