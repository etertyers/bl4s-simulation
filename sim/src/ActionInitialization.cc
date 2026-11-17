#include "ActionInitialization.hh"
#include "PrimaryGenerator.hh"
#include "RunAction.hh"
#include "EventAction.hh"
#include "SteppingAction.hh"
#include "TrackingAction.hh"

void ActionInitialization::BuildForMaster() const { SetUserAction(new RunAction()); }
void ActionInitialization::Build() const {
  if (!fSource.empty()) SetUserAction(new PrimaryGenerator(fSource));
  auto* ra = new RunAction();
  SetUserAction(ra);
  auto* ea = new EventAction();
  SetUserAction(ea);
  auto* ta = new TrackingAction(fPictures, ra, ea);
  SetUserAction(ta);
  SetUserAction(new SteppingAction(ea, fDet, ta));
}
