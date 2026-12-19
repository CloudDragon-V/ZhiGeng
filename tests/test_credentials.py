"""Only synthetic, uniquely named credentials are created by this test."""
import os
import unittest
import uuid
from zhigeng.credentials import get_secret, set_secret, delete_secret


@unittest.skipUnless(os.name == "nt", "Windows-only Credential Manager integration")
class CredentialTests(unittest.TestCase):
    def test_roundtrip_and_delete(self):
        name = "test-" + uuid.uuid4().hex
        try:
            self.assertEqual(get_secret(name), "")
            set_secret(name, "synthetic-not-an-api-key")
            self.assertEqual(get_secret(name), "synthetic-not-an-api-key")
            set_secret(name, "changed-synthetic-value")
            self.assertEqual(get_secret(name), "changed-synthetic-value")
        finally:
            delete_secret(name)
        self.assertEqual(get_secret(name), "")


if __name__ == "__main__":
    unittest.main()
