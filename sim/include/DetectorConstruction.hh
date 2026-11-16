#pragma once
#include "G4VUserDetectorConstruction.hh"
class G4LogicalVolume;
class DetectorConstruction : public G4VUserDetectorConstruction {
 public:
  G4VPhysicalVolume* Construct() override;
  G4LogicalVolume* Slab() const { return fSlab; }
 private:
  G4LogicalVolume* fSlab = nullptr;
};
