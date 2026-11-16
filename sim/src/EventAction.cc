#include "EventAction.hh"
#include "G4AnalysisManager.hh"
#include "G4Event.hh"
#include "G4SystemOfUnits.hh"

void EventAction::BeginOfEventAction(const G4Event* ev) {
  fEventID = ev->GetEventID();
  fEdep = fEdepQ = 0.;
  fNScint = fNCer = fNOther = 0;
}

void EventAction::EndOfEventAction(const G4Event* ev) {
  auto* am = G4AnalysisManager::Instance();
  am->FillNtupleIColumn(0, 0, ev->GetEventID());
  am->FillNtupleDColumn(0, 1, fEdep / MeV);
  am->FillNtupleDColumn(0, 2, fEdepQ / MeV);
  am->FillNtupleIColumn(0, 3, static_cast<int>(fNScint));
  am->FillNtupleIColumn(0, 4, static_cast<int>(fNCer));
  am->AddNtupleRow(0);
}
