import unittest

from astreum.consensus.account.create import create_account

from modes.api.accounts import _serialize_account


class TestSerializeAccount(unittest.TestCase):
    def test_the_api_returns_the_credential(self):
        account = create_account(
            balance=5,
            auth_algo=b"\xaa" * 32,
            auth_algo_block=b"\xbb" * 32,
            auth_key=b"\xcc" * 32,
        )

        data = _serialize_account(account)

        self.assertEqual(data["auth_algo"], "aa" * 32)
        self.assertEqual(data["auth_algo_block"], "bb" * 32)
        self.assertEqual(data["auth_key"], "cc" * 32)

    def test_an_account_without_a_verifier_names_no_auth_block(self):
        data = _serialize_account(create_account())

        self.assertEqual(data["auth_algo"], "00" * 32)
        self.assertIsNone(data["auth_algo_block"])
        self.assertEqual(data["auth_key"], "")

    def test_the_old_fields_stay(self):
        data = _serialize_account(create_account(balance=7, counter=3))

        self.assertEqual(data["balance"], 7)
        self.assertEqual(data["counter"], 3)
        self.assertEqual(data["code_hash"], "00" * 32)


if __name__ == "__main__":
    unittest.main()
