#include "SteppingAction.hh"
#include "DetectorConstruction.hh"
#include "EventAction.hh"
#include "G4Step.hh"
#include "G4VPhysicalVolume.hh"
void SteppingAction::UserSteppingAction(const G4Step* s) {
  auto* pv = s->GetPreStepPoint()->GetPhysicalVolume();
  if (pv && fDet->IsScintillator(pv->GetLogicalVolume())) fEvent->Add(s->GetTotalEnergyDeposit());
}
