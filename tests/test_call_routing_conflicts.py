from unittest import TestCase

import support  # noqa: F401

from app.services.call_routing import (
    build_outbound_assignment_map,
    find_outbound_health_warnings,
    find_outbound_route_conflicts,
)


class OutboundRouteConflictTests(TestCase):
    def setUp(self):
        self.profiles = {
            "909": {"extension": "909", "group_name": "demo"},
            "910": {"extension": "910", "group_name": "demo"},
            "309": {"extension": "309", "group_name": "Admin"},
        }
        self.existing_rules = [
            {
                "id": 1,
                "section_slug": "outgoing-calls",
                "item_slug": "routes",
                "name": "outbound 1",
                "enabled": True,
                "config": {
                    "trunk": "09639145345",
                    "source_type": "group",
                    "source_values": "demo",
                    "dial_pattern": "_X.",
                },
            },
            {
                "id": 2,
                "section_slug": "outgoing-calls",
                "item_slug": "routes",
                "name": "disabled route",
                "enabled": False,
                "config": {
                    "trunk": "09639747470",
                    "source_type": "user",
                    "source_values": "309",
                    "dial_pattern": "_X.",
                },
            },
        ]

    def test_blocks_user_already_in_another_routes_group(self):
        conflicts = find_outbound_route_conflicts(
            self.existing_rules,
            self.profiles,
            source_type="user",
            source_values="909",
            exclude_rule_name="outbound 2",
        )
        self.assertEqual(len(conflicts), 1)
        self.assertIn("909", conflicts[0])
        self.assertIn("outbound 1", conflicts[0])
        self.assertIn("group 'demo'", conflicts[0])
        self.assertIn("09639145345", conflicts[0])

    def test_blocks_group_when_member_is_assigned_directly_elsewhere(self):
        rules = [
            {
                "id": 10,
                "section_slug": "outgoing-calls",
                "item_slug": "routes",
                "name": "direct route",
                "enabled": True,
                "config": {
                    "trunk": "09639747470",
                    "source_type": "user",
                    "source_values": "909",
                    "dial_pattern": "_X.",
                },
            }
        ]
        conflicts = find_outbound_route_conflicts(
            rules,
            self.profiles,
            source_type="group",
            source_values="demo",
            exclude_rule_name="group route",
        )
        self.assertEqual(len(conflicts), 1)
        self.assertIn("group 'demo'", conflicts[0])
        self.assertIn("909", conflicts[0])
        self.assertIn("directly", conflicts[0])

    def test_blocks_same_group_on_different_route(self):
        conflicts = find_outbound_route_conflicts(
            self.existing_rules,
            self.profiles,
            source_type="group",
            source_values="demo",
            exclude_rule_name="outbound 2",
        )
        self.assertTrue(any("outbound 1" in c and "group 'demo'" in c for c in conflicts))

    def test_allows_editing_same_route_and_ignores_disabled_routes(self):
        self.assertEqual(
            find_outbound_route_conflicts(
                self.existing_rules,
                self.profiles,
                source_type="group",
                source_values="demo",
                exclude_rule_name="outbound 1",
            ),
            [],
        )
        self.assertEqual(
            find_outbound_route_conflicts(
                self.existing_rules,
                self.profiles,
                source_type="user",
                source_values="309",
                exclude_rule_name="outbound 2",
            ),
            [],
        )

    def test_assignment_map_and_health_warnings(self):
        usage = build_outbound_assignment_map(self.existing_rules, self.profiles)
        self.assertIn("outbound 1", usage["groups"]["demo"])
        self.assertIn("group 'demo'", usage["extensions"]["909"])

        warnings = find_outbound_health_warnings(
            [
                {
                    "name": "broken_route",
                    "enabled": True,
                    "config": {"trunk": "icc", "source_type": "group", "source_values": "demo"},
                },
                {
                    "name": "overlap_route",
                    "enabled": True,
                    "config": {"trunk": "09639145345", "source_type": "user", "source_values": "909"},
                },
            ],
            [{"name": "09639145345", "enabled": True}],
            self.profiles,
        )
        self.assertTrue(any("missing or disabled trunk 'icc'" in w for w in warnings))
        self.assertTrue(any("Extension 909" in w for w in warnings))
