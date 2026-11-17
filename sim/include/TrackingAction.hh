#pragma once
#include <array>
#include <map>
#include <set>
#include <string>
#include <vector>
#include "G4UserTrackingAction.hh"
class EventAction;
class RunAction;

// Records trajectories (for event pictures) into the 'tracks' ntuple for the events listed in pictures.json:
// every charged/neutral non-optical track, plus the first photon_sample optical photons of the event.
class TrackingAction : public G4UserTrackingAction {
 public:
  TrackingAction(const std::string& picturesJson, RunAction* run, EventAction* ev);
  void PreUserTrackingAction(const G4Track*) override;
  void PostUserTrackingAction(const G4Track*) override;
  bool Recording() const { return fRecording; }
  void AddPoint(double x, double y, double z) { fX.push_back(x); fY.push_back(y); fZ.push_back(z); }
  bool EventSelected(int id) const { return fEvents.count(id) > 0; }

 private:
  std::set<int> fEvents;
  int fPhotonSample = 0;
  RunAction* fRun;
  EventAction* fEvent;
  bool fRecording = false;
  int fLastEvent = -1, fPhotonsRecorded = 0;
  std::vector<double> fX, fY, fZ;
  std::map<int, std::array<std::vector<double>, 3>> fSuspended;  // trajectories of tracks waiting to resume
};
