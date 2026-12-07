import json
import stat

import pytest

from plutos.secrets import FIELDS, InvalidSecret, SecretStore, ending_of

KEY = "demo-key-0123456789abcdef"  # made up


def test_a_saved_secret_is_set_and_shows_only_its_ending(tmp_path):
    store = SecretStore(tmp_path)
    status = store.set("eodhd_api_key", KEY)
    assert (status.is_set, status.ending) == (True, "cdef")
    assert store.get("eodhd_api_key") == KEY
    by_name = {s.field.name: s for s in store.status()}
    assert by_name["eodhd_api_key"].ending == "cdef"
    assert not by_name["anthropic_api_key"].is_set
    assert [s.field.name for s in store.status()] == [f.name for f in FIELDS]


def test_a_secret_survives_a_restart(tmp_path):
    SecretStore(tmp_path).set("anthropic_api_key", KEY)
    again = SecretStore(tmp_path)  # a new process reads the same file
    assert again.get("anthropic_api_key") == KEY
    assert again.status_of("anthropic_api_key").is_set


def test_the_file_is_private_and_holds_only_known_keys(tmp_path):
    store = SecretStore(tmp_path)
    store.set("ibkr_flex_token", KEY)
    assert stat.S_IMODE(store.path.stat().st_mode) == 0o600
    assert json.loads(store.path.read_text()) == {"ibkr_flex_token": KEY}
    assert [p.name for p in tmp_path.iterdir()] == ["secrets.json"]  # no temp file left


def test_short_values_show_no_ending():
    assert ending_of("884213") is None  # e.g. a query id: four characters would be most of it
    assert ending_of("123456789012") == "9012"


def test_replace_and_delete(tmp_path):
    store = SecretStore(tmp_path)
    store.set("eodhd_api_key", KEY)
    assert store.set("eodhd_api_key", "another-made-up-key-zzzz").ending == "zzzz"
    assert not store.delete("eodhd_api_key").is_set
    assert store.get("eodhd_api_key") is None
    assert not store.delete("eodhd_api_key").is_set  # deleting twice is fine


def test_whitespace_around_a_pasted_value_is_dropped(tmp_path):
    store = SecretStore(tmp_path)
    store.set("eodhd_api_key", f"  {KEY}\n")
    assert store.get("eodhd_api_key") == KEY


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("eodhd_api_key", "   "),
        ("eodhd_api_key", "x" * 513),
        ("eodhd_api_key", "two\nlines-of-a-made-up-key"),
        ("not_a_key", KEY),
    ],
)
def test_invalid_values_are_refused_without_echoing_them(tmp_path, name, value):
    store = SecretStore(tmp_path)
    with pytest.raises(InvalidSecret) as error:
        store.set(name, value)
    assert value.strip() == "" or value not in str(error.value)
    assert not store.path.exists()


def test_a_missing_or_foreign_file_content_is_ignored(tmp_path):
    store = SecretStore(tmp_path)
    assert store.status_of("eodhd_api_key").is_set is False
    store.path.write_text(json.dumps({"eodhd_api_key": KEY, "other": "x", "sec_contact": 5}))
    assert {s.field.name for s in store.status() if s.is_set} == {"eodhd_api_key"}
