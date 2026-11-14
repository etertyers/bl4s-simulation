from pathlib import Path

import numpy as np
import uproot

ROOT = Path(__file__).resolve().parents[1]


def run_sim(tmp_path: Path) -> np.ndarray:
    from bl4s.runner import run

    out = run(ROOT / "configs" / "baseline.yaml", out_root=tmp_path)
    with uproot.open(out / "edep.root") as f:
        t = f["events"].arrays(["event_id", "edep_MeV"], library="np")
    assert len(t["event_id"]) == 100
    return t["edep_MeV"]


def mpv(e: np.ndarray, bin_w=0.05) -> float:
    h, edges = np.histogram(e, bins=np.arange(0, 10 + bin_w, bin_w))
    h = np.convolve(h, np.ones(5) / 5, mode="same")
    i = int(np.argmax(h))
    return float(0.5 * (edges[i] + edges[i + 1]))


def test_edep_sane(tmp_path):
    e = run_sim(tmp_path)
    assert 1.5 < e.mean() < 4.0
    assert 1.5 <= mpv(e) <= 2.5
    np.save(tmp_path / "edep.npy", e)
    out = ROOT / "docs" / "plots"
    out.mkdir(parents=True, exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(e, bins=np.arange(0, 6, 0.1), color="#4477aa")
    ax.axvline(mpv(e), color="k", ls="--", label=f"MPV {mpv(e):.2f} MeV")
    ax.axvline(e.mean(), color="r", ls=":", label=f"mean {e.mean():.2f} MeV")
    ax.set_xlabel("energy deposit per event [MeV]")
    ax.set_ylabel("events")
    ax.set_title("1 GeV mu- through 10 mm polystyrene (100 events)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "cp1_edep.png", dpi=150)
