import tempfile
import unittest
from pathlib import Path

import auth


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        auth.USERS_DB_PATH = Path(self.temp_dir.name) / "users.db"
        auth.SECRET_FILE_PATH = Path(self.temp_dir.name) / ".auth_secret"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_register_login_and_session(self):
        user = auth.register_user("student1", "secure6")
        self.assertEqual(user["username"], "student1")
        self.assertIsNotNone(auth.authenticate_user(" student1 ", "secure6"))

        token = auth.create_session_token(user["id"], user["username"])
        self.assertEqual(auth.verify_session_token(token)["username"], "student1")

    def test_duplicate_wrong_password_and_malformed_hash(self):
        auth.register_user("student1", "secure6")
        with self.assertRaises(ValueError):
            auth.register_user("student1", "otherpassword")
        self.assertIsNone(auth.authenticate_user("student1", "wrongpass"))

        auth.init_auth_db()
        with auth._db() as conn:
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ?",
                ("not-a-valid-hash", "student1"),
            )
        self.assertIsNone(auth.authenticate_user("student1", "secure6"))

    def test_tampered_and_stale_tokens_are_rejected(self):
        user = auth.register_user("student1", "secure6")
        token = auth.create_session_token(user["id"], user["username"])
        self.assertIsNone(auth.verify_session_token(token + "-tampered"))

        with auth._db() as conn:
            conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        self.assertIsNone(auth.verify_session_token(token))


if __name__ == "__main__":
    unittest.main()
