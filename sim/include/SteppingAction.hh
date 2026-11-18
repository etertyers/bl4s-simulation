#pragma once
#include "G4UserSteppingAction.hh"
class EventAction;
class DetectorConstruction;
class TrackingAction;
class SteppingAction : public G4UserSteppingAction {
 public:
  SteppingAction(EventAction* ea, const DetectorConstruction* det, TrackingAction* tr = nullptr)
      : fEvent(ea), fDet(det), fTracking(tr) {}
  void UserSteppingAction(const G4Step*) override;
 private:
  EventAction* fEvent;
  const DetectorConstruction* fDet;
  TrackingAction* fTracking;
};
