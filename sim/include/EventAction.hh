#pragma once
#include "G4UserEventAction.hh"
class EventAction : public G4UserEventAction {
 public:
  void BeginOfEventAction(const G4Event*) override { fEdep = 0.; }
  void EndOfEventAction(const G4Event*) override;
  void Add(double e) { fEdep += e; }
 private:
  double fEdep = 0.;
};
