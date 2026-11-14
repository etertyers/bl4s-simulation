#pragma once
#include "G4VUserPrimaryGeneratorAction.hh"
class G4GeneralParticleSource;
class PrimaryGenerator : public G4VUserPrimaryGeneratorAction {
 public:
  PrimaryGenerator();
  ~PrimaryGenerator() override;
  void GeneratePrimaries(G4Event*) override;
 private:
  G4GeneralParticleSource* fGps;
};
