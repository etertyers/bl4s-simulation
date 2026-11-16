#include "DetectorConstruction.hh"
#include "G4NistManager.hh"
#include "G4Box.hh"
#include "G4LogicalVolume.hh"
#include "G4PVPlacement.hh"
#include "G4SystemOfUnits.hh"

G4VPhysicalVolume* DetectorConstruction::Construct() {
  auto* nist = G4NistManager::Instance();
  auto* air = nist->FindOrBuildMaterial("G4_AIR");
  auto* ps = nist->FindOrBuildMaterial("G4_POLYSTYRENE");
  auto* worldS = new G4Box("World", 100 * mm, 100 * mm, 100 * mm);
  auto* worldL = new G4LogicalVolume(worldS, air, "World");
  auto* worldP = new G4PVPlacement(nullptr, {}, worldL, "World", nullptr, false, 0, true);
  auto* slabS = new G4Box("Slab", 25 * mm, 25 * mm, 5 * mm);  // 50 x 50 x 10 mm
  fSlab = new G4LogicalVolume(slabS, ps, "Slab");
  new G4PVPlacement(nullptr, G4ThreeVector(0, 0, -5 * mm), fSlab, "Slab", worldL, false, 0, true);
  return worldP;
}
