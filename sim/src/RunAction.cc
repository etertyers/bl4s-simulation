#include "RunAction.hh"
#include "G4AnalysisManager.hh"
#include "G4LossTableManager.hh"
#include "G4OpticalParameters.hh"
#include "G4ProcessTable.hh"
#include "G4RunManager.hh"
#include "G4Run.hh"
#include "G4Scintillation.hh"
#include "G4Threading.hh"
#include "Randomize.hh"
#include <iostream>

void RunAction::BeginOfRunAction(const G4Run*) {
  auto* am = G4AnalysisManager::Instance();
  am->SetNtupleMerging(true);
  am->SetVerboseLevel(0);
  // ntuple 0: one row per event
  am->CreateNtuple("events", "Per-event energy deposit and photon production");
  am->CreateNtupleIColumn("event_id");
  am->CreateNtupleDColumn("edep_MeV");            // raw energy deposit in the scintillator
  am->CreateNtupleDColumn("edep_quenched_MeV");   // after Birks quenching (what produces light)
  am->CreateNtupleIColumn("n_scint_photons");     // scintillation photons produced
  am->CreateNtupleIColumn("n_cerenkov_photons");  // Cerenkov photons produced
  am->CreateNtupleIColumn("hit_segment");         // segment of the primary's first scintillator step (-1: none)
  am->FinishNtuple();
  // ntuple 1: one row per optical photon that reaches a SiPM
  am->CreateNtuple("photons", "Optical photons reaching a SiPM");
  am->CreateNtupleIColumn("event_id");
  am->CreateNtupleIColumn("sipm");            // SiPM index
  am->CreateNtupleDColumn("time_ns");         // global time at the SiPM face
  am->CreateNtupleDColumn("wavelength_nm");
  am->CreateNtupleIColumn("origin_segment");  // segment where the photon was created (-1: outside the slab)
  am->CreateNtupleIColumn("process");         // 1 scintillation, 2 Cerenkov, 3 other
  am->CreateNtupleIColumn("particle_leak");   // 1 if the creating charged particle had visited >1 segment
  am->FinishNtuple();
  // ntuple 2: one row per primary particle (generator check)
  am->CreateNtuple("primaries", "Primary particles as generated");
  am->CreateNtupleIColumn("event_id");
  am->CreateNtupleIColumn("pdg");
  am->CreateNtupleDColumn("energy_MeV");  // kinetic
  am->CreateNtupleDColumn("x_mm");
  am->CreateNtupleDColumn("y_mm");
  am->CreateNtupleDColumn("z_mm");
  am->CreateNtupleDColumn("dx");
  am->CreateNtupleDColumn("dy");
  am->CreateNtupleDColumn("dz");
  am->FinishNtuple();
  // ntuple 3: trajectories of selected events (event pictures); empty unless pictures.json lists events
  am->CreateNtuple("tracks", "Trajectories of selected events");
  am->CreateNtupleIColumn("event_id");
  am->CreateNtupleIColumn("track_id");
  am->CreateNtupleIColumn("parent_id");
  am->CreateNtupleIColumn("pdg");
  am->CreateNtupleIColumn("fate");    // 1 detected, 2 bulk absorption, 3 surface absorption, 4 left the world, 0 other
  am->CreateNtupleIColumn("sipm");    // SiPM index for fate 1
  am->CreateNtupleDColumn("energy_MeV");
  am->CreateNtupleDColumn("x_mm", trkX);
  am->CreateNtupleDColumn("y_mm", trkY);
  am->CreateNtupleDColumn("z_mm", trkZ);
  am->FinishNtuple();
  am->OpenFile("sim.root");
  if (G4Threading::IsMasterThread()) {
    std::cout << "bl4s_sim: threads=" << G4RunManager::GetRunManager()->GetNumberOfThreads()
              << " seed=" << G4Random::getTheSeed() << std::endl;
  } else {
    // Birks quenching must be attached to the scintillation process; fail loudly if it is not.
    // With /process/optical/processActivation Scintillation false (run.optical: false) the process is absent on purpose.
    auto* p = dynamic_cast<G4Scintillation*>(G4ProcessTable::GetProcessTable()->FindProcess("Scintillation", "mu-"));
    if (!p && G4OpticalParameters::Instance()->GetProcessActivation("Scintillation")) {
      G4Exception("RunAction", "bl4s010", FatalException, "Scintillation process not found: optical physics missing");
    } else if (p && !p->GetSaturation()) {
      p->AddSaturation(G4LossTableManager::Instance()->EmSaturation());
      std::cout << "bl4s_sim: attached Birks saturation to Scintillation (it was not set by G4OpticalPhysics)" << std::endl;
    }
  }
}

void RunAction::EndOfRunAction(const G4Run*) {
  auto* am = G4AnalysisManager::Instance();
  am->Write();
  am->CloseFile();
}
