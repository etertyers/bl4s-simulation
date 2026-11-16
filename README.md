# bl4s-simulation

Geant4 simulation of optical crosstalk in a plastic scintillator for the SAGE BL4S team. See `CLAUDE.md` and `PLAN.md`.

## Setup (macOS)
```
brew install micromamba gh
micromamba env create -f environment.yml && micromamba activate bl4s-sim
cmake -S sim -B build -DCMAKE_BUILD_TYPE=Release && cmake --build build -j
```
`environment.yml` includes the `expat` and `zlib` dev packages. Without their headers, CMake picks the older macOS SDK copies and Geant4 refuses to configure; `sim/CMakeLists.txt` also points at the active conda env.

## Run
```
python -m bl4s run configs/baseline.yaml                    # validate, write out/<run_id>/, run bl4s_sim
python -m bl4s run configs/seg2x1.yaml --geometry-only      # geometry + Geant4 overlap check only
python -m bl4s --help
pytest -q
```
Each run directory holds `config.yaml`, `geometry.json`, `run.mac`, `provenance.json` (git commit, seed) and `sim.log`.
Python validates the YAML and writes `geometry.json`; `bl4s_sim <geometry.json> <macro>` only reads that JSON.
