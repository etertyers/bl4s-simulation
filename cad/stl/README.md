# STL parts for the mesh-import geometry

`baseline/` holds the baseline tile as one ASCII STL per part (mm, simulation frame: slab z -10..0 mm, pad z 0..1 mm,
SiPMs on the pad at x = -4 and +4 mm), generated with `bl4s.mesh.write_stl` from the Onshape dimensions.
Real exports from Onshape go here too: see `docs/onshape_export.md`.
