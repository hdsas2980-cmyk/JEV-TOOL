from pathlib import Path


def test_local_source_start_enables_loopback_auto_login():
    script = (Path(__file__).parents[1] / "start-local.ps1").read_text(encoding="utf-8-sig")
    assert '[string]$BindAddress = "127.0.0.1"' in script
    assert '$env:JEV_DEPLOYMENT_PROFILE = "development"' in script
    assert '$env:JEV_DEV_AUTO_LOGIN = "true"' in script


def test_release_builder_defaults_to_local_auto_login_without_embedding_a_password():
    backend = Path(__file__).parents[1]
    script = (backend / "build-windows.ps1").read_text(encoding="utf-8-sig")
    development = (backend / "jev.env.development.example").read_text(encoding="utf-8-sig")
    production = (backend / "jev.env.production.example").read_text(encoding="utf-8-sig")
    assert "[switch]$ProductionAuth" in script
    assert "[switch]$DevAutoLogin" in script
    assert "$UseDevAutoLogin = -not $ProductionAuth" in script
    assert '$ConfigTemplate = if ($UseDevAutoLogin)' in script
    assert '"jev.env.development.example"' in script
    assert '"jev.env.production.example"' in script
    assert "JEV_DEPLOYMENT_PROFILE=development" in development
    assert "JEV_DEV_AUTO_LOGIN=true" in development
    assert "JEV_HOST=127.0.0.1" in development
    assert "JEV_COOKIE_SECURE=false" in development
    assert "JEV_DEPLOYMENT_PROFILE=production" in production
    assert "JEV_DEV_AUTO_LOGIN=false" in production
    assert "JEV_COOKIE_SECURE=true" in production
    assert "JEV_ADMIN_PASSWORD=" in production
