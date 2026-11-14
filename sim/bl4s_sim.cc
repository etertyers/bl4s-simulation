#include "G4RunManagerFactory.hh"
#include "G4UImanager.hh"
#include "FTFP_BERT.hh"
#include "DetectorConstruction.hh"
#include "ActionInitialization.hh"
#include <iostream>

int main(int argc, char** argv) {
  if (argc != 3) {
    std::cerr << "usage: bl4s_sim <geometry.json> <macro>" << std::endl;
    return 2;
  }
  auto* rm = G4RunManagerFactory::CreateRunManager(G4RunManagerType::Default);
  auto* det = new DetectorConstruction(argv[1]);
  rm->SetUserInitialization(det);
  rm->SetUserInitialization(new FTFP_BERT(0));
  rm->SetUserInitialization(new ActionInitialization(det));
  G4UImanager::GetUIpointer()->ApplyCommand(std::string("/control/execute ") + argv[2]);
  delete rm;
  return 0;
}
