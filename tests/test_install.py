import json
import sys
from pathlib import Path

import pytest

from fusion_mcp import __version__
from fusion_mcp.config import ROOT


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(Path, "home", classmethod(lambda _: tmp_path))
    for key in ("deploy", "clients", "doctor"):
        sys.modules.pop(key, None)
    import clients
    import deploy

    deploy.install()
    deploy.install()
    yield clients, deploy
    for key in ("deploy", "clients", "doctor"):
        sys.modules.pop(key, None)


def test_all_clients(cli):
    clients, deploy = cli
    clients.generate(deploy.HOME / "templates", sys.executable)
    for name, (_sub, path, group, folder) in clients.CLIENTS.items():
        if not path:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        sample = {group: {"other": {"command": "keep"}}, "user": "unchanged"}
        toml = path.suffix == ".toml"
        path.write_text(
            clients.tomlkit.dumps(sample) if toml else json.dumps(sample),
            encoding="utf8",
        )
        clients.change(name)
        clients.change(name)
        if folder:
            assert (clients.USER / folder / "fusion-design" / "SKILL.md").exists()
        assert "fusion_mcp" in path.read_text("utf8")
        clients.change(name, True)
        data = (clients.tomlkit.parse if toml else json.loads)(path.read_text("utf8"))
        assert data == sample
    deploy.deploy(None, deploy.ADDIN, True)
    deploy.deploy(None, deploy.SKILL, True)
    assert not deploy.ADDIN.exists()
    assert not deploy.SKILL.exists()


def test_conflict(cli):
    clients, deploy = cli
    path = clients.CLIENTS["Gemini"][1]
    deploy.dump(path, {"mcpServers": {"fusion": {"command": "other"}}})
    with pytest.raises(SystemExit):
        clients.change("Gemini")
    assert deploy.read(path)["mcpServers"]["fusion"]["command"] == "other"
    (deploy.SKILL / "SKILL.md").write_text("custom", encoding="utf8")
    with pytest.raises(SystemExit):
        deploy.install()
    assert (deploy.SKILL / "SKILL.md").read_text() == "custom"


@pytest.mark.parametrize("running", ["0.7.0", __version__, None])
async def test_doctor_distinguishes_running_bridge_from_manifest(
    cli, running, monkeypatch, capsys
):
    import doctor

    async def status(_engine):
        return {
            "native": None,
            "bridge": {"bridge_version": running, "handlers": []} if running else None,
            "errors": {} if running else {"bridge": "Not started"},
        }

    monkeypatch.setattr(doctor.Engine, "status", status)
    await doctor.check()
    out = capsys.readouterr().out
    assert f"FormFusion server: {__version__} Installed Bridge: {__version__}" in out
    assert ("Bridge version mismatch" in out) == (running == "0.7.0")
    assert ("modal dialog" in out) == (running is None)
    if running:
        assert f"Running Bridge: {running}" in out
