import os

import pytest

from inlay import cli
from inlay.einrichten import main as setup_main
from inlay.einrichten import parse_env, render_env


def test_render_keeps_comments_and_quotes():
    template = "# Kommentar\nA=\nB=1\n"
    text = render_env(template, {"A": "x y", "B": "2", "C": "neu"})
    assert text.startswith("# Kommentar\nA=\"x y\"\nB=2\n")
    assert "C=neu" in text
    assert parse_env(text) == {"A": "x y", "B": "2", "C": "neu"}


def test_setup_wizard_generates_tokens_and_keeps_values(tmp_path):
    template = tmp_path / ".env.example"
    template.write_text(
        "INLAY_PUBLIC_HOST=\nINLAY_STREAM_TOKEN=\nINLAY_ADMIN_TOKEN=\nANTHROPIC_API_KEY=\n"
        "SMTP_PORT=587\n", "utf-8")
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=alt\n", "utf-8")
    caddy = tmp_path / "Caddyfile"
    caddy.write_text("inlay.deine-domain.de {\n    reverse_proxy inlay:8000\n}\n", "utf-8")
    plain = iter(["inlay.test.de"] + [""] * 20)
    secret = iter([""] * 20)
    out = []
    assert setup_main(ask=lambda _q: next(plain), ask_secret=lambda _q: next(secret),
                      out=out.append, env_file=env, template_file=template,
                      caddy_file=caddy) == 0
    assert caddy.read_text("utf-8").startswith("inlay.test.de {")
    values = parse_env(env.read_text("utf-8"))
    assert values["INLAY_PUBLIC_HOST"] == "inlay.test.de"
    assert len(values["INLAY_STREAM_TOKEN"]) == 64 and len(values["INLAY_ADMIN_TOKEN"]) == 64
    assert values["ANTHROPIC_API_KEY"] == "alt" and values["SMTP_PORT"] == "587"
    assert oct(os.stat(env).st_mode)[-3:] == "600"


def test_cli_help_and_unknown(capsys):
    cli.main(["hilfe"])
    assert "inlay neu" in capsys.readouterr().out
    with pytest.raises(SystemExit) as exc:
        cli.main(["quatsch"])
    assert exc.value.code == 2


def test_cli_test_needs_tenant(capsys):
    with pytest.raises(SystemExit):
        cli.main(["test"])
    assert "inlay test <betrieb>" in capsys.readouterr().out


def test_tenant_file_resolves_id(monkeypatch, tmp_path):
    (tmp_path / "tenants").mkdir()
    (tmp_path / "tenants" / "roma.yaml").write_text("x", "utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli._tenant_file("roma") == os.path.join("tenants", "roma.yaml")


def test_reload_remote_without_config(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("INLAY_PUBLIC_HOST", raising=False)
    assert cli.reload_remote() == 1
    assert "fehlt" in capsys.readouterr().out
