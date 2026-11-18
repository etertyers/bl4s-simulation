#pragma once
#include <vector>
#include "G4UserRunAction.hh"
class RunAction : public G4UserRunAction {
 public:
  void BeginOfRunAction(const G4Run*) override;
  void EndOfRunAction(const G4Run*) override;
  int TracksNtuple() const { return 3; }
  // Trajectory points of the track being written to the 'tracks' ntuple (vector columns bind to these).
  std::vector<double> trkX, trkY, trkZ;
};
