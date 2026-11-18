#include "G4RunManagerFactory.hh"
#include "G4UImanager.hh"
#include "FTFP_BERT.hh"
#include "G4OpticalParameters.hh"
#include "G4OpticalPhysics.hh"
#include "DetectorConstruction.hh"
#include "ActionInitialization.hh"
#include <iostream>

int main(int argc, char** argv) {
  if (argc < 3 || argc > 5) {
    std::cerr << "usage: bl4s_sim <geometry.json> <macro> [source.json [pictures.json]]   (no source: geometry check only)"
              << std::endl;
    return 2;
  }
  auto* rm = G4RunManagerFactory::CreateRunManager(G4RunManagerType::Default);
  auto* det = new DetectorConstruction(argv[1]);
  rm->SetUserInitialization(det);
  // FTFP_BERT + optical physics: scintillation (with Birks quenching), bulk absorption, Rayleigh, boundary
  // processes and Cerenkov (kept on; photons are tagged with their creator process).
  auto* physics = new FTFP_BERT(0);
  physics->RegisterPhysics(new G4OpticalPhysics());
  auto* op = G4OpticalParameters::Instance();
  op->SetProcessActivation("Cerenkov", true);
  op->SetProcessActivation("Scintillation", true);
  op->SetProcessActivation("OpAbsorption", true);
  op->SetProcessActivation("OpRayleigh", true);
  op->SetProcessActivation("OpBoundary", true);
  op->SetProcessActivation("OpMieHG", false);
  op->SetProcessActivation("OpWLS", false);
  op->SetProcessActivation("OpWLS2", false);
  op->SetScintTrackSecondariesFirst(true);
  op->SetScintFiniteRiseTime(true);
  op->SetCerenkovTrackSecondariesFirst(true);
  op->SetCerenkovMaxPhotonsPerStep(100);
  op->SetCerenkovMaxBetaChange(10.0);
  rm->SetUserInitialization(physics);
  rm->SetUserInitialization(new ActionInitialization(det, argc >= 4 ? argv[3] : "", argc == 5 ? argv[4] : ""));
  G4UImanager::GetUIpointer()->ApplyCommand(std::string("/control/execute ") + argv[2]);
  delete rm;
  return 0;
}
