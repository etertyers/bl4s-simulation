#include "EventAction.hh"
#include "G4AnalysisManager.hh"
#include "G4Event.hh"
#include "G4PrimaryParticle.hh"
#include "G4PrimaryVertex.hh"
#include "G4SystemOfUnits.hh"

void EventAction::BeginOfEventAction(const G4Event* ev) {
  fEventID = ev->GetEventID();
  fEdep = fEdepQ = 0.;
  fNScint = fNCer = fNOther = 0;
  fHitSegment = -1;
  auto* am = G4AnalysisManager::Instance();
  for (int v = 0; v < ev->GetNumberOfPrimaryVertex(); ++v) {
    const auto* vtx = ev->GetPrimaryVertex(v);
    for (const auto* p = vtx->GetPrimary(); p; p = p->GetNext()) {
      const auto d = p->GetMomentumDirection();
      am->FillNtupleIColumn(2, 0, fEventID);
      am->FillNtupleIColumn(2, 1, p->GetPDGcode());
      am->FillNtupleDColumn(2, 2, p->GetKineticEnergy() / MeV);
      am->FillNtupleDColumn(2, 3, vtx->GetX0() / mm);
      am->FillNtupleDColumn(2, 4, vtx->GetY0() / mm);
      am->FillNtupleDColumn(2, 5, vtx->GetZ0() / mm);
      am->FillNtupleDColumn(2, 6, d.x());
      am->FillNtupleDColumn(2, 7, d.y());
      am->FillNtupleDColumn(2, 8, d.z());
      am->AddNtupleRow(2);
    }
  }
}

void EventAction::EndOfEventAction(const G4Event* ev) {
  auto* am = G4AnalysisManager::Instance();
  am->FillNtupleIColumn(0, 0, ev->GetEventID());
  am->FillNtupleDColumn(0, 1, fEdep / MeV);
  am->FillNtupleDColumn(0, 2, fEdepQ / MeV);
  am->FillNtupleIColumn(0, 3, static_cast<int>(fNScint));
  am->FillNtupleIColumn(0, 4, static_cast<int>(fNCer));
  am->FillNtupleIColumn(0, 5, fHitSegment);
  am->AddNtupleRow(0);
}
