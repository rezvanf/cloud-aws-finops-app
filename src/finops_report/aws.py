"""boto3 session handling (imported lazily so offline runs and tests need no boto3)."""

from __future__ import annotations

import logging
from typing import Any

log = logging.getLogger(__name__)

# Cost Explorer and Organizations are global services served from us-east-1.
BILLING_REGION = "us-east-1"


def make_session(profile: str | None = None, role_arn: str | None = None, external_id: str | None = None) -> Any:
    import boto3  # noqa: PLC0415

    session = boto3.Session(profile_name=profile) if profile else boto3.Session()
    if not role_arn:
        return session
    params: dict[str, Any] = {"RoleArn": role_arn, "RoleSessionName": "finops-monthly-report", "DurationSeconds": 3600}
    if external_id:
        params["ExternalId"] = external_id
    creds = session.client("sts", region_name=BILLING_REGION).assume_role(**params)["Credentials"]
    log.info("assumed role", extra={"role_arn": role_arn})
    return boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )


def make_client(session: Any, service: str) -> Any:
    from botocore.config import Config  # noqa: PLC0415

    # Adaptive retries back off on ce/organizations throttling (TooManyRequestsException).
    cfg = Config(retries={"mode": "adaptive", "max_attempts": 10}, user_agent_extra="finops-monthly-report")
    return session.client(service, region_name=BILLING_REGION, config=cfg)
