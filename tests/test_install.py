import json
import sys
from pathlib import Path

import pytest

from fusion_mcp.config import ROOT


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
    monkeypatch.setattr(Path, "home", classmethod(lambda _: tmp_path))
    for key in ("deploy", "clients"):
        sys.modules.pop(key, None)
    import clients
    import deploy

    deploy.install()
    deploy.install()
    yield clients, deploy
    for key in ("deploy", "clients"):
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
