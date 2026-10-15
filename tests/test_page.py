"""Static checks of web/index.html plus behavioural checks of its storage adapters under Node."""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "web", "index.html")
NODE = shutil.which("node")


def page():
    with open(PAGE, encoding="utf-8") as f:
        return f.read()


def scripts():
    return dict(re.findall(r'<script id="([^"]+)">\n(.*?)</script>', page(), re.S))


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_page_javascript_parses(tmp_path):
    sc = scripts()
    assert set(sc) == {"pr-strings", "pr-store", "pr-main"}
    for name, code in sc.items():
        p = tmp_path / (name + ".js")
        p.write_text(code)
        r = subprocess.run([NODE, "--check", str(p)], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr


def test_no_personal_paths_or_study_claims():
    h = page()
    for bad in ("/mnt/c/", "C:\\\\Users", "drpm", "eos-lab", "Codex", "~/eos-data", "AUPRC", "modelo híbrido", "E-110"):
        assert bad not in h, bad
    assert h.lstrip().lower().startswith("<!doctype html>")
    assert '<meta charset="utf-8">' in h


def test_external_resources_are_allowed_hosts_only():
    h = page()
    urls = re.findall(r'https?://[^\s"\'<>)]+', h)
    hosts = {re.sub(r"^https?://([^/]+).*", r"\1", u) for u in urls}
    assert hosts <= {"fonts.googleapis.com", "fonts.gstatic.com", "www.w3.org"}, hosts  # w3.org: the SVG namespace string


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_every_string_key_is_translated(tmp_path):
    p = tmp_path / "s.js"
    p.write_text("globalThis.window = globalThis;\n" + scripts()["pr-strings"] + "\nconsole.log(JSON.stringify(window.PATHROUNDS_STRINGS));")
    S = json.loads(subprocess.run([NODE, str(p)], capture_output=True, text=True, check=True).stdout)
    h = page()
    html_keys = set(re.findall(r'data-i18n(?:-html|-title|-ph|-alt)?="([^"]+)"', h))
    assert html_keys and html_keys <= set(S["en"]), html_keys - set(S["en"])
    js_keys = set(re.findall(r'\bt\("([A-Za-z0-9_]*[A-Za-z0-9])"', scripts()["pr-main"]))  # t("prefix_" + k) handled below
    missing_pt, missing_en = js_keys - set(S["pt"]), js_keys - set(S["en"])
    assert not missing_pt and not missing_en, (missing_pt, missing_en)
    assert set(S["pt"]) <= set(S["en"]), set(S["pt"]) - set(S["en"])
    # prefixed families used through t(prefix + key)
    for fam in ("lab_", "sub_", "tn_", "td_", "q_", "qh_"):
        assert {k for k in S["pt"] if k.startswith(fam)} == {k for k in S["en"] if k.startswith(fam)}


STORE_TEST = r"""
globalThis.window = globalThis;
const mem = {};
globalThis.localStorage = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); }, removeItem: (k) => { delete mem[k]; } };
%s
const S = window.PathRoundsStore;
const out = {};
(async () => {
  const db = S.local({ key: "t.store" });
  const ref = db.collection("labels").doc("r1~ana");
  out.missing = (await ref.get()).exists;
  try { await ref.update({ items: {} }); out.updateMissing = "no error"; } catch (e) { out.updateMissing = e.code; }
  await ref.set({ by: "ana", round: "r1", items: { A: { l: "eos", t: 1, fix: [[1, 2]] } }, updated: 1 });
  await ref.update({ items: { B: { l: "not", t: 2 }, A: { fix: [[3, 4]] } }, updated: 2 });
  out.doc = (await ref.get()).data();
  await db.collection("labels").doc("r1~rui").set({ by: "rui", round: "r1", items: {} });
  const snaps = [];
  const stop = db.collection("labels").where("by", "==", "ana").onSnapshot((s) => snaps.push(s.docs.map((d) => d.id)));
  await new Promise((r) => setTimeout(r, 5));
  await ref.update({ items: { C: { l: "eos", t: 3 } } });
  await new Promise((r) => setTimeout(r, 5));
  stop();
  out.snaps = snaps;
  out.persisted = JSON.parse(mem["t.store"]).labels["r1~ana"].items.C.l;
  const exp = db.exportAll({ reader: "ana" });
  out.expFormat = exp.format;
  const db2 = S.local({ key: "other.store" });
  await db2.collection("labels").doc("r1~ana").set({ by: "ana", round: "r1", items: { A: { l: "undone", t: 0 }, Z: { l: "eos", t: 9 } } });
  out.imported = db2.importAll(exp);
  out.merged = (await db2.collection("labels").doc("r1~ana").get()).data().items;
  try { db2.importAll({ format: "nope" }); } catch (e) { out.badImport = e.code; }
  try { db.collection("bad name"); } catch (e) { out.badColl = e.code; }
  out.sameOrigin = [S.sameOriginBase("api/"), S.sameOriginBase("https://evil.example/"), S.sameOriginBase("//evil/"), S.sameOriginBase("/pr/api")];
  console.log(JSON.stringify(out));
})();
"""


@pytest.mark.skipif(not NODE, reason="node not installed")
def test_local_store_semantics(tmp_path):
    p = tmp_path / "store.js"
    p.write_text(STORE_TEST % scripts()["pr-store"])
    out = json.loads(subprocess.run([NODE, str(p)], capture_output=True, text=True, check=True).stdout)
    assert out["missing"] is False and out["updateMissing"] == "invalid_argument"
    assert out["doc"]["items"]["A"] == {"l": "eos", "t": 1, "fix": [[3, 4]]} and out["doc"]["items"]["B"]["l"] == "not"
    assert out["doc"]["updated"] == 2 and out["doc"]["by"] == "ana"
    assert out["snaps"][0] == ["r1~ana"] and len(out["snaps"]) >= 2
    assert out["persisted"] == "eos" and out["expFormat"] == "pathrounds-export"
    assert out["imported"] == 2
    assert out["merged"]["A"]["l"] == "eos" and out["merged"]["Z"]["l"] == "eos"  # newest record per item wins
    assert out["badImport"] == "invalid_argument" and out["badColl"] == "invalid_argument"
    assert out["sameOrigin"] == ["api/", None, None, "/pr/api/"]
