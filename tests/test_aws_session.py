"""Checks assume-role wiring without needing boto3 installed (a fake module is injected)."""

import sys
import types
import unittest

import helpers  # noqa: F401


class FakeSTS:
    def __init__(self, log):
        self.log = log

    def assume_role(self, **kw):
        self.log.append(("assume_role", kw))
        return {"Credentials": {"AccessKeyId": "AK", "SecretAccessKey": "SK", "SessionToken": "TK"}}


class FakeSession:
    log: list = []

    def __init__(self, **kw):
        FakeSession.log.append(("session", kw))

    def client(self, name, region_name=None, config=None):
        FakeSession.log.append(("client", name, region_name))
        return FakeSTS(FakeSession.log)


class AwsSessionTests(unittest.TestCase):
    def setUp(self):
        FakeSession.log = []
        self._saved = sys.modules.get("boto3")
        sys.modules["boto3"] = types.SimpleNamespace(Session=FakeSession)

    def tearDown(self):
        if self._saved is None:
            sys.modules.pop("boto3", None)
        else:
            sys.modules["boto3"] = self._saved

    def test_profile_only(self):
        from finops_report.aws import make_session

        make_session(profile="payer-sso")
        self.assertEqual(FakeSession.log, [("session", {"profile_name": "payer-sso"})])

    def test_assume_existing_role_with_external_id(self):
        from finops_report.aws import make_session

        make_session(profile="base", role_arn="arn:aws:iam::111111111111:role/FinOpsRead", external_id="xyz")
        call = next(e for e in FakeSession.log if e[0] == "assume_role")[1]
        self.assertEqual(call["RoleArn"], "arn:aws:iam::111111111111:role/FinOpsRead")
        self.assertEqual(call["ExternalId"], "xyz")
        self.assertIn(("client", "sts", "us-east-1"), FakeSession.log)
        self.assertEqual(
            FakeSession.log[-1],
            ("session", {"aws_access_key_id": "AK", "aws_secret_access_key": "SK", "aws_session_token": "TK"}),
        )


if __name__ == "__main__":
    unittest.main()
