"""Ensure every Supabase control-plane request protects the bot-manager secret with HTTPS."""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
REPO = ROOT.parent
FILES = {
    "trigger": (REPO / "supabase/functions/trigger-bot/index.ts").read_text(encoding="utf-8"),
    "stop": (REPO / "supabase/functions/stop-trading-bot/index.ts").read_text(encoding="utf-8"),
    "admin_stop": (REPO / "supabase/functions/admin-stop-bots/index.ts").read_text(encoding="utf-8"),
    "health": (REPO / "supabase/functions/verify-bot-manager/index.ts").read_text(encoding="utf-8"),
}


class BotManagerTransportTests(unittest.TestCase):
    def test_all_manager_callers_reject_plaintext_and_embedded_credentials(self):
        for name, source in FILES.items():
            with self.subTest(name=name):
                self.assertIn("protocol !== 'https:'" if name in ("trigger", "stop", "health")
                              else 'protocol !== "https:"', source)
                self.assertIn("parsedManagerUrl.username", source)
                self.assertIn("parsedManagerUrl.password", source)

    def test_all_requests_use_validated_endpoint_variables(self):
        self.assertIn("fetch(managerEndpoint", FILES["trigger"])
        self.assertIn("fetch(stopEndpoint", FILES["stop"])
        self.assertIn("fetch(validatedBotManagerEndpoint", FILES["admin_stop"])
        self.assertIn("fetch(healthEndpoint", FILES["health"])

    def test_admin_stop_uses_the_bot_managers_expected_bearer_header(self):
        self.assertIn('"Authorization": `Bearer ${botManagerSecret}`', FILES["admin_stop"])
        self.assertNotIn('"x-custom-auth": botManagerSecret', FILES["admin_stop"])

    def test_health_check_does_not_send_secret_to_unvalidated_url(self):
        source = FILES["health"]
        self.assertLess(
            source.index("parsedManagerUrl.protocol !== 'https:'"),
            source.index("fetch(healthEndpoint"),
        )

    def test_stop_request_does_not_send_secret_to_unvalidated_url(self):
        source = FILES["stop"]
        self.assertLess(
            source.index("parsedManagerUrl.protocol !== 'https:'"),
            source.index("fetch(stopEndpoint"),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
