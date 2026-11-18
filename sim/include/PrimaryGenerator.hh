#pragma once
#include <string>
#include <vector>
#include "G4ThreeVector.hh"
#include "G4VUserPrimaryGeneratorAction.hh"
class G4ParticleGun;

// Deterministic per-thread primary generator driven by source.json (written by bl4s.sources).
// GPS is not used: its user-defined angular histograms gave non-reproducible samples in MT runs.
class PrimaryGenerator : public G4VUserPrimaryGeneratorAction {
 public:
  explicit PrimaryGenerator(const std::string& sourceJson);
  ~PrimaryGenerator() override;
  void GeneratePrimaries(G4Event*) override;

 private:
  double SampleEnergy() const;
  G4ThreeVector SamplePosition() const;
  G4ThreeVector SampleDirection() const;

  G4ParticleGun* fGun;
  // energy
  std::string fEnergyType;        // mono | table
  double fMono = 0.;              // MeV
  std::vector<double> fT, fPdf, fCdf;  // table: kinetic energy (MeV), pdf at the nodes, cumulative at the nodes
  // position
  std::string fPosType;           // point | gauss | plane
  G4ThreeVector fCentre, fAxisX, fAxisY;
  double fSigmaX = 0., fSigmaY = 0., fHalfX = 0., fHalfY = 0.;
  // direction
  std::string fDirType;           // fixed | gauss | cos2 | cone
  G4ThreeVector fAxis;            // mean direction
  double fSigma = 0.;             // gauss: sigma of each transverse angle (rad)
  double fCosMin = 0.;            // cos2 / cone: lower limit of cos(theta) from the axis
};
