#pragma once
#include <cstdint>
#include "G4VUserTrackInformation.hh"

// Attached to every secondary created in the scintillator geometry.
// - segmentMask: bit s set once the track (or its charged ancestors up to this point) has been inside segment s.
// - optical photons also carry their origin: segment index (-1 outside any segment), creator process
//   (1 scintillation, 2 Cerenkov, 3 other) and whether the creating charged particle had already
//   visited more than one segment when the photon was created ("particle leakage").
struct TrackInfo : public G4VUserTrackInformation {
  std::uint64_t segmentMask = 0;
  int originSegment = -1;
  int process = 0;
  bool particleLeak = false;
  int detectedSipm = -1;  // set when the photon is counted at a SiPM face (used by the trajectory fate)
};
