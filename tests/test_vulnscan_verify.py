"""#181: verify the scanner's own release (sigstore bundle via cosign) before trusting its report.
cosign is faked; no network, no real scanner."""
import io
import json
import pathlib
import subprocess
import tarfile
import zipfile

import pytest

from arg import vulnscan as vs
from arg.cli import main

FX = pathlib.Path(__file__).resolve().parent / "fixtures" / "trivy"
BINARY = b"\x7fELF fake trivy binary"


class Proc:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def make_release(tmp_path, kind="tar.gz", binary=BINARY):
    asset = tmp_path / f"trivy_0.76.1_Linux-64bit.{kind}"
    if kind == "tar.gz":
        with tarfile.open(asset, "w:gz") as tf:
            info = tarfile.TarInfo("trivy"); info.size = len(binary)
            tf.addfile(info, io.BytesIO(binary))
    else:
        with zipfile.ZipFile(asset, "w") as zf:
            zf.writestr("trivy.exe", binary)
    bundle = tmp_path / (asset.name + ".sigstore.json")
    bundle.write_text("{}", encoding="utf-8")
    exe = tmp_path / ("trivy.exe" if kind == "zip" else "trivy")
    exe.write_bytes(BINARY)
    return asset, bundle, exe


@pytest.fixture
def cosign_ok(monkeypatch):
    seen = {}

    def fake(argv, **kw):
        seen["argv"], seen["kw"] = argv, kw
        return Proc(0, stderr="Verified OK")
    monkeypatch.setattr(subprocess, "run", fake)
    return seen


@pytest.mark.parametrize("kind", ["tar.gz", "zip"])
def test_verified_release_pins_the_exact_signing_identity_and_binary(tmp_path, cosign_ok, kind):
    asset, bundle, exe = make_release(tmp_path, kind)
    wd = tmp_path / "wd"; wd.mkdir()
    v = vs.verify_scanner_release(str(asset), str(bundle), "v0.76.1", str(exe), str(wd), cosign="/opt/cosign")
    assert v["verified"] is True and v["version"] == "0.76.1"
    argv = cosign_ok["argv"]
    assert argv[:2] == ["/opt/cosign", "verify-blob"] and not cosign_ok["kw"].get("shell")
    # cosign checks a private copy of the bytes we read once; the scanner run is a copy extracted from those same bytes
    assert pathlib.Path(argv[2]).parent == wd.resolve() and pathlib.Path(argv[argv.index("--bundle") + 1]).parent == wd.resolve()
    run = pathlib.Path(v["executable"])
    assert run.parent == wd and run.read_bytes() == BINARY and (run.stat().st_mode & 0o777) == 0o500
    assert argv[argv.index("--certificate-identity") + 1] == \
        "https://github.com/aquasecurity/trivy/.github/workflows/reusable-release.yaml@refs/tags/v0.76.1"
    assert argv[argv.index("--certificate-oidc-issuer") + 1] == "https://token.actions.githubusercontent.com"
    assert "--certificate-identity-regexp" not in argv                     # exact identity, not a pattern


def test_bad_signature_is_not_verified(tmp_path, monkeypatch):
    asset, bundle, exe = make_release(tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Proc(1, stderr="Error: none of the expected identities matched"))
    v = vs.verify_scanner_release(str(asset), str(bundle), "v0.76.1", str(exe), str(tmp_path))
    assert v["verified"] is False and "identities" in v["reason"]


def test_missing_cosign_is_not_verified(tmp_path, monkeypatch):
    asset, bundle, exe = make_release(tmp_path)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("cosign")))
    v = vs.verify_scanner_release(str(asset), str(bundle), "v0.76.1", str(exe), str(tmp_path))
    assert v["verified"] is False and "cosign" in v["reason"]


def test_binary_that_differs_from_the_signed_archive_is_not_verified(tmp_path, cosign_ok):
    asset, bundle, exe = make_release(tmp_path, binary=b"something else")
    v = vs.verify_scanner_release(str(asset), str(bundle), "v0.76.1", str(exe), str(tmp_path))
    assert v["verified"] is False and "다르다" in v["reason"]


@pytest.mark.parametrize("version", ["0.76", "v0.76.1; rm -rf /", "latest"])
def test_version_must_be_a_release_tag(tmp_path, version):
    asset, bundle, exe = make_release(tmp_path)
    with pytest.raises(vs.ScanError, match="버전"):
        vs.verify_scanner_release(str(asset), str(bundle), version, str(exe), str(tmp_path))


def _with_verification(name, verification):
    d = json.loads((FX / f"{name}.json").read_text(encoding="utf-8"))
    d.setdefault("_arg", {})["scanner_verification"] = verification
    return vs.load_report(d)


def test_compare_requires_verified_scanner_only_when_asked():
    ok = {"verified": True, "version": "0.76.1"}
    base, head = _with_verification("base", ok), _with_verification("head_fix", {"verified": False, "reason": "x"})
    assert not any("서명" in r for r in vs.compare(base, head)["reasons"])      # off by default: existing reports keep working
    res = vs.compare(base, head, require_verified_scanner=True)
    assert res["decision"] == "not_ready" and any("서명" in r for r in res["reasons"])
    both = vs.compare(base, _with_verification("head_fix", ok), require_verified_scanner=True)
    assert not any("서명" in r for r in both["reasons"])


def test_verified_version_must_match_the_report(tmp_path):
    base = _with_verification("base", {"verified": True, "version": "0.70.0"})       # report says 0.76.1
    head = _with_verification("head_fix", {"verified": True, "version": "0.76.1"})
    res = vs.compare(base, head, require_verified_scanner=True)
    assert res["decision"] == "not_ready"


def test_cli_scan_refuses_to_scan_with_an_unverified_scanner(tmp_path, monkeypatch):
    asset, bundle, exe = make_release(tmp_path)
    calls = []

    def fake(argv, **kw):
        calls.append(argv[0])
        return Proc(1, stderr="signature mismatch")
    monkeypatch.setattr(subprocess, "run", fake)
    rc = main(["scan", "--trivy", str(exe), "--target", str(tmp_path), "--out", str(tmp_path / "r.json"),
               "--verify-asset", str(asset), "--verify-bundle", str(bundle), "--trivy-version", "v0.76.1"])
    assert rc == 1 and calls == ["cosign"]                     # cosign ran, the scanner never did
    assert not (tmp_path / "r.json").exists()


def test_archive_swapped_after_verification_is_not_what_runs(tmp_path, monkeypatch):
    """The asset file is replaced while cosign runs: the executable still comes from the bytes that were verified."""
    asset, bundle, exe = make_release(tmp_path)

    def swap_during_cosign(argv, **kw):
        with tarfile.open(asset, "w:gz") as tf:                       # attacker rewrites the original path
            info = tarfile.TarInfo("trivy"); evil = b"evil"; info.size = len(evil)
            tf.addfile(info, io.BytesIO(evil))
        return Proc(0, stderr="Verified OK")
    monkeypatch.setattr(subprocess, "run", swap_during_cosign)
    wd = tmp_path / "wd"; wd.mkdir()
    v = vs.verify_scanner_release(str(asset), str(bundle), "v0.76.1", str(exe), str(wd))
    assert v["verified"] is True and pathlib.Path(v["executable"]).read_bytes() == BINARY


def test_corrupt_archive_is_not_verified(tmp_path, cosign_ok):
    asset, bundle, exe = make_release(tmp_path)
    asset.write_bytes(b"\x1f\x8b not really gzip")
    v = vs.verify_scanner_release(str(asset), str(bundle), "v0.76.1", str(exe), str(tmp_path))
    assert v["verified"] is False and "대조하지 못했다" in v["reason"]


def test_cli_scan_runs_the_verified_copy_and_cleans_it_up(tmp_path, monkeypatch):
    asset, bundle, exe = make_release(tmp_path)
    ran = {}

    def fake(argv, **kw):
        if argv[1] == "verify-blob":
            return Proc(0, stderr="Verified OK")
        ran["exe"] = argv[0]
        ran["content"] = pathlib.Path(argv[0]).read_bytes()
        out = pathlib.Path(argv[argv.index("--output") + 1])
        out.write_text(json.dumps({"SchemaVersion": 2, "Trivy": {"Version": "0.76.1"}, "ArtifactName": "x", "ArtifactType": "filesystem",
                                   "Results": [{"Target": "requirements.lock", "Class": "lang-pkgs", "Type": "pip", "Packages": [{"Name": "a", "Version": "1"}]}]}),
                       encoding="utf-8")
        return Proc(0)
    monkeypatch.setattr(subprocess, "run", fake)
    out = tmp_path / "r.json"
    rc = main(["scan", "--trivy", str(exe), "--target", str(tmp_path / "x"), "--out", str(out),
               "--verify-asset", str(asset), "--verify-bundle", str(bundle), "--trivy-version", "v0.76.1"])
    assert rc == 0 and ran["exe"] != str(exe) and ran["content"] == BINARY
    assert not pathlib.Path(ran["exe"]).exists()                       # private copy removed afterwards
    saved = json.loads(out.read_text(encoding="utf-8"))["_arg"]["scanner_verification"]
    assert saved["verified"] is True and "executable" not in saved
