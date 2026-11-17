#pragma once
#include <string>
class G4VSolid;
// Read an STL file (binary or ASCII) into a G4TessellatedSolid. Coordinates are multiplied by scale (file units
// to mm) and shifted by offset (mm). Fails loudly on a missing/empty/malformed file or a non-closed solid.
G4VSolid* ReadStl(const std::string& path, const std::string& name, double scale, const double offset[3]);
