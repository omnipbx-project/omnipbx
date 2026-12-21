import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "apps" / "app"))

from app.services.asterisk import render_pjsip_config
from app.services.erp_integration import (
    MAX_ERP_CLIENTS,
    check_rate_limit,
    classify_missed_reason,
    compute_etag,
    decode_cursor,
    encode_cursor,
    get_active_calls_payload,
    get_extension_status_payload,
    normalize_phone,
    parse_supervisor_allowlist,
    sign_recording_url_token,
    verify_recording_url_token,
)


def test_max_erp_clients_constant():
    assert MAX_ERP_CLIENTS == 10


def test_normalize_phone():
    assert normalize_phone("+8801618462064") == "01618462064"
    assert normalize_phone("8801618462064") == "01618462064"
    assert normalize_phone("01618-462064") == "01618462064"
    assert normalize_phone("") == ""


def test_supervisor_allowlist_parsing():
    assert parse_supervisor_allowlist("300, 301, bad, 302") == {"300", "301", "302"}
    assert parse_supervisor_allowlist("") == set()


def test_cursor_roundtrip():
    token = encode_cursor("2026-12-21T10:00:00+00:00", "1766052100.42")
    decoded = decode_cursor(token)
    assert decoded == ("2026-12-21T10:00:00+00:00", "1766052100.42")
    assert decode_cursor("not-valid!!!") is None


def test_etag_is_stable():
    payload = {"a": 1, "b": [2, 3]}
    assert compute_etag(payload) == compute_etag({"b": [2, 3], "a": 1})


def test_rate_limiter_enforces_limit():
    client_id = 999991
    assert check_rate_limit(client_id, 2) is True
    assert check_rate_limit(client_id, 2) is True
    assert check_rate_limit(client_id, 2) is False


def test_classify_missed_reason_covers_all_cases():
    assert classify_missed_reason([{"dcontext": "after-hours", "disposition": "NO ANSWER"}]) == "after_hours"
    assert classify_missed_reason([{"lastapp": "VoiceMail", "disposition": "NO ANSWER"}]) == "voicemail"
    assert classify_missed_reason([{"queue_name": "sales", "disposition": "NO ANSWER"}]) == "queue_abandoned"
    assert classify_missed_reason([{"ivr_name": "main", "disposition": "NO ANSWER"}]) == "ivr_abandoned"
    assert classify_missed_reason([{"disposition": "BUSY", "callee_extension": "309"}]) == "busy"
    assert classify_missed_reason([{"disposition": "FAILED", "callee_extension": "309"}]) == "failed"
    assert classify_missed_reason([{"disposition": "NO ANSWER", "callee_extension": ""}]) == "dnd_or_offline"
    assert classify_missed_reason([{"disposition": "NO ANSWER", "callee_extension": "309"}]) == "no_answer"


def test_recording_signed_url_token_and_expiry():
    with patch("app.services.erp_integration._get_signing_secret", return_value="test-secret"):
        future = int(time.time()) + 300
        sig = sign_recording_url_token(None, identifier="1766052100.42", action="stream", expires_at=future)
        assert verify_recording_url_token(None, identifier="1766052100.42", action="stream", expires_at=future, signature=sig)
        assert not verify_recording_url_token(None, identifier="1766052100.42", action="download", expires_at=future, signature=sig)
        past = int(time.time()) - 10
        assert not verify_recording_url_token(None, identifier="1766052100.42", action="stream", expires_at=past, signature=sig)


def test_active_calls_and_extension_status_from_snapshot():
    snapshot = {
        "generated_at": datetime.now(UTC).isoformat(),
        "active_calls": [
            {
                "id": "PJSIP/309-0000001a",
                "linkedid": "1766052100.42",
                "extension": "309",
                "caller": "01618462064",
                "callee": "309",
                "direction": "inbound",
                "status": "Up",
                "duration_seconds": 42,
            }
        ],
        "active_users": [
            {"extension": "309", "display_name": "Rahim", "status": "On Call", "dnd": False},
            {"extension": "310", "display_name": "Karim", "status": "Online", "dnd": False},
            {"extension": "311", "display_name": "Salma", "status": "Offline", "dnd": True},
        ],
    }
    with patch("app.services.erp_integration.live_event_hub.get_snapshot", return_value=snapshot):
        active = get_active_calls_payload(ext="309")
        assert active["stale"] is False
        assert active["summary"]["total"] == 1
        assert active["data"][0]["can_spy"] is True

        statuses = get_extension_status_payload()
        assert statuses["summary"]["on_call"] == 1
        assert statuses["summary"]["online"] == 1
        assert statuses["summary"]["dnd"] == 1


def test_pjsip_allow_transfer_explicitly_set():
    config = render_pjsip_config(
        [
            {
                "extension": "309",
                "display_name": "Agent 309",
                "secret": "supersecret",
                "context": "omnipbx-internal",
                "transport": "transport-wss",
                "simultaneous_device_limit": 2,
                "enabled": True,
            }
        ]
    )
    assert "allow_transfer = yes" in config
