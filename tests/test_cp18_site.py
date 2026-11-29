"""Checkpoint 18: static showcase site. Real 30-event simulations of two or three combinations (cached across tests)."""
import functools
import http.server
import json
import os
import threading
from pathlib import Path

import pytest
import yaml

from bl4s import site as S
from bl4s.config import ConfigError
from conftest import ROOT

CACHE = None


def _cfg(tmp_path_factory, name, **kw):
    global CACHE
    if CACHE is None:
        CACHE = tmp_path_factory.mktemp("site_cache")
    d = {"designs": ["A", "D"], "barriers": ["ptfe"], "couplings": ["grease"], "sources": ["beam"], "beam": {"events": 30},
         "threads": 4, "cache_dir": str(CACHE), **kw}
    p = tmp_path_factory.mktemp(name) / "site.yaml"
    p.write_text(yaml.safe_dump(d))
    return p


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    cfg = _cfg(tmp_path_factory, "two")
    out = tmp_path_factory.mktemp("two_out") / "site"
    logs = []
    S.build_site(cfg, out_dir=out, log=logs.append)
    return {"cfg": cfg, "out": out, "logs": logs}


def test_default_grid_covers_every_design_and_shares_unsegmented_runs():
    site = S.load_site_config(ROOT / "configs" / "site.yaml")
    pl = S.plan(site)
    assert len(pl["combos"]) == 72
    keys = {(c["design"], c["barrier"]): c["key"] for c in pl["combos"] if c["coupling"] == "grease" and c["source"] == "beam"}
    assert keys[("A", "ptfe")] == keys[("A", "absorber")]          # no barrier in an unsegmented slab: same run
    assert keys[("D", "ptfe")] != keys[("D", "absorber")]          # a segmented design does depend on it
    assert len(pl["runs"]) == 48
    assert keys[("F", "ptfe")] != keys[("F", "absorber")]


def test_site_config_refuses_bad_input(tmp_path):
    for bad in ({"sources": ["laser"]}, {"designs": []}, {"designs": ["A", "A"]}, {"exclude": [{"design": "Z"}]}, {"nonsense": 1}):
        d = {"designs": ["A"], "barriers": ["ptfe"], "couplings": ["grease"], **bad}
        p = tmp_path / "bad.yaml"
        p.write_text(yaml.safe_dump(d))
        with pytest.raises(ConfigError):
            S.load_site_config(p)
    d = {"designs": ["Q"], "barriers": ["ptfe"], "couplings": ["grease"]}
    p = tmp_path / "unknown.yaml"
    p.write_text(yaml.safe_dump(d))
    with pytest.raises(ConfigError, match="design 'Q'"):
        S.plan(S.load_site_config(p))


def test_dry_run_prints_estimate_and_runs_nothing(tmp_path):
    logs = []
    cfg = tmp_path / "s.yaml"
    cfg.write_text(yaml.safe_dump({"designs": ["A"], "barriers": ["ptfe"], "couplings": ["grease"], "cache_dir": str(tmp_path / "c")}))
    assert S.build_site(cfg, out_dir=tmp_path / "o", dry_run=True, log=logs.append) is None
    assert "estimated runtime" in logs[0] and not (tmp_path / "o").exists() and not (tmp_path / "c").exists()


def test_build_site_writes_valid_json_and_html_under_25mb(built):
    out = built["out"]
    html = (out / "index.html").read_text()
    assert html.startswith("<!DOCTYPE html>") and "{{" not in html
    assert f"https://cdn.plot.ly/plotly-{S.PLOTLY_VERSION}.min.js" in html
    index = json.loads((out / "data" / "index.json").read_text())
    assert len(index["combos"]) == 2 and set(index["summary"]) == {c["key"] for c in index["combos"]}
    files = [f for f in out.rglob("*") if f.is_file()]
    assert files and all(f.stat().st_size < S.MAX_FILE_BYTES for f in files)
    for c in index["combos"]:
        d = out / "data" / c["key"]
        geo = json.loads((d / "geometry.json").read_text())
        ev = json.loads((d / "events.json").read_text())
        res = json.loads((d / "results.json").read_text())
        kinds = {v["kind"] for v in geo["volumes"]}
        assert {"segment", "pad", "sipm"} <= kinds
        assert 1 <= len(ev["events"]) <= 3
        e = ev["events"][0]
        assert e["charged"] and len(e["charged"][0]["xyz"]) % 3 == 0 and sum(len(v) for v in e["photons"].values()) <= 150
        mean = res["crosstalk"]["mean"]
        assert set(mean) == {"optical", "particle", "sipm", "total"} and all(len(v) == 2 for v in mean.values())
        assert res["light_yield"]["pe_per_MeV"] > 0
        ph = res["pulse_height"]
        assert len(ph["edges"]) == S.SiteConfig.model_fields["histogram_bins"].default + 1
        assert all(len(s["counts"]) == len(ph["edges"]) - 1 for s in ph["sipms"])
        assert not any(f.name == "payload_ok" for f in d.iterdir())
    # design D (segmented, opaque divider) leaks far less than the shared pad of design A
    a = next(c for c in index["combos"] if c["design"] == "A")["key"]
    d_ = next(c for c in index["combos"] if c["design"] == "D")["key"]
    assert index["summary"][d_]["crosstalk"]["total"][0] < index["summary"][a]["crosstalk"]["total"][0]


def test_rebuild_skips_cached_runs(built, tmp_path):
    logs = []
    S.build_site(built["cfg"], out_dir=tmp_path / "again", log=logs.append)
    assert "2 cached, 0 to run" in logs[0]
    assert not any("simulating" in m for m in logs)


# ---- headless browser -------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def served(tmp_path_factory):
    """A 3-combination site (design D has no air coupling) served over http."""
    cfg = _cfg(tmp_path_factory, "three", couplings=["grease", "air"], exclude=[{"design": "D", "coupling": "air"}])
    out = tmp_path_factory.mktemp("three_out") / "site"
    S.build_site(cfg, out_dir=out, log=lambda m: None)
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(out))
    handler.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


def test_page_loads_and_dropdown_updates_the_view(served):
    sync_api = pytest.importorskip("playwright.sync_api")
    import plotly

    bundle = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
    assert f"plotly.js v{S.PLOTLY_VERSION}" in bundle.read_text()[:200], "pinned CDN version differs from the plotly package's bundle"
    with sync_api.sync_playwright() as p:
        b = p.chromium.launch()
        try:
            page = b.new_page(viewport={"width": 390, "height": 800})  # phone-sized
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            # no internet needed: serve the pinned Plotly version from the installed plotly package
            page.route("https://cdn.plot.ly/*", lambda r: r.fulfill(path=str(bundle), content_type="application/javascript"))
            page.goto(served)
            page.wait_for_function("document.body.dataset.state === 'ready'", timeout=30_000)
            key0, title0 = page.evaluate("document.body.dataset.key"), page.inner_text("#view-title")
            assert page.locator("#view3d .main-svg, #view3d canvas").count() > 0
            assert page.locator("#xt-plot .main-svg").count() > 0 and page.locator("#cmp-table tbody tr").count() == 2
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")  # no sideways scrolling on a phone
            assert page.locator("#sel-design").input_value() == "A"
            # design A has air coupling computed; D does not: after choosing D the air option is disabled
            page.select_option("#sel-design", "D")
            page.wait_for_function(f"document.body.dataset.key && document.body.dataset.key !== '{key0}'", timeout=10_000)
            assert page.inner_text("#view-title") != title0 and "Design D" in page.inner_text("#view-title")
            assert page.locator("#sel-coupling option[value=air]").is_disabled()
            assert not page.locator("#sel-coupling option[value=grease]").is_disabled()
            assert page.locator("#cmp-table tbody tr.cur").inner_text().startswith("1") or "Design D" in page.locator("#cmp-table tbody tr.cur").inner_text()
            # a layer toggle redraws the 3D view
            n_before = page.evaluate("document.getElementById('view3d').data.length")
            page.locator("input[data-layer=Geometry]").uncheck()
            assert page.evaluate("document.getElementById('view3d').data.length") < n_before
            assert errors == []
        finally:
            b.close()
