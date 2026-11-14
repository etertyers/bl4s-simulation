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
cd build && ./bl4s_sim run.mac      # 100 x 1 GeV mu- -> edep.root
python -m bl4s --help
pytest -q
```
