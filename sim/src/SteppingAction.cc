#include "SteppingAction.hh"
#include "DetectorConstruction.hh"
#include "EventAction.hh"
#include "TrackingAction.hh"
#include "TrackInfo.hh"
#include "G4AnalysisManager.hh"
#include "G4LossTableManager.hh"
#include "G4EmSaturation.hh"
#include "G4OpBoundaryProcess.hh"
#include "G4OpticalPhoton.hh"
#include "G4PhysicalConstants.hh"
#include "G4ProcessManager.hh"
#include "G4Step.hh"
#include "G4SystemOfUnits.hh"
#include "G4Track.hh"
#include "G4VPhysicalVolume.hh"
#include "G4VProcess.hh"

namespace {
G4OpBoundaryProcess* FindBoundaryProcess() {
  static thread_local G4OpBoundaryProcess* proc = nullptr;
  if (!proc) {
    auto* pm = G4OpticalPhoton::OpticalPhoton()->GetProcessManager();
    auto* v = pm->GetPostStepProcessVector(typeDoIt);
    for (std::size_t i = 0; i < v->entries(); ++i)
      if ((proc = dynamic_cast<G4OpBoundaryProcess*>((*v)[i]))) break;
    if (!proc) G4Exception("SteppingAction", "bl4s011", FatalException, "OpBoundary process not found");
  }
  return proc;
}

int ProcessCode(const G4VProcess* p) {
  if (!p) return 3;
  const auto& n = p->GetProcessName();
  return n == "Scintillation" ? 1 : n == "Cerenkov" ? 2 : 3;
}
}  // namespace

void SteppingAction::UserSteppingAction(const G4Step* s) {
  G4Track* track = s->GetTrack();
  auto* pre = s->GetPreStepPoint();
  auto* prePV = pre->GetPhysicalVolume();
  if (!prePV) return;
  auto* preLV = prePV->GetLogicalVolume();
  if (fTracking && fTracking->Recording()) {
    const auto p = s->GetPostStepPoint()->GetPosition();
    fTracking->AddPoint(p.x() / mm, p.y() / mm, p.z() / mm);
  }

  if (track->GetDefinition() == G4OpticalPhoton::OpticalPhotonDefinition()) {
    // Detection: the photon is transmitted through a SiPM face. Reflections off the face do not count.
    auto* post = s->GetPostStepPoint();
    if (post->GetStepStatus() != fGeomBoundary || !post->GetPhysicalVolume()) return;
    int sipm = fDet->SiPMIndex(post->GetPhysicalVolume()->GetLogicalVolume());
    if (sipm < 0 || post->GetPhysicalVolume()->GetLogicalVolume() == preLV) return;
    if (FindBoundaryProcess()->GetStatus() != FresnelRefraction) return;
    auto* info = dynamic_cast<TrackInfo*>(track->GetUserInformation());
    auto* am = G4AnalysisManager::Instance();
    am->FillNtupleIColumn(1, 0, fEvent->EventID());
    am->FillNtupleIColumn(1, 1, sipm);
    am->FillNtupleDColumn(1, 2, post->GetGlobalTime() / ns);
    am->FillNtupleDColumn(1, 3, h_Planck * c_light / post->GetKineticEnergy() / nm);
    am->FillNtupleIColumn(1, 4, info ? info->originSegment : -1);
    am->FillNtupleIColumn(1, 5, info ? info->process : 0);
    am->FillNtupleIColumn(1, 6, info && info->particleLeak ? 1 : 0);
    am->AddNtupleRow(1);
    if (info) info->detectedSipm = sipm;
    track->SetTrackStatus(fStopAndKill);
    return;
  }

  // Charged / neutral particles: remember which segments this track has visited.
  auto* info = dynamic_cast<TrackInfo*>(track->GetUserInformation());
  if (!info) {
    info = new TrackInfo();
    track->SetUserInformation(info);
  }
  int seg = fDet->SegmentIndex(preLV);
  if (seg >= 0) info->segmentMask |= (std::uint64_t{1} << seg);
  if (seg >= 0 && track->GetParentID() == 0) fEvent->SetHitSegment(seg);
  if (fDet->IsScintillator(preLV)) {
    double edep = s->GetTotalEnergyDeposit();
    fEvent->AddEdep(edep, G4LossTableManager::Instance()->EmSaturation()->VisibleEnergyDepositionAtAStep(s));
  }

  // Secondaries made in this step inherit the visited-segment mask; photons get their origin tags.
  for (const G4Track* sec : *s->GetSecondaryInCurrentStep()) {
    auto* si = new TrackInfo();
    si->segmentMask = info->segmentMask;
    if (sec->GetDefinition() == G4OpticalPhoton::OpticalPhotonDefinition()) {
      si->process = ProcessCode(sec->GetCreatorProcess());
      si->originSegment = seg;
      si->particleLeak = __builtin_popcountll(info->segmentMask) > 1;
      fEvent->AddPhoton(si->process);
    }
    sec->SetUserInformation(si);
  }
}
