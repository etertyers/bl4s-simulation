#include "RunAction.hh"
#include "G4AnalysisManager.hh"
#include "G4RunManager.hh"
#include "G4Threading.hh"
#include "G4Run.hh"
#include "Randomize.hh"
#include <iostream>

void RunAction::BeginOfRunAction(const G4Run*) {
  auto* am = G4AnalysisManager::Instance();
  am->SetNtupleMerging(true);
  am->SetVerboseLevel(0);
  am->CreateNtuple("events", "Energy deposit per event");
  am->CreateNtupleIColumn("event_id");
  am->CreateNtupleDColumn("edep_MeV");
  am->FinishNtuple();
  am->OpenFile("edep.root");
  if (G4Threading::IsMasterThread())
    std::cout << "bl4s_sim: threads=" << G4RunManager::GetRunManager()->GetNumberOfThreads()
              << " seed=" << G4Random::getTheSeed() << std::endl;
}

void RunAction::EndOfRunAction(const G4Run*) {
  auto* am = G4AnalysisManager::Instance();
  am->Write();
  am->CloseFile();
}
