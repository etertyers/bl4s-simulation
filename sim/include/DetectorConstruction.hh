#pragma once
#include <set>
#include <string>
#include "G4VUserDetectorConstruction.hh"
class G4LogicalVolume;
class DetectorConstruction : public G4VUserDetectorConstruction {
 public:
  explicit DetectorConstruction(std::string geometryJson) : fPath(std::move(geometryJson)) {}
  G4VPhysicalVolume* Construct() override;
  bool IsScintillator(const G4LogicalVolume* lv) const { return fScint.count(lv) > 0; }
 private:
  std::string fPath;
  std::set<const G4LogicalVolume*> fScint;
};
