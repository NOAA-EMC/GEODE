import os

from geode.configs import config_path


def test_installed_data_dirs_include_the_user_base(monkeypatch, tmp_path):
    user_base = str(tmp_path / "userbase")
    monkeypatch.setattr(config_path.site, "getuserbase", lambda: user_base)
    monkeypatch.setattr(config_path.sys, "prefix", "/opt/env")
    monkeypatch.setattr(config_path.sys, "base_prefix", "/opt/env")

    assert config_path.installed_data_dirs("configs") == [
        os.path.join("/opt/env", "share", "geode", "configs"),
        os.path.join(user_base, "share", "geode", "configs"),
    ]
