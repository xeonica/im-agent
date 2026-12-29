"""No OAuth or provider calls are made by these tests."""
import json
import os

import pytest

from scripts.bootstrap_drive_backup import pkce_challenge, save_secret_file


def test_pkce_known_vector():
    assert pkce_challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk") == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_secret_output_mode_and_no_overwrite(tmp_path):
    path = tmp_path / "secrets.json"
    values = {"GOOGLE_DRIVE_REFRESH_TOKEN": "fake"}
    save_secret_file(path, values)
    assert json.loads(path.read_text()) == values
    if os.name != "nt":
        assert path.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        save_secret_file(path, {"changed": "no"})
    assert json.loads(path.read_text()) == values
