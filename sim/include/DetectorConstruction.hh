#pragma once
#include <map>
#include <set>
#include <string>
#include "G4VUserDetectorConstruction.hh"
class G4LogicalVolume;
class DetectorConstruction : public G4VUserDetectorConstruction {
 public:
  explicit DetectorConstruction(std::string geometryJson) : fPath(std::move(geometryJson)) {}
  G4VPhysicalVolume* Construct() override;
  bool IsScintillator(const G4LogicalVolume* lv) const { return fScint.count(lv) > 0; }
  // Segment index of a scintillator volume, or -1 for anything else.
  int SegmentIndex(const G4LogicalVolume* lv) const { auto it = fSeg.find(lv); return it == fSeg.end() ? -1 : it->second; }
  // SiPM index of a SiPM volume, or -1 for anything else.
  int SiPMIndex(const G4LogicalVolume* lv) const { auto it = fSipm.find(lv); return it == fSipm.end() ? -1 : it->second; }
 private:
  std::string fPath;
  std::set<const G4LogicalVolume*> fScint;
  std::map<const G4LogicalVolume*, int> fSeg;
  std::map<const G4LogicalVolume*, int> fSipm;
};
