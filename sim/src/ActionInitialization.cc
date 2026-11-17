#include "ActionInitialization.hh"
#include "PrimaryGenerator.hh"
#include "RunAction.hh"
#include "EventAction.hh"
#include "SteppingAction.hh"

void ActionInitialization::BuildForMaster() const { SetUserAction(new RunAction()); }
void ActionInitialization::Build() const {
  if (!fSource.empty()) SetUserAction(new PrimaryGenerator(fSource));
  SetUserAction(new RunAction());
  auto* ea = new EventAction();
  SetUserAction(ea);
  SetUserAction(new SteppingAction(ea, fDet));
}
