# Exporting parts from Onshape for the mesh geometry

The simulation reads STL files (binary or ASCII) with `sim/src/StlReader.cc`; STEP files are kept in `cad/` for
reference only (no STEP converter is in the environment, and Onshape exports STL directly).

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
