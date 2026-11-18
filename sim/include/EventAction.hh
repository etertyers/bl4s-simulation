#pragma once
#include "G4UserEventAction.hh"
class EventAction : public G4UserEventAction {
 public:
  void BeginOfEventAction(const G4Event*) override;
  void EndOfEventAction(const G4Event*) override;
  void AddEdep(double raw, double quenched) { fEdep += raw; fEdepQ += quenched; }
  void AddPhoton(int process) { (process == 1 ? fNScint : process == 2 ? fNCer : fNOther)++; }
  int EventID() const { return fEventID; }
  void SetHitSegment(int s) { if (fHitSegment < 0) fHitSegment = s; }
 private:
  int fEventID = -1;
  int fHitSegment = -1;
  double fEdep = 0., fEdepQ = 0.;
  long fNScint = 0, fNCer = 0, fNOther = 0;
};
