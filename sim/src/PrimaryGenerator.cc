#include "PrimaryGenerator.hh"
#include "G4GeneralParticleSource.hh"
PrimaryGenerator::PrimaryGenerator() : fGps(new G4GeneralParticleSource()) {}
PrimaryGenerator::~PrimaryGenerator() { delete fGps; }
void PrimaryGenerator::GeneratePrimaries(G4Event* e) { fGps->GeneratePrimaryVertex(e); }
