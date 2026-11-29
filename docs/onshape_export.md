# Exporting parts from Onshape for the mesh geometry

Two routes: **STEP** (boxes only, round trip with the config, below) and **STL** (any shape, the rest of this page).
The simulation reads STL files (binary or ASCII) with `sim/src/StlReader.cc`.

## STEP round trip (boxes)

`python -m bl4s import-step cad/<file>.step [--mapping map.yaml] [-o configs/<name>.yaml]` reads the STEP with gmsh's
OpenCASCADE reader and writes a config. `python -m bl4s export-step configs/<name>.yaml [-o cad/<name>.step]` writes a
config's parts as a STEP file (millimetres), which Onshape imports as separate parts named by role and index
(`Scintillator segment 1`, `Barrier 1`, `Pad 1`, `SiPM 1`, `Divider 1`) and coloured by role. `python -m bl4s export-featurescript
configs/<name>.yaml` writes `cad/<name>.fs`, an editable Onshape feature with the dimensions as parameters.

- **Units:** Onshape STEP files are in metres. The reader converts from whatever unit the file declares to mm.
- **Roles by part name** (case-insensitive, first match): `sipm|mppc|photodiode|pmt`, `coupl|grease|glue`,
  `reflector|wrap|foil|tyvek|ptfe|esr|mirror`, `barrier|divider|separator|septum|wall`, `pad|cookie|interface`,
  `scintillator|slab|tile|segment|plastic|ej-NNN|bc-NNN`. A part that matches nothing stops the import and the message
  lists its name. Map it, or override a rule, in a YAML:
  ```yaml
  parts:
    "Block A": scintillator
    "re:^Wall": {role: barrier, surface: absorber}   # `re:` = regex; optional material and surface
    "Cable": ignore
  ```
- **Frame:** the scintillator is centred in x, y and its top moved to z = 0; the shift is printed and written into the config.
- **What the config gets:** scintillator parts form the slab or an nx x ny grid, barrier/reflector parts below the slab
  top become segment barriers, parts above it between two pads become dividers (barrier = opaque, reflector =
  reflective), SiPM order is by x then y. Materials, surface presets, source and run settings are defaults (PTFE
  barrier, bare slab, 1 GeV muon at the centre): edit the YAML. The export does not carry them either.
- **Limits:** every part must be a box (checked by volume). Curved parts: use the STL route.

- **Assemblies and separate tiles (checkpoint 19).** An assembly STEP works directly: instance placements are applied,
  and parts that share a name are numbered (`SiPM 1 #1`, `SiPM 1 #2`) with a warning; a mapping entry may use either form.
  Electronics, wires, connectors and the casing (`Walls`, `Bottom`) get the role `ignore` and are listed in the output.
  Anything that is not one slab with everything on top (bottom or side pads, a barrier reaching past the scintillator)
  is imported as `tiles`, `barriers` and pads/SiPMs with a `face` (`top`, `bottom`, `x-`, `x+`, `y-`, `y+`). A barrier
  that fills at least 95 % of its bounding box (rounded edges) is imported as that box, with a warning.
- `--include-case` also writes `Walls`, `Bottom` (and a barrier that is not a true box) as STL files in
  `cad/stl/<config name>/` and adds them under `meshes.parts`, the casing as passive PLA (`data/materials/pla.yaml`;
  no optical properties, so light reaching it is absorbed). Mesh runs are slower and the STL files are needed to rerun.

1. In the Part Studio, right-click each part (slab, pad, each SiPM, barriers, ...) and choose **Export**.
2. Format **STL**, STL format **Binary** (ASCII also works), Units **Millimeter**, Resolution **Fine** (or custom:
   angle deviation about 5 deg, chord deviation about 0.01 mm). One file per part: do not export the whole
   Part Studio as a single STL.
3. Export in the Part Studio frame so that all parts share one coordinate system. If the Onshape frame differs
   from the simulation frame (slab top at z = 0, centred in x and y), set `offset` (mm) per part in the config;
   if the file is in metres, set `scale: 1000`.
4. Put the files under `cad/stl/<design>/` and list them in the config:

```yaml
meshes:
  replace: [slab, pad, sipm]          # parametric parts these meshes stand in for
  parts:
    - {name: Slab,   file: cad/stl/baseline/slab.stl,   kind: segment, segment_index: 0, material: polystyrene_ppo_popop}
    - {name: Pad,    file: cad/stl/baseline/pad.stl,    kind: pad,  material: silicone}
    - {name: SiPM_0, file: cad/stl/baseline/sipm_0.stl, kind: sipm, sipm_index: 0, material: silicon}
    - {name: SiPM_1, file: cad/stl/baseline/sipm_1.stl, kind: sipm, sipm_index: 1, material: silicon}
```

`kind` gives the part its role: `segment` (scintillator; the slab surface preset applies to it), `barrier` (the
barrier preset applies between segments and this part), `pad`, `coupling`, `sipm` (photons are counted on it),
`other` (passive). Materials come from `data/materials/`. Each mesh must be closed with outward normals; the run
stops if a file is missing, empty, open/inverted (non-positive volume) or overlaps another part (Geant4 check).
`configs/baseline_mesh.yaml` is the mesh version of the baseline tile.
