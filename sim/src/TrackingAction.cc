#include "TrackingAction.hh"
#include <fstream>
#include <nlohmann/json.hpp>
#include "EventAction.hh"
#include "RunAction.hh"
#include "TrackInfo.hh"
#include "G4AnalysisManager.hh"
#include "G4OpticalPhoton.hh"
#include "G4Step.hh"
#include "G4SystemOfUnits.hh"
#include "G4Track.hh"
#include "G4VProcess.hh"

TrackingAction::TrackingAction(const std::string& picturesJson, RunAction* run, EventAction* ev) : fRun(run), fEvent(ev) {
  if (picturesJson.empty()) return;
  std::ifstream in(picturesJson);
  if (!in) G4Exception("TrackingAction", "bl4s030", FatalException, ("cannot open " + picturesJson).c_str());
  nlohmann::json j = nlohmann::json::parse(in);
  for (int id : j.at("events").get<std::vector<int>>()) fEvents.insert(id);
  fPhotonSample = j.at("photon_sample").get<int>();
}

void TrackingAction::PreUserTrackingAction(const G4Track* track) {
  const int ev = fEvent->EventID();
  if (ev != fLastEvent) { fLastEvent = ev; fPhotonsRecorded = 0; fSuspended.clear(); }
  fRecording = false;
  if (!EventSelected(ev)) return;
  auto it = fSuspended.find(track->GetTrackID());
  if (it != fSuspended.end()) {  // resumed after fSuspend: continue the stashed trajectory
    fX = std::move(it->second[0]); fY = std::move(it->second[1]); fZ = std::move(it->second[2]);
    fSuspended.erase(it);
    fRecording = true;
    return;
  }
  const bool photon = track->GetDefinition() == G4OpticalPhoton::OpticalPhotonDefinition();
  if (photon) {
    if (fPhotonsRecorded >= fPhotonSample) return;
    ++fPhotonsRecorded;
  }
  fRecording = true;
  fX.clear(); fY.clear(); fZ.clear();
  const auto p = track->GetVertexPosition();
  AddPoint(p.x() / mm, p.y() / mm, p.z() / mm);
}

void TrackingAction::PostUserTrackingAction(const G4Track* track) {
  if (!fRecording) return;
  fRecording = false;
  if (track->GetTrackStatus() == fSuspend) {  // will be resumed (secondaries are tracked first): stash the points
    fSuspended[track->GetTrackID()] = {fX, fY, fZ};
    return;
  }
  // Fate: 1 detected at a SiPM (set by SteppingAction), 2 absorbed in the bulk, 3 absorbed at a surface,
  // 4 left the world, 0 stopped otherwise (charged particles: end of range / decay / interaction).
  int fate = 0, sipm = -1;
  auto* info = dynamic_cast<TrackInfo*>(track->GetUserInformation());
  if (info && info->detectedSipm >= 0) { fate = 1; sipm = info->detectedSipm; }
  else if (const auto* step = track->GetStep()) {
    const auto* post = step->GetPostStepPoint();
    const auto* proc = post->GetProcessDefinedStep();
    const std::string name = proc ? proc->GetProcessName() : "";
    if (post->GetStepStatus() == fWorldBoundary) fate = 4;
    else if (name == "OpAbsorption") fate = 2;
    else if (name == "OpBoundary") fate = 3;
  }
  auto* am = G4AnalysisManager::Instance();
  const int nt = fRun->TracksNtuple();
  am->FillNtupleIColumn(nt, 0, fEvent->EventID());
  am->FillNtupleIColumn(nt, 1, track->GetTrackID());
  am->FillNtupleIColumn(nt, 2, track->GetParentID());
  am->FillNtupleIColumn(nt, 3, track->GetDefinition()->GetPDGEncoding());
  am->FillNtupleIColumn(nt, 4, fate);
  am->FillNtupleIColumn(nt, 5, sipm);
  am->FillNtupleDColumn(nt, 6, track->GetVertexKineticEnergy() / MeV);
  fRun->trkX = fX; fRun->trkY = fY; fRun->trkZ = fZ;
  am->AddNtupleRow(nt);
}
