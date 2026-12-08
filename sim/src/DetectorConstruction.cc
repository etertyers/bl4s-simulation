#include "DetectorConstruction.hh"
#include <algorithm>
#include <fstream>
#include <map>
#include <nlohmann/json.hpp>
#include "G4Box.hh"
#include "G4Exception.hh"
#include "G4IonisParamMat.hh"
#include "G4LogicalBorderSurface.hh"
#include "G4LogicalVolume.hh"
#include "G4Material.hh"
#include "G4MaterialPropertiesTable.hh"
#include "G4NistManager.hh"
#include "G4OpticalSurface.hh"
#include "G4PVPlacement.hh"
#include "G4PhysicalConstants.hh"
#include "G4SystemOfUnits.hh"
#include "StlReader.hh"

using json = nlohmann::json;

static void Fatal(const std::string& code, const std::string& msg) {
  G4Exception("DetectorConstruction", code.c_str(), FatalException, msg.c_str());
}

// geometry.json carries [wavelength_nm, value] tables; convert once here to Geant4 energy vectors.
static void AddVector(G4MaterialPropertiesTable* mpt, const char* key, const json& table, double valueUnit) {
  std::vector<std::pair<double, double>> rows;
  for (auto& r : table) rows.emplace_back(r.at(0).get<double>(), r.at(1).get<double>());
  std::sort(rows.begin(), rows.end(), [](auto& a, auto& b) { return a.first > b.first; });  // ascending energy
  std::vector<double> e, v;
  for (auto& [wl, val] : rows) {
    e.push_back(h_Planck * c_light / (wl * nm));
    v.push_back(val * valueUnit);
  }
  mpt->AddProperty(key, e, v);
}

static void BuildMaterialOptics(G4Material* mat, const json& o) {
  auto* mpt = new G4MaterialPropertiesTable();
  AddVector(mpt, "RINDEX", o.at("rindex"), 1.0);
  if (o.contains("abs_length_mm")) AddVector(mpt, "ABSLENGTH", o["abs_length_mm"], mm);
  if (o.contains("rayleigh_length_mm")) AddVector(mpt, "RAYLEIGH", o["rayleigh_length_mm"], mm);
  if (o.contains("scintillation")) {
    auto& s = o["scintillation"];
    AddVector(mpt, "SCINTILLATIONCOMPONENT1", s.at("spectrum"), 1.0);
    mpt->AddConstProperty("SCINTILLATIONYIELD", s.at("yield_per_MeV").get<double>() / MeV);
    mpt->AddConstProperty("RESOLUTIONSCALE", s.at("resolution_scale").get<double>());
    mpt->AddConstProperty("SCINTILLATIONTIMECONSTANT1", s.at("fast_time_ns").get<double>() * ns);
    mpt->AddConstProperty("SCINTILLATIONRISETIME1", s.at("rise_time_ns").get<double>() * ns);
    mpt->AddConstProperty("SCINTILLATIONYIELD1", 1.0);
    mat->GetIonisation()->SetBirksConstant(s.at("birks_mm_per_MeV").get<double>() * mm / MeV);
  }
  mat->SetMaterialPropertiesTable(mpt);
}

static G4OpticalSurface* MakeSurface(const std::string& name, const json& s) {
  auto type = s.at("type").get<std::string>();
  auto finish = s.at("finish").get<std::string>();
  auto* surf = new G4OpticalSurface(name, unified, finish == "polished" ? polished : ground,
                                    type == "dielectric_metal" ? dielectric_metal : dielectric_dielectric);
  if (type == "dielectric_metal") {
    auto* mpt = new G4MaterialPropertiesTable();
    AddVector(mpt, "REFLECTIVITY", s.at("reflectivity"), 1.0);
    // In Geant4 these UNIFIED constants are energy-dependent properties; use a flat vector over the same range.
    const auto& refl = s.at("reflectivity");
    for (auto [key, field] : {std::pair{"SPECULARLOBECONSTANT", "specular_lobe"}, {"SPECULARSPIKECONSTANT", "specular_spike"},
                              {"BACKSCATTERCONSTANT", "backscatter"}}) {
      double v = s.at(field).get<double>();
      AddVector(mpt, key, json::array({json::array({refl.front().at(0), v}), json::array({refl.back().at(0), v})}), 1.0);
    }
    surf->SetMaterialPropertiesTable(mpt);
  }
  return surf;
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
      if (m.contains("optics") && !m["optics"].is_null()) BuildMaterialOptics(mats[name], m["optics"]);
    }
    auto wh = geo.at("world").at("half");
    auto* worldS = new G4Box("World", wh[0].get<double>() * mm, wh[1].get<double>() * mm, wh[2].get<double>() * mm);
    auto* worldL = new G4LogicalVolume(worldS, mats.at(geo["world"]["material"].get<std::string>()), "World");
    auto* worldP = new G4PVPlacement(nullptr, {}, worldL, "World", nullptr, false, 0, false);
    std::vector<G4VPhysicalVolume*> placed, segments, barriers, allFaceBarriers, dividers, optical;
    std::map<G4VPhysicalVolume*, std::string> dividerSurface;
    for (auto& v : geo.at("volumes")) {
      std::string name = v["name"];
      std::string kind = v["kind"];
      auto h = v["half"];
      auto c = v["center"];
      G4VSolid* s = nullptr;
      G4ThreeVector pos(c[0].get<double>() * mm, c[1].get<double>() * mm, c[2].get<double>() * mm);
      if (v.contains("mesh")) {
        // Mesh part: the STL already carries its position (offset applied inside the reader); place at the origin.
        double off[3] = {v["offset"][0].get<double>(), v["offset"][1].get<double>(), v["offset"][2].get<double>()};
        s = ReadStl(v["mesh"].get<std::string>(), name, v["scale"].get<double>(), off);
        pos = G4ThreeVector();
      } else {
        s = new G4Box(name, h[0].get<double>() * mm, h[1].get<double>() * mm, h[2].get<double>() * mm);
      }
      auto* lv = new G4LogicalVolume(s, mats.at(v["material"].get<std::string>()), name);
      if (v["scintillator"].get<bool>()) fScint.insert(lv);
      if (kind == "segment") fSeg[lv] = v.at("segment_index").get<int>();
      if (kind == "sipm") fSipm[lv] = v.at("sipm_index").get<int>();
      auto* pv = new G4PVPlacement(nullptr, pos, lv, name, worldL, false, 0, false);
      placed.push_back(pv);
      if (kind == "segment") segments.push_back(pv);
      if (kind == "barrier") barriers.push_back(pv);
      if (kind == "barrier" && v.value("all_faces", false)) allFaceBarriers.push_back(pv);
      if (kind == "pad" || kind == "coupling" || kind == "sipm") optical.push_back(pv);
      if (kind == "divider") {
        dividers.push_back(pv);
        dividerSurface[pv] = v.at("surface").get<std::string>();
      }
    }
    for (auto* pv : placed)
      if (pv->CheckOverlaps(1000, 0., false)) Fatal("bl4s004", "geometry overlap detected for volume " + pv->GetName());

    // Optical surfaces. Slab preset: segment -> air. Barrier preset: segment (or air gap) -> barrier.
    // A photon can only meet a barrier from outside, so one direction per pair is enough.
    auto* slabSurf = MakeSurface("slab_" + geo.at("surfaces").at("slab").at("name").get<std::string>(), geo["surfaces"]["slab"]);
    auto* barrierSurf = MakeSurface("barrier_" + geo.at("surfaces").at("barrier").at("name").get<std::string>(), geo["surfaces"]["barrier"]);
    int nsurf = 0;
    for (auto* seg : segments) {
      new G4LogicalBorderSurface("slab_" + seg->GetName(), seg, worldP, slabSurf);
      ++nsurf;
      for (auto* bar : barriers) {
        new G4LogicalBorderSurface("barrier_" + seg->GetName() + "_" + bar->GetName(), seg, bar, barrierSurf);
        ++nsurf;
      }
    }
    for (auto* bar : barriers) {
      new G4LogicalBorderSurface("barrier_world_" + bar->GetName(), worldP, bar, barrierSurf);
      ++nsurf;
    }
    // Independent barrier boxes may reach the pads and SiPMs (e.g. below the tiles): same preset from those parts.
    for (auto* bar : allFaceBarriers) {
      for (auto* o : optical) {
        new G4LogicalBorderSurface("barrier_" + o->GetName() + "_" + bar->GetName(), o, bar, barrierSurf);
        ++nsurf;
      }
    }
    // Divider walls between pads (reflective or opaque presets): every optical part that can touch a wall gets a
    // surface towards it, as do the air around it and the segments under it.
    std::map<std::string, G4OpticalSurface*> dsurf;
    for (auto* dv : dividers) {
      const auto& sn = dividerSurface[dv];
      if (!dsurf.count(sn)) dsurf[sn] = MakeSurface("divider_" + sn, geo.at("divider_surfaces").at(sn));
      auto link = [&](G4VPhysicalVolume* from) {
        new G4LogicalBorderSurface("divider_" + from->GetName() + "_" + dv->GetName(), from, dv, dsurf[sn]);
        ++nsurf;
      };
      link(worldP);
      for (auto* s : segments) link(s);
      for (auto* o : optical) link(o);
    }
    G4cout << "bl4s_sim: geometry OK, " << placed.size() << " volumes, no overlaps, " << nsurf
           << " optical border surfaces" << G4endl;
    return worldP;
  } catch (const json::exception& e) {
    Fatal("bl4s005", std::string("geometry JSON missing/invalid field: ") + e.what());
  } catch (const std::out_of_range& e) {
    Fatal("bl4s006", std::string("geometry JSON refers to an unknown material: ") + e.what());
  }
  return nullptr;
}
