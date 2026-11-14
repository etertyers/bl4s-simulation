#include "EventAction.hh"
#include "G4AnalysisManager.hh"
#include "G4Event.hh"
#include "G4SystemOfUnits.hh"
void EventAction::EndOfEventAction(const G4Event* ev) {
  auto* am = G4AnalysisManager::Instance();
  am->FillNtupleIColumn(0, ev->GetEventID());
  am->FillNtupleDColumn(1, fEdep / MeV);
  am->AddNtupleRow();
}
