import unittest

from coding_teacher.config import Config, ConfigError

SECRET = "x" * 40


class ConfigTest(unittest.TestCase):
    def test_defaults(self):
        config = Config.from_env({"TEACHER_SESSION_SECRET": SECRET})
        self.assertEqual(config.review_model, "claude-opus-5-5")
        self.assertEqual(config.daily_llm_cap, 12)
        self.assertTrue(config.secure_cookies)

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

    def test_bad_cap(self):
        with self.assertRaises(ConfigError):
            Config.from_env({"TEACHER_SESSION_SECRET": SECRET, "TEACHER_DAILY_LLM_CAP": "lots"})


if __name__ == "__main__":
    unittest.main()
