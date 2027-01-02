from unittest import TestCase
from unittest.mock import patch

import support  # noqa: F401

from app.services import pbx_health


class PbxHealthTests(TestCase):
    def test_healthy_pbx_reports_ok(self):
        with (
            patch.object(pbx_health, "list_trunks", return_value=[{"name": "t1", "enabled": True, "register_enabled": True}]),
            patch.object(
                pbx_health,
                "list_call_routing_item_rules",
                return_value=[{"name": "r1", "enabled": True, "config": {"trunk": "t1", "source_type": "group", "source_values": "Admin"}}],
            ),
            patch.object(pbx_health, "profiles_by_extension", return_value={"309": {"extension": "309", "group_name": "Admin"}}),
            patch.object(pbx_health, "_fetch_inbound_and_queue_issues", return_value=([], [])),
            patch.object(pbx_health, "_count_recent_outbound_zero_sec_fails", return_value=0),
        ):
            report = pbx_health.evaluate_pbx_health(object(), trunk_registrations={"t1": "Registered"})
        self.assertTrue(report["ok"])
        self.assertEqual(report["summary"]["errors"], 0)
        self.assertEqual(report["summary"]["warnings"], 0)
        self.assertEqual(report["summary"]["trunks_registered"], 1)

    def test_detects_unregistered_trunk_inbound_queue_and_zero_sec_spike(self):
        with (
            patch.object(pbx_health, "list_trunks", return_value=[{"name": "t1", "enabled": True, "register_enabled": True}]),
            patch.object(
                pbx_health,
                "list_call_routing_item_rules",
                return_value=[{"name": "r1", "enabled": True, "config": {"trunk": "missing_trunk", "source_type": "user", "source_values": "309"}}],
            ),
            patch.object(pbx_health, "profiles_by_extension", return_value={"309": {"extension": "309", "group_name": "Admin"}}),
            patch.object(
                pbx_health,
                "_fetch_inbound_and_queue_issues",
                return_value=(["Inbound Route 'in1' points to missing trunk 'x'."], ["Enabled queue 'q1' (600) has no members."]),
            ),
            patch.object(pbx_health, "_count_recent_outbound_zero_sec_fails", return_value=5),
        ):
            report = pbx_health.evaluate_pbx_health(object(), trunk_registrations={"t1": "Unregistered"})
        self.assertFalse(report["ok"])
        self.assertEqual(report["summary"]["errors"], 3)
        self.assertEqual(report["summary"]["warnings"], 2)
        self.assertEqual(len(report["issues"]), 5)

    def test_webhook_alert_respects_cooldown(self):
        pbx_health._last_alert_sent.clear()
        fake_report = {
            "ok": False,
            "summary": {"errors": 1, "warnings": 0},
            "checks": [{"key": "trunks", "label": "SIP Trunks", "status": "error", "detail": "Trunk down"}],
            "issues": ["Trunk down"],
        }
        with (
            patch.object(pbx_health, "evaluate_pbx_health", return_value=fake_report),
            patch.object(pbx_health, "_send_health_webhook", return_value=True) as mock_send,
        ):
            first = pbx_health.run_health_alerts_once(object())
            second = pbx_health.run_health_alerts_once(object())
        self.assertEqual(first["alerts_sent"], ["trunks"])
        self.assertEqual(second["alerts_sent"], [])
        self.assertEqual(mock_send.call_count, 1)
