"""Static showcase site (checkpoint 18): precompute a grid of designs x barrier x coupling x source and write a
self-contained site (plain HTML/JS, Plotly.js from a pinned CDN version) that switches between the results.

Layout of the output directory:
  index.html, app.js, style.css
  data/index.json                       options, combinations (-> run key) and a summary per run for the comparison table
  data/<key>/geometry.json              boxes (name, kind, material, centre, half size)
  data/<key>/events.json                example events: charged tracks + capped photon paths grouped by fate
  data/<key>/results.json               crosstalk breakdown with errors, light yield, pulse-height spectra
A run key is a hash of the effective config, so combinations that give the same simulation (the barrier preset of an
unsegmented design) share one run. Runs and payloads are cached under `cache_dir`; a rerun skips what is cached.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import shutil
import time
from pathlib import Path
from typing import List

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from bl4s.config import REPO, ConfigError, parse_config

ASSETS = Path(__file__).parent / "site_assets"
PLOTLY_VERSION = "4.1.1"  # pinned CDN version (cdn.plot.ly); the Playwright test serves the same version from the plotly package
MAX_FILE_BYTES = 25 * 1024 * 1024
TARGET_FILE_BYTES = 2 * 1024 * 1024
PAYLOAD_VERSION = 1  # bump when the JSON layout changes
SOURCES = ("beam", "cosmic")
EVENT_CANDIDATES = 24  # trajectories recorded per run; the example events are picked among those that deposited energy


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BeamSpec(_S):
    events: int = Field(300, ge=2)
    hit: List[float] = Field([-12.0, 0.0], min_length=2, max_length=2)
    seed: int = 1000


class CosmicSpec(_S):
    events: int = Field(600, ge=2)
    seed: int = 1001


class SiteConfig(_S):
    title: str = "BL4S scintillator crosstalk explorer"
    designs: List[str]
    barriers: List[str]
    couplings: List[str]
    sources: List[str] = ["cosmic", "beam"]
    beam: BeamSpec = BeamSpec()
    cosmic: CosmicSpec = CosmicSpec()
    example_events: int = Field(3, ge=1, le=6)
    photons_per_event: int = Field(150, ge=0)
    photon_sample_recorded: int = Field(300, ge=1)  # photons recorded per example event by the simulation (pictures.photon_sample)
    histogram_bins: int = Field(40, ge=5)
    threads: int = Field(4, ge=1)
    throughput_events_per_s: float = Field(15.0, gt=0)  # for the runtime estimate only
    analysis_s_per_run: float = Field(6.0, ge=0)
    cache_dir: str = "out/site_cache"
    exclude: List[dict] = []  # combinations left out of the grid, e.g. {design: E, coupling: air}; the page disables them

    @model_validator(mode="after")
    def _check(self):
        for name in ("designs", "barriers", "couplings", "sources"):
            v = getattr(self, name)
            if not v or len(set(v)) != len(v):
                raise ValueError(f"{name}: needs at least one entry and no duplicates, got {v}")
        bad = [s for s in self.sources if s not in SOURCES]
        if bad:
            raise ValueError(f"sources: unknown {bad}, allowed {list(SOURCES)}")
        axes = {"design": self.designs, "barrier": self.barriers, "coupling": self.couplings, "source": self.sources}
        for x in self.exclude:
            for k, v in x.items():
                if k not in axes or v not in axes[k]:
                    raise ValueError(f"exclude {x}: '{k}: {v}' is not one of the grid values {axes.get(k)}")
        return self


def load_site_config(path) -> SiteConfig:
    p = Path(path)
    if not p.is_file():
        raise ConfigError(f"site config {p} not found")
    try:
        return SiteConfig(**yaml.safe_load(p.read_text()))
    except ValidationError as e:
        raise ConfigError(f"{p}: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())) from None
    except TypeError:
        raise ConfigError(f"{p}: expected a YAML mapping") from None


# ---- combinations and effective configs ------------------------------------------------------------------------

def cosmic_source(cfg) -> dict:
    from bl4s.design_study import cosmic_source as f

    return f(cfg)


def _designs() -> dict:
    from bl4s.design_study import design_files

    return design_files()


def _media() -> dict:
    return yaml.safe_load((REPO / "data" / "coupling_media.yaml").read_text())


def _has_barrier(d: dict) -> bool:
    """True when the barrier preset does something: a segmented slab, or independent barrier boxes."""
    seg = d.get("segmentation", {})
    return seg.get("nx", 1) * seg.get("ny", 1) > 1 or bool(d.get("barriers"))


def effective_config(site: SiteConfig, design: str, barrier: str, coupling: str, source: str, designs=None, media=None) -> dict:
    """The full config dict of one combination (validated)."""
    designs, media = designs or _designs(), media or _media()
    if design not in designs:
        raise ConfigError(f"design '{design}' not found; available: {sorted(designs)}")
    if coupling not in media:
        raise ConfigError(f"coupling medium '{coupling}' not found in data/coupling_media.yaml; available: {sorted(media)}")
    if not (REPO / "data" / "surfaces" / f"{barrier}.yaml").is_file():
        raise ConfigError(f"barrier preset '{barrier}' not found in data/surfaces/")
    d = yaml.safe_load(designs[design].read_text())
    if _has_barrier(d):
        d["surfaces"]["barrier"] = barrier
        if (REPO / "data" / "materials" / f"{barrier}.yaml").is_file():
            if "tiles" in d:
                for b in d.get("barriers", []):
                    b["material"] = barrier
            else:
                d["segmentation"]["barrier_material"] = barrier
    # unsegmented: no barrier exists, so the preset is left at the design's own value (same run for every barrier)
    m = media[coupling]
    d.setdefault("coupling", {}).update(index=m["index"], thickness=m["thickness"])
    if source == "beam":
        d["source"] = {**d["source"], "type": "beam", "hit": list(site.beam.hit)}
        events, seed = site.beam.events, site.beam.seed
    else:
        d["source"] = cosmic_source(parse_config(d))
        events, seed = site.cosmic.events, site.cosmic.seed
    d["run"] = {**d.get("run", {}), "events": events, "seed": seed, "threads": site.threads}
    d["pictures"] = {"events": list(range(min(EVENT_CANDIDATES, events))), "photon_sample": site.photon_sample_recorded}
    parse_config(d)  # fail loudly on an invalid combination
    return d


def run_key(cfg_dict: dict) -> str:
    # threads do not change results (per-event seeding), so they are not part of the key
    c = copy.deepcopy(cfg_dict)
    c["run"].pop("threads", None)
    return hashlib.sha1(json.dumps(c, sort_keys=True).encode()).hexdigest()[:12]


def plan(site: SiteConfig) -> dict:
    """{'combos': [{design, barrier, coupling, source, key}], 'runs': {key: cfg_dict}} in grid order."""
    designs, media = _designs(), _media()
    combos, runs = [], {}
    for design in site.designs:
        for barrier in site.barriers:
            for coupling in site.couplings:
                for source in site.sources:
                    me = {"design": design, "barrier": barrier, "coupling": coupling, "source": source}
                    if any(all(me[k] == v for k, v in x.items()) for x in site.exclude):
                        continue
                    d = effective_config(site, design, barrier, coupling, source, designs, media)
                    k = run_key(d)
                    runs.setdefault(k, d)
                    combos.append({"design": design, "barrier": barrier, "coupling": coupling, "source": source, "key": k})
    if not combos:
        raise ConfigError("the grid is empty (everything is excluded)")
    return {"combos": combos, "runs": runs}


def estimate_seconds(site: SiteConfig, runs: dict, cache: Path) -> tuple[float, int]:
    """(estimated seconds, number of simulations still to run)."""
    todo = [d for k, d in runs.items() if not (cache / "runs" / k / "run_ok").is_file()]
    sim = sum(d["run"]["events"] for d in todo) / site.throughput_events_per_s
    new_payloads = sum(1 for k in runs if not _payload_ok(cache, k))
    return sim + new_payloads * site.analysis_s_per_run, len(todo)


def _fmt_duration(s: float) -> str:
    return f"{s / 60:.0f} min" if s >= 90 else f"{s:.0f} s"


# ---- cache -----------------------------------------------------------------------------------------------------

def _payload_dir(cache: Path, key: str) -> Path:
    return cache / "payload" / key


def _payload_ok(cache: Path, key: str) -> bool:
    return (_payload_dir(cache, key) / "payload_ok").is_file()


def _payload_params(site: SiteConfig) -> dict:
    return {"v": PAYLOAD_VERSION, "example_events": site.example_events, "photons_per_event": site.photons_per_event,
            "bins": site.histogram_bins}


def _payload_current(cache: Path, key: str, site: SiteConfig) -> bool:
    f = _payload_dir(cache, key) / "payload_ok"
    return f.is_file() and json.loads(f.read_text()) == _payload_params(site)


def ensure_run(key: str, cfg_dict: dict, cache: Path, force: bool = False, log=print) -> Path:
    from bl4s.runner import run

    out = cache / "runs" / key
    if (out / "run_ok").is_file() and not force:
        return out
    if out.exists():
        shutil.rmtree(out)  # incomplete or forced
    cfg_path = cache / "cfg" / f"{key}.yaml"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(yaml.safe_dump(cfg_dict, sort_keys=False))
    run(cfg_path, out_dir=out)
    (out / "run_ok").write_text("ok\n")
    return out


# ---- payload: geometry, events, results ------------------------------------------------------------------------

def _clean(o):
    """Replace NaN/inf by None and numpy scalars by Python numbers so the JSON is strictly valid."""
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.generic):
        o = o.item()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    return o


def _r(v, n=3):
    return None if v is None or not math.isfinite(v) else round(float(v), n)


def _write_json(path: Path, obj) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    s = json.dumps(_clean(obj), separators=(",", ":"), allow_nan=False)
    path.write_text(s)
    return len(s.encode())


def geometry_payload(run_dir: Path) -> dict:
    g = json.loads((run_dir / "geometry.json").read_text())
    vols = []
    for v in g["volumes"]:
        e = {"name": v["name"], "kind": v["kind"], "material": v["material"],
             "center": [_r(c, 4) for c in v["center"]], "half": [_r(h, 4) for h in v["half"]]}
        for k in ("sipm_index", "segment_index"):
            if k in v:
                e[k] = int(v[k])
        vols.append(e)
    return {"volumes": vols}


def _flat(x, y, z, decimals: int, max_points: int) -> list:
    pts = np.round(np.stack([np.asarray(x, float), np.asarray(y, float), np.asarray(z, float)], axis=1), decimals)
    keep = np.ones(len(pts), bool)
    keep[1:] = np.any(pts[1:] != pts[:-1], axis=1)
    pts = pts[keep]
    if len(pts) > max_points:  # keep both ends, thin out the middle
        idx = np.unique(np.linspace(0, len(pts) - 1, max_points).round().astype(int))
        pts = pts[idx]
    return pts.ravel().tolist()


def events_payload(run_dir: Path, events: dict, n_events: int, max_photons: int) -> dict:
    """Example events: those among the recorded ones that deposited energy (lowest ids first, same ids for every
    design run with the same seed). Photons: an evenly spaced sample of the recorded ones, capped, grouped by fate."""
    from bl4s.gui.events3d import PHOTON_GROUPS, photon_group
    from bl4s.pictures import load_tracks

    t = load_tracks(run_dir)
    edep = {int(e): float(d) for e, d in zip(events["event_id"], events["edep_MeV"])}
    stored = sorted(set(int(e) for e in t["event_id"].tolist()))
    chosen = [e for e in stored if edep.get(e, 0) > 0][:n_events]
    if not chosen:
        raise ConfigError(f"{run_dir.name}: none of the {len(stored)} recorded events deposited energy; raise the number of events")
    by_event: dict = {}
    for i, e in enumerate(t["event_id"].tolist()):
        by_event.setdefault(int(e), []).append(i)
    out = []
    for e in chosen:
        charged, photons = [], []
        for i in by_event[e]:
            if len(t["x_mm"][i]) < 2:
                continue
            (photons if int(t["pdg"][i]) == -22 else charged).append(i)
        if len(photons) > max_photons:
            sel = np.unique(np.linspace(0, len(photons) - 1, max_photons).round().astype(int))
            photons_sel = [photons[j] for j in sel]
        else:
            photons_sel = photons
        charged.sort(key=lambda i: -len(t["x_mm"][i]))
        groups = {k: [] for k in PHOTON_GROUPS}
        for i in photons_sel:
            groups[photon_group(int(t["fate"][i]), int(t["sipm"][i]))].append(_flat(t["x_mm"][i], t["y_mm"][i], t["z_mm"][i], 1, 40))
        out.append({"id": e, "edep_MeV": _r(edep[e], 4),
                    "charged": [{"pdg": int(t["pdg"][i]), "xyz": _flat(t["x_mm"][i], t["y_mm"][i], t["z_mm"][i], 2, 60)}
                                for i in charged[:40]],
                    "photons": groups, "photons_recorded": len(photons), "photons_shown": len(photons_sel)})
    return {"events": out}


def results_payload(run_dir: Path, cfg_dict: dict, bins: int) -> dict:
    from bl4s import analysis
    from bl4s.design_study import COMPONENTS, _mean_err, run_metrics

    rows = run_metrics(run_dir)
    if not rows:
        raise ConfigError(f"{run_dir.name}: no side has two or more events with energy deposited; raise the number of events")
    res = analysis.analyse(run_dir, make_plots=False)
    s, resp, model = res["summary"], res["response"], res["model"]
    events, _ = analysis.load_ntuples(run_dir)
    ids = res["event_ids"]
    order = {int(e): k for k, e in enumerate(events["event_id"])}
    edep = np.array([events["edep_MeV"][order[int(e)]] for e in ids])
    sel = edep > 0
    comps = [*COMPONENTS]
    sides = [{"side": r["side"], "n_events": r["n_events"],
              "components": {c: [_r(r[f"X_{c}"], 5), _r(r[f"X_{c}_err"], 5)] for c in comps},
              "pe_per_MeV_hit_side": [_r(r["pe_per_MeV_side"], 2), _r(r["pe_per_MeV_side_err"], 2)],
              "pe_per_MeV_all": [_r(r["pe_per_MeV"], 2), _r(r["pe_per_MeV_err"], 2)]} for r in rows]
    mean = {}
    for c in comps:
        v, e = _mean_err([r[f"X_{c}"] for r in rows], [r[f"X_{c}_err"] for r in rows])
        mean[c] = [_r(v, 5), _r(e, 5)]
    sig = resp["signal_pe"][sel]
    hi = max(float(np.percentile(sig, 99.5)) * 1.1, model.threshold_pe * 2, 5.0)
    edges = np.linspace(0, hi, bins + 1)
    pulse = {"threshold_pe": model.threshold_pe, "edges": [_r(x, 3) for x in edges], "n_events": int(sel.sum()),
             "sipms": [{"sipm": j, "counts": np.histogram(np.clip(sig[:, j], 0, hi - 1e-9), bins=edges)[0].tolist(),
                        "mean_pe": _r(sig[:, j].mean(), 2), "triggered": _r(resp["triggered"][sel, j].mean(), 4)}
                       for j in range(sig.shape[1])]}
    geo = json.loads((run_dir / "geometry.json").read_text())
    sipms = sorted((v for v in geo["volumes"] if v["kind"] == "sipm"), key=lambda v: v["sipm_index"])
    prov = json.loads((run_dir / "provenance.json").read_text())
    return {"n_events": int(len(ids)), "n_events_with_edep": int(sel.sum()),
            "sipms": [{"index": v["sipm_index"], "x_mm": _r(v["center"][0], 3), "y_mm": _r(v["center"][1], 3)} for v in sipms],
            "crosstalk": {"sides": sides, "mean": mean},
            "light_yield": {"pe_per_MeV": _r(s["pe_per_MeV"], 2), "pe_per_MeV_error": _r(s["pe_per_MeV_error"], 2),
                            "mean_edep_MeV": _r(s["mean_edep_MeV"], 4), "mean_primary_pe": _r(s["mean_primary_pe"], 2)},
            "pulse_height": pulse,
            "provenance": {"git_commit": prov["git_commit"], "seed": prov["seed"], "sipm_model": s["sipm_model"],
                           "source": cfg_dict["source"], "events": cfg_dict["run"]["events"]}}


def build_payload(key: str, cfg_dict: dict, run_dir: Path, cache: Path, site: SiteConfig) -> None:
    from bl4s import analysis

    pdir = _payload_dir(cache, key)
    if pdir.exists():
        shutil.rmtree(pdir)
    events, _ = analysis.load_ntuples(run_dir)
    _write_json(pdir / "geometry.json", geometry_payload(run_dir))
    _write_json(pdir / "events.json", events_payload(run_dir, events, site.example_events, site.photons_per_event))
    _write_json(pdir / "results.json", results_payload(run_dir, cfg_dict, site.histogram_bins))
    (pdir / "payload_ok").write_text(json.dumps(_payload_params(site)))


# ---- site assembly ---------------------------------------------------------------------------------------------

def _design_info(letter: str, path: Path, segmented: bool) -> dict:
    first = path.read_text().splitlines()[0].lstrip("# ").strip()
    desc = first.split(": ", 1)[1] if ": " in first else first
    desc = desc.split(". Units")[0].rstrip(".")
    return {"id": letter, "label": f"Design {letter}", "description": desc[0].upper() + desc[1:], "segmented": segmented}


def write_site(site: SiteConfig, pl: dict, cache: Path, out: Path, log=print) -> dict:
    """Copy the static assets and the cached payloads of the planned runs into `out`, write data/index.json."""
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    html = (ASSETS / "index.html").read_text().replace("{{PLOTLY_VERSION}}", PLOTLY_VERSION).replace("{{TITLE}}", site.title)
    (out / "index.html").write_text(html)
    for name in ("app.js", "style.css"):
        shutil.copy(ASSETS / name, out / name)
    designs, media = _designs(), _media()
    summary = {}
    for k in pl["runs"]:
        src = _payload_dir(cache, k)
        shutil.copytree(src, out / "data" / k, ignore=shutil.ignore_patterns("payload_ok"))
        r = json.loads((src / "results.json").read_text())
        summary[k] = {"crosstalk": r["crosstalk"]["mean"], "pe_per_MeV": [r["light_yield"]["pe_per_MeV"], r["light_yield"]["pe_per_MeV_error"]],
                      "n_events": r["n_events"]}
    seg = {}
    for d in site.designs:
        seg[d] = _has_barrier(yaml.safe_load(designs[d].read_text()))
    labels = {"ptfe": "PTFE", "esr": "ESR (specular mirror)", "absorber": "Absorber (black)", "tyvek": "Tyvek", "paper": "White paper",
              "al_foil": "Aluminium foil", "bare": "Bare"}
    index = {
        "title": site.title, "plotly_version": PLOTLY_VERSION,
        "options": {
            "design": [_design_info(d, designs[d], seg[d]) for d in site.designs],
            "barrier": [{"id": b, "label": labels.get(b, b)} for b in site.barriers],
            "coupling": [{"id": c, "label": media[c]["label"], "index": media[c]["index"], "thickness": media[c]["thickness"]} for c in site.couplings],
            "source": [{"id": s, "label": {"beam": "Beam (1 GeV muons, fixed hit)", "cosmic": "Cosmic muons"}[s]} for s in site.sources]},
        "combos": pl["combos"], "summary": summary,
        "source_info": {"beam": {"events": site.beam.events, "hit_mm": site.beam.hit}, "cosmic": {"events": site.cosmic.events}},
        "generated": time.strftime("%Y-%m-%d"),
    }
    _write_json(out / "data" / "index.json", index)
    return index


def check_sizes(out: Path, log=print) -> int:
    """Fail loudly if any file is 25 MB or larger; warn above the 2 MB target. Returns the largest size in bytes."""
    biggest = 0
    for f in out.rglob("*"):
        if f.is_file():
            n = f.stat().st_size
            biggest = max(biggest, n)
            if n >= MAX_FILE_BYTES:
                raise ConfigError(f"{f} is {n / 1e6:.1f} MB, over the 25 MB limit: lower photons_per_event or example_events")
            if n > TARGET_FILE_BYTES:
                log(f"warning: {f.relative_to(out)} is {n / 1e6:.1f} MB (target < 2 MB)")
    return biggest


def build_site(config_path, out_dir=None, force: bool = False, dry_run: bool = False, log=print) -> Path | None:
    site = load_site_config(config_path)
    cache = Path(site.cache_dir)
    cache = cache if cache.is_absolute() else REPO / cache
    out = Path(out_dir) if out_dir else REPO / "site"
    pl = plan(site)
    n_combo, n_runs = len(pl["combos"]), len(pl["runs"])
    if force:
        est, todo = sum(d["run"]["events"] for d in pl["runs"].values()) / site.throughput_events_per_s + n_runs * site.analysis_s_per_run, n_runs
    else:
        est, todo = estimate_seconds(site, pl["runs"], cache)
    log(f"{n_combo} combinations -> {n_runs} distinct simulations ({n_runs - todo} cached, {todo} to run); "
        f"estimated runtime {_fmt_duration(est)} at {site.throughput_events_per_s:g} events/s")
    if dry_run:
        return None
    t0 = time.time()
    for n, (k, d) in enumerate(pl["runs"].items(), 1):
        have_run = (cache / "runs" / k / "run_ok").is_file() and not force
        if have_run and _payload_current(cache, k, site):
            continue
        label = f"[{n}/{n_runs}] {k}"
        if not have_run:
            log(f"{label}: simulating {d['run']['events']} {d['source']['type']} events ...")
        run_dir = ensure_run(k, d, cache, force=force, log=log)
        build_payload(k, d, run_dir, cache, site)
        log(f"{label}: done ({time.time() - t0:.0f} s elapsed)")
    write_site(site, pl, cache, out, log)
    biggest = check_sizes(out, log)
    log(f"site written: {out} ({n_combo} combinations, largest file {biggest / 1e6:.2f} MB). Preview: python -m http.server -d {out.name}")
    return out
