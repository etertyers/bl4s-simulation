#include "PrimaryGenerator.hh"
#include <cmath>
#include <fstream>
#include <nlohmann/json.hpp>
#include "G4Event.hh"
#include "G4ParticleGun.hh"
#include "G4ParticleTable.hh"
#include "G4PhysicalConstants.hh"
#include "G4SystemOfUnits.hh"
#include "Randomize.hh"

using json = nlohmann::json;

namespace {
G4ThreeVector Vec(const json& a) { return {a.at(0).get<double>(), a.at(1).get<double>(), a.at(2).get<double>()}; }

[[noreturn]] void Fail(const std::string& msg) {
  G4Exception("PrimaryGenerator", "bl4s020", FatalException, msg.c_str());
  std::abort();
}

// Orthonormal transverse axes (x', y') for a unit axis z'.
void Frame(const G4ThreeVector& axis, G4ThreeVector& x, G4ThreeVector& y) {
  G4ThreeVector helper = std::abs(axis.y()) < 0.9 ? G4ThreeVector(0, 1, 0) : G4ThreeVector(1, 0, 0);
  x = helper.cross(axis).unit();
  y = axis.cross(x);
}
}  // namespace

PrimaryGenerator::PrimaryGenerator(const std::string& sourceJson) : fGun(new G4ParticleGun(1)) {
  std::ifstream in(sourceJson);
  if (!in) Fail("cannot open " + sourceJson);
  json s = json::parse(in);
  auto* pd = G4ParticleTable::GetParticleTable()->FindParticle(s.at("particle").get<std::string>());
  if (!pd) Fail("unknown particle '" + s.at("particle").get<std::string>() + "'");
  fGun->SetParticleDefinition(pd);

  const json& e = s.at("energy");
  fEnergyType = e.at("type");
  if (fEnergyType == "mono") {
    fMono = e.at("value_MeV").get<double>();
  } else if (fEnergyType == "table") {
    fT = e.at("T_MeV").get<std::vector<double>>();
    fPdf = e.at("pdf").get<std::vector<double>>();
    if (fT.size() < 2 || fT.size() != fPdf.size()) Fail("energy table needs >= 2 nodes with matching pdf");
    fCdf.assign(fT.size(), 0.);
    for (std::size_t i = 1; i < fT.size(); ++i) {
      if (fT[i] <= fT[i - 1] || fPdf[i] < 0) Fail("energy table must be increasing in T with pdf >= 0");
      fCdf[i] = fCdf[i - 1] + 0.5 * (fPdf[i] + fPdf[i - 1]) * (fT[i] - fT[i - 1]);
    }
    if (fCdf.back() <= 0) Fail("energy table has zero integral");
    for (auto& c : fCdf) c /= fCdf.back();
  } else {
    Fail("unknown energy type " + fEnergyType);
  }

  const json& p = s.at("position");
  fPosType = p.at("type");
  fCentre = Vec(p.at("centre")) * mm;
  if (fPosType == "gauss") {
    fSigmaX = p.at("sigma").at(0).get<double>() * mm;
    fSigmaY = p.at("sigma").at(1).get<double>() * mm;
  } else if (fPosType == "plane") {
    fHalfX = p.at("half").at(0).get<double>() * mm;
    fHalfY = p.at("half").at(1).get<double>() * mm;
  } else if (fPosType != "point") {
    Fail("unknown position type " + fPosType);
  }

  const json& d = s.at("direction");
  fDirType = d.at("type");
  fAxis = fDirType == "cos2" ? G4ThreeVector(0, 0, -1) : Vec(d.at("axis")).unit();
  if (fDirType == "gauss") fSigma = d.at("sigma_rad").get<double>();
  else if (fDirType == "cos2" || fDirType == "cone") fCosMin = d.at("cos_min").get<double>();
  else if (fDirType != "fixed") Fail("unknown direction type " + fDirType);
  Frame(fAxis, fAxisX, fAxisY);
}

PrimaryGenerator::~PrimaryGenerator() { delete fGun; }

double PrimaryGenerator::SampleEnergy() const {
  if (fEnergyType == "mono") return fMono * MeV;
  // Inverse CDF of the piecewise-linear pdf: within bin i the CDF is quadratic in t = T - T_i.
  const double u = G4UniformRand();
  std::size_t i = std::upper_bound(fCdf.begin(), fCdf.end(), u) - fCdf.begin();
  if (i == 0) return fT.front() * MeV;
  if (i >= fCdf.size()) return fT.back() * MeV;
  --i;
  const double w = fT[i + 1] - fT[i], a = fPdf[i], b = fPdf[i + 1];
  const double r = u - fCdf[i];  // probability mass between T_i and the sampled energy
  // Area from T_i to T_i + t: a t + (b - a) t^2 / (2 w) = r  (CDF normalised, so pdf is in the same units)
  const double slope = (b - a) / w;
  double t;
  if (std::abs(slope) < 1e-12 * std::max(a, 1e-300)) {
    t = a > 0 ? r / a : 0.5 * w;
  } else {
    const double disc = a * a + 2 * slope * r;
    t = (-a + std::sqrt(std::max(disc, 0.))) / slope;
  }
  return (fT[i] + std::min(std::max(t, 0.), w)) * MeV;
}

G4ThreeVector PrimaryGenerator::SamplePosition() const {
  if (fPosType == "point") return fCentre;
  if (fPosType == "gauss")
    return fCentre + fAxisX * G4RandGauss::shoot(0., fSigmaX) + fAxisY * G4RandGauss::shoot(0., fSigmaY);
  // plane: uniform rectangle in the global x-y plane
  return fCentre + G4ThreeVector((2 * G4UniformRand() - 1) * fHalfX, (2 * G4UniformRand() - 1) * fHalfY, 0.);
}

G4ThreeVector PrimaryGenerator::SampleDirection() const {
  if (fDirType == "fixed") return fAxis;
  if (fDirType == "gauss") {
    // Independent Gaussian angles about the two transverse axes (small-angle beam divergence).
    const double tx = G4RandGauss::shoot(0., fSigma), ty = G4RandGauss::shoot(0., fSigma);
    return (fAxis + fAxisX * std::tan(tx) + fAxisY * std::tan(ty)).unit();
  }
  double cosT;
  if (fDirType == "cos2") {
    // dN/dOmega ~ cos^2(theta): cos(theta)^3 is uniform on [cos_min^3, 1]
    const double c3 = fCosMin * fCosMin * fCosMin;
    cosT = std::cbrt(c3 + G4UniformRand() * (1. - c3));
  } else {  // cone: isotropic within the cone
    cosT = fCosMin + G4UniformRand() * (1. - fCosMin);
  }
  const double sinT = std::sqrt(std::max(0., 1. - cosT * cosT)), phi = twopi * G4UniformRand();
  return (fAxis * cosT + fAxisX * (sinT * std::cos(phi)) + fAxisY * (sinT * std::sin(phi))).unit();
}

void PrimaryGenerator::GeneratePrimaries(G4Event* ev) {
  fGun->SetParticleEnergy(SampleEnergy());
  fGun->SetParticlePosition(SamplePosition());
  fGun->SetParticleMomentumDirection(SampleDirection());
  fGun->GeneratePrimaryVertex(ev);
}
