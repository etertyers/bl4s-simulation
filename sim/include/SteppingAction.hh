#pragma once
#include "G4UserSteppingAction.hh"
class EventAction;
class DetectorConstruction;
class SteppingAction : public G4UserSteppingAction {
 public:
  SteppingAction(EventAction* ea, const DetectorConstruction* det) : fEvent(ea), fDet(det) {}
  void UserSteppingAction(const G4Step*) override;
 private:
  EventAction* fEvent;
  const DetectorConstruction* fDet;
};
