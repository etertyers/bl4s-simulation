#include "G4RunManagerFactory.hh"
#include "G4UImanager.hh"
#include "FTFP_BERT.hh"
#include "DetectorConstruction.hh"
#include "ActionInitialization.hh"
#include <iostream>

int main(int argc, char** argv) {
  if (argc != 2) {
    std::cerr << "usage: bl4s_sim <macro>" << std::endl;
    return 2;
  }
  auto* rm = G4RunManagerFactory::CreateRunManager(G4RunManagerType::Default);
  rm->SetUserInitialization(new DetectorConstruction());
  rm->SetUserInitialization(new FTFP_BERT(0));
  rm->SetUserInitialization(new ActionInitialization());
  G4UImanager::GetUIpointer()->ApplyCommand(std::string("/control/execute ") + argv[1]);
  delete rm;
  return 0;
}
