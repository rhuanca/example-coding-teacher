import unittest

from coding_teacher.passwords import hash_password, verify_password


class PasswordsTest(unittest.TestCase):
    def test_right_password_verifies(self):
        self.assertTrue(verify_password("dummy-password", hash_password("dummy-password")))

    def test_wrong_password_fails(self):
        self.assertFalse(verify_password("wrong", hash_password("dummy-password")))

    def test_same_password_gets_different_salt(self):
        self.assertNotEqual(hash_password("same"), hash_password("same"))

    def test_hash_does_not_contain_password(self):
        self.assertNotIn("dummy-password", hash_password("dummy-password"))

    def test_malformed_hash_fails_without_error(self):
        self.assertFalse(verify_password("x", "not-a-hash"))
        self.assertFalse(verify_password("x", "md5$1$1$1$00$00"))
        self.assertFalse(verify_password("x", "scrypt$zz$zz$zz$zz$zz"))
        self.assertFalse(verify_password("x", "scrypt$16384$8$1$zz$00"))
        self.assertFalse(verify_password("x", "scrypt$16384$8$1$00$é"))

    def test_hash_stores_its_cost(self):
        self.assertTrue(hash_password("x").startswith("scrypt$131072$8$1$"))

    def test_older_cheaper_hash_still_verifies(self):
        import hashlib

        salt = b"0123456789abcdef"
        digest = hashlib.scrypt(b"dummy", salt=salt, n=2**14, r=8, p=1)
        stored = f"scrypt$16384$8$1${salt.hex()}${digest.hex()}"
        self.assertTrue(verify_password("dummy", stored))


if __name__ == "__main__":
    unittest.main()
