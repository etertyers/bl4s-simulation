#pragma once
#include <string>
#include "G4VUserActionInitialization.hh"
class DetectorConstruction;
class ActionInitialization : public G4VUserActionInitialization {
 public:
  ActionInitialization(const DetectorConstruction* det, std::string sourceJson) : fDet(det), fSource(std::move(sourceJson)) {}
  void BuildForMaster() const override;
  void Build() const override;
 private:
  const DetectorConstruction* fDet;
  std::string fSource;  // empty: geometry-only run, no primaries
};
