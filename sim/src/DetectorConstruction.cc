#include "DetectorConstruction.hh"
#include <fstream>
#include <map>
#include <nlohmann/json.hpp>
#include "G4Box.hh"
#include "G4Exception.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4NistManager.hh"
#include "G4PVPlacement.hh"
#include "G4SystemOfUnits.hh"

using json = nlohmann::json;

static void Fatal(const std::string& code, const std::string& msg) {
  G4Exception("DetectorConstruction", code.c_str(), FatalException, msg.c_str());
}

G4VPhysicalVolume* DetectorConstruction::Construct() {
  std::ifstream in(fPath);
  if (!in) Fatal("bl4s001", "cannot open geometry file " + fPath);
  json geo;
  try {
    in >> geo;
  } catch (const std::exception& e) {
    Fatal("bl4s002", "invalid geometry JSON " + fPath + ": " + e.what());
  }
  auto* nist = G4NistManager::Instance();
  std::map<std::string, G4Material*> mats;
  try {
    for (auto& [name, m] : geo.at("materials").items()) {
      if (m.contains("nist")) {
        mats[name] = nist->FindOrBuildMaterial(m["nist"].get<std::string>());
      } else {
        auto* mat = new G4Material(name, m["density_g_cm3"].get<double>() * g / cm3, m["elements"].size());
        for (auto& el : m["elements"])
          mat->AddElement(nist->FindOrBuildElement(el["symbol"].get<std::string>()), el["mass_fraction"].get<double>());
        mats[name] = mat;
      }
      if (!mats[name]) Fatal("bl4s003", "material not built: " + name);
    }
    auto wh = geo.at("world").at("half");
    auto* worldS = new G4Box("World", wh[0].get<double>() * mm, wh[1].get<double>() * mm, wh[2].get<double>() * mm);
    auto* worldL = new G4LogicalVolume(worldS, mats.at(geo["world"]["material"].get<std::string>()), "World");
    auto* worldP = new G4PVPlacement(nullptr, {}, worldL, "World", nullptr, false, 0, false);
    std::vector<G4VPhysicalVolume*> placed;
    for (auto& v : geo.at("volumes")) {
      std::string name = v["name"];
      auto h = v["half"];
      auto c = v["center"];
      auto* s = new G4Box(name, h[0].get<double>() * mm, h[1].get<double>() * mm, h[2].get<double>() * mm);
      auto* lv = new G4LogicalVolume(s, mats.at(v["material"].get<std::string>()), name);
      if (v["scintillator"].get<bool>()) fScint.insert(lv);
      placed.push_back(new G4PVPlacement(nullptr,
          G4ThreeVector(c[0].get<double>() * mm, c[1].get<double>() * mm, c[2].get<double>() * mm), lv, name,
          worldL, false, 0, false));
    }
    for (auto* pv : placed)
      if (pv->CheckOverlaps(1000, 0., false)) Fatal("bl4s004", "geometry overlap detected for volume " + pv->GetName());
    G4cout << "bl4s_sim: geometry OK, " << placed.size() << " volumes, no overlaps" << G4endl;
    return worldP;
  } catch (const json::exception& e) {
    Fatal("bl4s005", std::string("geometry JSON missing/invalid field: ") + e.what());
  } catch (const std::out_of_range& e) {
    Fatal("bl4s006", std::string("geometry JSON refers to an unknown material: ") + e.what());
  }
  return nullptr;
}
