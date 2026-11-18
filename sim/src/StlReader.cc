#include "StlReader.hh"
#include <cstdint>
#include <cstring>
#include <fstream>
#include <sstream>
#include <vector>
#include "G4Exception.hh"
#include "G4SystemOfUnits.hh"
#include "G4TessellatedSolid.hh"
#include "G4ThreeVector.hh"
#include "G4TriangularFacet.hh"

namespace {
[[noreturn]] void Fail(const std::string& msg) {
  G4Exception("StlReader", "bl4s040", FatalException, msg.c_str());
  std::abort();
}

struct Tri { float v[9]; };

std::vector<Tri> ReadBinary(const std::string& data) {
  if (data.size() < 84) Fail("binary STL shorter than its 84-byte header");
  std::uint32_t n;
  std::memcpy(&n, data.data() + 80, 4);
  if (data.size() != 84 + 50 * static_cast<std::size_t>(n)) Fail("binary STL size does not match its triangle count");
  std::vector<Tri> tris(n);
  for (std::uint32_t i = 0; i < n; ++i) std::memcpy(tris[i].v, data.data() + 84 + 50 * i + 12, 36);  // skip the normal
  return tris;
}

std::vector<Tri> ReadAscii(const std::string& data) {
  std::vector<Tri> tris;
  std::istringstream in(data);
  std::string tok;
  int k = 0;
  Tri t{};
  while (in >> tok) {
    if (tok == "vertex") {
      if (!(in >> t.v[3 * k] >> t.v[3 * k + 1] >> t.v[3 * k + 2])) Fail("ASCII STL: malformed vertex line");
      if (++k == 3) { tris.push_back(t); k = 0; }
    }
  }
  if (k != 0) Fail("ASCII STL: vertex count is not a multiple of 3");
  return tris;
}
}  // namespace

G4VSolid* ReadStl(const std::string& path, const std::string& name, double scale, const double offset[3]) {
  std::ifstream in(path, std::ios::binary);
  if (!in) Fail("cannot open STL file " + path);
  std::string data((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
  std::uint32_t nbin = 0;
  if (data.size() >= 84) std::memcpy(&nbin, data.data() + 80, 4);
  const bool ascii = data.rfind("solid", 0) == 0 && data.size() != 84 + 50 * static_cast<std::size_t>(nbin);
  auto tris = ascii ? ReadAscii(data) : ReadBinary(data);
  if (tris.empty()) Fail("STL file " + path + " has no triangles");
  auto* solid = new G4TessellatedSolid(name);
  int skipped = 0;
  for (const auto& t : tris) {
    G4ThreeVector p[3];
    for (int i = 0; i < 3; ++i)
      p[i] = G4ThreeVector((t.v[3 * i] * scale + offset[0]) * mm, (t.v[3 * i + 1] * scale + offset[1]) * mm,
                           (t.v[3 * i + 2] * scale + offset[2]) * mm);
    auto* f = new G4TriangularFacet(p[0], p[1], p[2], ABSOLUTE);
    if (!f->IsDefined()) { delete f; ++skipped; continue; }  // degenerate (zero-area) triangle
    solid->AddFacet(f);
  }
  solid->SetSolidClosed(true);
  if (solid->GetNumberOfFacets() == 0) Fail("STL file " + path + ": all triangles are degenerate");
  if (skipped > 0) G4cout << "bl4s_sim: " << name << ": skipped " << skipped << " degenerate STL triangles" << G4endl;
  if (solid->GetCubicVolume() <= 0.) Fail("STL file " + path + ": mesh volume is not positive (inverted or open mesh?)");
  G4cout << "bl4s_sim: mesh " << name << " from " << path << ": " << solid->GetNumberOfFacets() << " facets, volume "
         << solid->GetCubicVolume() / mm3 << " mm3" << G4endl;
  return solid;
}
