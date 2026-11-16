#include "SteppingAction.hh"
#include "EventAction.hh"
#include "G4Step.hh"
#include "G4VPhysicalVolume.hh"
#include "G4LogicalVolume.hh"
void SteppingAction::UserSteppingAction(const G4Step* s) {
  auto* pv = s->GetPreStepPoint()->GetPhysicalVolume();
  if (pv && pv->GetName() == "Slab") fEvent->Add(s->GetTotalEnergyDeposit());
}
