"""Custom endpoints: validation, the endpoints file, and the keychain (T78)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from pydantic import ValidationError

from spoolhq.services.endpoints import (
    EndpointError,
    EndpointExistsError,
    EndpointFields,
    EndpointNotFoundError,
    LastTest,
    ProbeResult,
    add_endpoint,
    delete_endpoint,
    endpoints_path,
    get_endpoint,
    list_endpoints,
    record_test,
    update_endpoint,
)
from spoolhq.services.projects.yaml_io import dump, loader
from spoolhq.services.secrets import endpoint_account, read_endpoint_key
from tests.conftest import MemoryKeyring

KEY = "sk-endpoint-key-0123456789"  # noqa: S105 - a fake value the tests look for


def fields(name: str = "local", base_url: str = "http://127.0.0.1:8080/v1") -> EndpointFields:
    return EndpointFields(name=name, base_url=base_url)


def result(passed: bool = True) -> LastTest:
    probe = ProbeResult(passed=passed, message="m")
    return LastTest(at=datetime(2026, 12, 6, tzinfo=UTC), reachable=probe, calls_tools=probe)


def test_an_https_url_is_accepted() -> None:
    assert fields(base_url="https://api.example.com/v1").base_url == "https://api.example.com/v1"


@pytest.mark.parametrize("url", ["http://127.0.0.1:8080/v1", "http://localhost:11434/v1"])
def test_plain_http_on_loopback_is_accepted(url: str) -> None:
    assert fields(base_url=url).base_url == url


def test_plain_http_elsewhere_is_refused_naming_localhost() -> None:
    with pytest.raises(ValidationError, match="plain http is allowed only on localhost"):
        fields(base_url="http://api.example.com/v1")


def test_a_user_name_and_password_are_refused() -> None:
    with pytest.raises(ValidationError, match="user name or password"):
        fields(base_url="https://user:pw@host/v1")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://host/v1"])
def test_other_schemes_are_refused(url: str) -> None:
    with pytest.raises(ValidationError, match="must start with http"):
        fields(base_url=url)


def test_a_quote_is_refused() -> None:
    with pytest.raises(ValidationError, match="may not contain"):
        fields(base_url='https://host/v1"\nmodel_provider="x')


def test_a_newline_is_refused() -> None:
    with pytest.raises(ValidationError, match="may not contain"):
        fields(base_url="https://host/v1\nx")


@pytest.mark.parametrize("url", ["https://host/v1#x", "https://host\\v1", "https:///v1"])
def test_a_hash_a_backslash_and_no_host_are_refused(url: str) -> None:
    with pytest.raises(ValidationError):
        fields(base_url=url)


@pytest.mark.parametrize("name", ["my endpoint", "my.endpoint", "Local", ""])
def test_a_name_outside_lowercase_digits_dash_underscore_is_refused(name: str) -> None:
    with pytest.raises(ValidationError, match="a-z, 0-9"):
        fields(name=name)


def test_wire_api_defaults_to_responses_and_a_blank_label_is_none() -> None:
    endpoint = EndpointFields(name="x", base_url="https://h/v1", label="  ")
    assert (endpoint.wire_api, endpoint.label) == ("responses", None)


def test_a_second_endpoint_with_the_same_name_is_refused(home: Path) -> None:
    home.mkdir()
    add_endpoint(home, fields(), None)
    with pytest.raises(EndpointExistsError, match="already exists"):
        add_endpoint(home, fields(base_url="https://other.example.com/v1"), None)
    assert len(list_endpoints(home)) == 1


def test_an_endpoint_round_trips_through_the_file_byte_for_byte(home: Path) -> None:
    home.mkdir()
    add_endpoint(home, fields(), None)
    add_endpoint(home, EndpointFields(name="hosted", base_url="https://h/v1", label="H"), None)
    record_test(home, fields(), result())
    path = endpoints_path(home)
    text = path.read_text(encoding="utf-8")
    assert dump(loader().load(text)) == text
    update_endpoint(home, fields(), None)  # no change
    assert path.read_text(encoding="utf-8") == text
    assert [e.name for e in list_endpoints(home)] == ["local", "hosted"]
    assert get_endpoint(home, "local").last_test == result()


def test_a_comment_in_the_file_survives_a_change(home: Path) -> None:
    home.mkdir()
    add_endpoint(home, fields(), None)
    path = endpoints_path(home)
    path.write_text("# mine\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    update_endpoint(home, EndpointFields(name="local", base_url=fields().base_url, label="L"), None)
    assert path.read_text(encoding="utf-8").startswith("# mine\n")


def test_the_key_is_in_the_keychain_and_never_in_the_file(
    home: Path, keychain: MemoryKeyring
) -> None:
    home.mkdir()
    add_endpoint(home, fields(), KEY)
    assert keychain.passwords == {("spoolhq", endpoint_account("local")): KEY}
    assert read_endpoint_key("local") == KEY
    assert KEY not in endpoints_path(home).read_text(encoding="utf-8")
    update_endpoint(home, fields(), None)  # no key keeps the stored one
    assert read_endpoint_key("local") == KEY


def test_an_empty_key_is_refused_with_the_placeholder_hint(home: Path) -> None:
    home.mkdir()
    with pytest.raises(ValueError, match="placeholder"):
        add_endpoint(home, fields(), " ")
    assert list_endpoints(home) == []


def test_deleting_an_endpoint_deletes_its_key(home: Path, keychain: MemoryKeyring) -> None:
    home.mkdir()
    add_endpoint(home, fields(), KEY)
    add_endpoint(home, fields(name="other"), "other-key")
    delete_endpoint(home, "local")
    assert [e.name for e in list_endpoints(home)] == ["other"]
    assert read_endpoint_key("local") is None
    assert read_endpoint_key("other") == "other-key"
    with pytest.raises(EndpointNotFoundError):
        delete_endpoint(home, "local")


def test_a_new_url_drops_the_last_test_and_a_test_of_other_values_is_not_kept(
    home: Path,
) -> None:
    home.mkdir()
    add_endpoint(home, fields(), None)
    assert record_test(home, fields(base_url="http://127.0.0.1:9/v1"), result()) is False
    assert record_test(home, fields(name="unsaved"), result()) is False
    assert record_test(home, fields(), result()) is True
    update_endpoint(home, fields(base_url="http://127.0.0.1:9/v1"), None)
    assert get_endpoint(home, "local").last_test is None
    with pytest.raises(EndpointNotFoundError):
        update_endpoint(home, fields(name="nope"), None)
    with pytest.raises(EndpointNotFoundError):
        get_endpoint(home, "nope")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("endpoints: [", "not valid YAML"),
        ("endpoints: 3\n", "must hold"),
        ("endpoints:\n  - name: Bad\n    base_url: https://h\n", "a-z, 0-9"),
    ],
)
def test_a_broken_file_is_an_error_naming_it(home: Path, text: str, message: str) -> None:
    home.mkdir()
    endpoints_path(home).write_text(text, encoding="utf-8")
    with pytest.raises(EndpointError, match=message):
        list_endpoints(home)


def test_an_empty_or_missing_file_has_no_endpoints(home: Path) -> None:
    home.mkdir()
    assert list_endpoints(home) == []
    endpoints_path(home).write_text("", encoding="utf-8")
    assert list_endpoints(home) == []
