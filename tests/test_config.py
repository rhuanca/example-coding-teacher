import unittest

from coding_teacher.config import Config, ConfigError

SECRET = "x" * 40


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        config = Config.from_env({"TEACHER_SESSION_SECRET": SECRET})
        self.assertEqual(config.review_model, "claude-opus-5-5")
        self.assertEqual(config.daily_llm_cap, 12)
        self.assertTrue(config.secure_cookies)

    def test_waiting_text(self):
        default = Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TEACHER_PARENT_NAME": "Papa"})
        self.assertEqual(default.kid_waiting_text,
                         "Papa is looking at your code. You do not need to do anything now.")
        own = Config.from_env({"TEACHER_SESSION_SECRET": SECRET,
                               "TEACHER_WAITING_TEXT": " Dad reads this in the evening. "})
        self.assertEqual(own.kid_waiting_text, "Dad reads this in the evening.")

    def test_secret_required_and_long(self):
        for env in [{}, {"TEACHER_SESSION_SECRET": "short"}]:
            with self.subTest(env=env), self.assertRaises(ConfigError):
                Config.from_env(env)

    def test_overrides(self):
        config = Config.from_env({
            "TEACHER_SESSION_SECRET": SECRET,
            "TEACHER_DAILY_LLM_CAP": "3",
            "TEACHER_PARENT_NAME": "Papa",
            "TEACHER_INSECURE_COOKIES": "1",
        })
        self.assertEqual((config.daily_llm_cap, config.parent_name), (3, "Papa"))
        self.assertFalse(config.secure_cookies)

    def test_telegram_needs_both_settings(self):
        for env in [{"TELEGRAM_BOT_TOKEN": "t"}, {"TELEGRAM_PARENT_CHAT_ID": "1"}]:
            with self.subTest(env=env), self.assertRaises(ConfigError):
                Config.from_env({"TEACHER_SESSION_SECRET": SECRET, **env})

    def test_telegram_settings(self):
        config = Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TELEGRAM_BOT_TOKEN": "t",
                                  "TELEGRAM_PARENT_CHAT_ID": "42",
                                  "TEACHER_PUBLIC_URL": "https://teacher.example/"})
        self.assertEqual((config.telegram_token, config.telegram_parent_chat_id), ("t", 42))
        self.assertEqual(config.public_url, "https://teacher.example")

    def test_group_chat_refused(self):
        with self.assertRaises(ConfigError):
            Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TELEGRAM_BOT_TOKEN": "t",
                             "TELEGRAM_PARENT_CHAT_ID": "-100123"})

    def test_public_url_must_be_https(self):
        with self.assertRaises(ConfigError):
            Config.from_env({"TEACHER_SESSION_SECRET": SECRET,
                             "TEACHER_PUBLIC_URL": "http://teacher.example"})

    def test_access_needs_both_settings(self):
        for env in [{"TEACHER_ACCESS_TEAM_DOMAIN": "family.cloudflareaccess.com"},
                    {"TEACHER_ACCESS_AUD": "abc"}]:
            with self.subTest(env=env), self.assertRaises(ConfigError):
                Config.from_env({"TEACHER_SESSION_SECRET": SECRET, **env})

    def test_access_team_domain_must_be_bare(self):
        for team in ["https://family.cloudflareaccess.com", ".family.cloudflareaccess.com",
                     "family.cloudflareaccess.com/", "family", "fam ily.cloudflareaccess.com"]:
            with self.subTest(team=team), self.assertRaises(ConfigError):
                Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TEACHER_ACCESS_AUD": "a",
                                 "TEACHER_ACCESS_TEAM_DOMAIN": team})

    def test_access_settings(self):
        config = Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TEACHER_ACCESS_AUD": "a1",
                                  "TEACHER_ACCESS_TEAM_DOMAIN": "family.cloudflareaccess.com"})
        self.assertEqual((config.access_team_domain, config.access_audience),
                         ("family.cloudflareaccess.com", "a1"))

    def test_allowed_hosts_follow_the_public_url(self):
        self.assertIsNone(Config.from_env({"TEACHER_SESSION_SECRET": SECRET}).allowed_hosts)
        config = Config.from_env({"TEACHER_SESSION_SECRET": SECRET,
                                  "TEACHER_PUBLIC_URL": "https://teacher.example.com"})
        self.assertEqual(config.allowed_hosts, ["teacher.example.com", "127.0.0.1", "localhost"])

    def test_bad_cap(self):
        with self.assertRaises(ConfigError):
            Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TEACHER_DAILY_LLM_CAP": "lots"})


if __name__ == "__main__":
    unittest.main()
