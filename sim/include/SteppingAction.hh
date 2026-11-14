#pragma once
#include "G4UserSteppingAction.hh"
class EventAction;
class SteppingAction : public G4UserSteppingAction {
 public:
  explicit SteppingAction(EventAction* ea) : fEvent(ea) {}
  void UserSteppingAction(const G4Step*) override;
 private:
  EventAction* fEvent;
};
