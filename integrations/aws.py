"""Reads an AWS account from inside a sandbox that never holds the AWS key.

The sandbox gets a stand-in key. Every request leaves through Cayu's egress broker in this
process, which allows only the hosts below and signs with the real key. Locally the sandbox is a
Docker container; on Cayu Cloud it is one of Cloud's."""

from __future__ import annotations

import asyncio
import base64
import gzip
import io
import json
import logging
import os
import re
import tarfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import date
from functools import cache
from importlib.metadata import distribution, requires
from pathlib import Path
from typing import Any
from uuid import uuid4

from cayu.egress import (
    AWS_SANDBOX_ENVIRONMENT,
    AgentBrokerUpstreamTransport,
    CloudAgentBrokerEgressAdapter,
    HttpEgressPolicy,
    HttpxUpstream,
    VirtualCredentialSpec,
    VirtualEgressEnvironmentFactory,
    aws_endpoint_hosts,
)
from cayu.egress.cloud_agent_broker_adapter import CLOUD_AGENT_BROKER_CA_PATH
from cayu.egress.docker_adapter import GUEST_CA_PATH, DockerEgressAdapter
from cayu.environments import EnvironmentFactoryRequest
from cayu.runners import DockerWorkloadRestrictions
from cayu.runners.base import ExecCommand, Runner
from cayu.vaults import SecretRef, StaticVault

from aws import collect
from configuration.finops import ACCOUNT_NAME
from domain.account import Resource

logger = logging.getLogger(__name__)
AWS = Path(__file__).resolve().parents[1] / "aws"
REGIONAL = ("ec2", "rds", "cloudwatch", "compute-optimizer", "cloudtrail", "resourcegroupstaggingapi")
GLOBAL = ("ce", "sts")
LIBRARY = "/workspace/library"
PACKED = f"{LIBRARY}.b64"
UNPACK = (
    "import base64, io, tarfile; "
    f"tarfile.open(fileobj=io.BytesIO(base64.b64decode(open({PACKED!r}).read()))).extractall({LIBRARY!r}, filter='data')"
)
# Unpacking takes seconds; the read is bounded by its own deadline, plus the calls before it.
SETUP_SECONDS = 60
READ_SECONDS = 240


class AwsReadFailed(RuntimeError):
    """The account couldn't be read. The message is safe to show: it never holds a key."""


@dataclass(frozen=True)
class AwsSettings:
    regions: tuple[str, ...]
    role_arn: str | None = None
    external_id: str | None = None
    account_name: str = ""

    @classmethod
    def from_environment(cls) -> AwsSettings:
        regions = tuple(r.strip() for r in (os.environ.get("FINOPS_REGIONS") or "us-east-1").split(",") if r.strip())
        return cls(
            regions=regions,
            role_arn=os.environ.get("FINOPS_ROLE_ARN") or None,
            external_id=os.environ.get("FINOPS_EXTERNAL_ID") or None,
            account_name=ACCOUNT_NAME,
        )


def credentials(settings: AwsSettings) -> str:
    """The role's session if one is set, else this machine's own AWS login, in the form the broker
    signs with. The session carries our read-only policy, which can only narrow the role: with a
    role that may do more, this still only reads."""

    import boto3

    session = boto3.Session()
    if settings.role_arn:
        extra = {"ExternalId": settings.external_id} if settings.external_id else {}
        read_only = json.dumps(json.loads((AWS / "read-only-policy.json").read_text()), separators=(",", ":"))
        answer = session.client("sts", region_name=session.region_name or collect.BILLING_REGION).assume_role(
            RoleArn=settings.role_arn, RoleSessionName="finops", Policy=read_only, **extra
        )["Credentials"]  # fmt: skip
        key, secret, token = answer["AccessKeyId"], answer["SecretAccessKey"], answer["SessionToken"]
    else:
        login = session.get_credentials()
        if login is None:
            raise AwsReadFailed("No AWS login was found. Set FINOPS_ROLE_ARN or sign in with the AWS CLI.")
        frozen = login.get_frozen_credentials()
        key, secret, token = frozen.access_key, frozen.secret_key, frozen.token
    return json.dumps({"access_key_id": key, "secret_access_key": secret, **({"session_token": token} if token else {})})


@dataclass(frozen=True)
class Host:
    """Where the sandbox runs, and what differs there."""

    adapter: Any
    image: str
    # The certificate the sandbox trusts the broker by.
    ca_path: str
    upstream: HttpxUpstream | None = None


def sandbox_host() -> Host:
    if os.environ.get("CAYU_CLOUD_APPLICATION_ID"):
        upstream = HttpxUpstream(transport=AgentBrokerUpstreamTransport())
        return Host(CloudAgentBrokerEgressAdapter(), "coding-python", CLOUD_AGENT_BROKER_CA_PATH, upstream)
    docker = DockerEgressAdapter(workload_restrictions=DockerWorkloadRestrictions())
    return Host(docker, "python:3.12-slim", GUEST_CA_PATH)


@cache
def _library() -> str:
    """This project's own boto3, packed for the sandbox with only the services it reads. Sending it
    in means the sandbox needs no package index, so a script has nowhere but AWS to send anything."""

    services = {*REGIONAL, *GLOBAL}
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w:gz") as archive:
        for name in _with_requirements("boto3", []):
            for file in distribution(name).files or ():
                service_data = file.parts[:2] == ("botocore", "data") and len(file.parts) > 3
                if ".." in file.parts or file.suffix == ".pyc" or (service_data and file.parts[2] not in services):
                    continue
                archive.add(str(file.locate()), arcname=str(file))
    return base64.b64encode(packed.getvalue()).decode()


def _with_requirements(name: str, found: list[str]) -> list[str]:
    if name not in found:
        found.append(name)
        for requirement in requires(name) or ():
            if "extra ==" not in requirement:
                _with_requirements(re.match(r"[\w.-]+", requirement)[0], found)
    return found


async def _send_library(runner: Runner) -> None:
    library = _library()
    # A sandbox may take only so much input for one command (1 MiB on Cayu Cloud), so it goes in pieces.
    most = runner.max_exec_stdin_bytes or len(library)
    pieces = [library[start : start + most] for start in range(0, len(library), most)]
    steps = [(ExecCommand.bash(f"cat >> {PACKED}"), piece) for piece in pieces]
    for command, stdin in [*steps, (ExecCommand.process("python3", "-c", UNPACK), None)]:
        done = await runner.exec(command, stdin=stdin, timeout_s=SETUP_SECONDS)
        if done.exit_code:
            raise AwsReadFailed(f"The sandbox couldn't get boto3: {done.stderr[-400:]}")


@asynccontextmanager
async def aws_sandbox(settings: AwsSettings, host: Host) -> AsyncIterator[Any]:
    """A sandbox with boto3 that can reach this account's AWS endpoints and nothing else."""

    hosts = sorted({*aws_endpoint_hosts(REGIONAL, settings.regions), *aws_endpoint_hosts(GLOBAL, ["us-east-1"])})
    factory = VirtualEgressEnvironmentFactory(
        resolver=StaticVault({"aws": credentials(settings)}),
        policies={
            # AWS's older APIs read with POST, so the method says nothing: the role is what keeps this read-only.
            "aws": HttpEgressPolicy(name="aws", allowed_hosts=hosts, allowed_path_prefixes=[("GET", "/"), ("POST", "/")]),
        },
        credentials=[
            VirtualCredentialSpec(
                env_name="AWS_ACCESS_KEY_ID", secret=SecretRef(name="aws"), destinations=hosts,
                policy_name="aws", credential_kind="aws_sigv4",
            )
        ],
        environment={**AWS_SANDBOX_ENVIRONMENT, "AWS_DEFAULT_REGION": settings.regions[0]},
        adapter=host.adapter,
        image=host.image,
        upstream=host.upstream,
    )  # fmt: skip
    names = {"session_id": f"aws-{uuid4().hex}", "agent_name": "finops", "environment_name": "aws"}
    environment = (await factory.create(EnvironmentFactoryRequest(**names))).environment
    runner, binding = environment.runner, environment.binding
    bound = await binding.bind(None, runner, **names)
    try:
        await _send_library(runner)
        yield runner
    finally:
        await binding.finalize(bound, outcome="completed")


async def read_account(settings: AwsSettings, checked_on: date) -> dict[str, Any]:
    """Everything `domain/account.py` needs, read from the real account as of `checked_on`: a check that
    runs late still judges the day it was meant for."""

    host = sandbox_host()
    async with aws_sandbox(settings, host) as runner:
        done = await runner.exec(
            ExecCommand.process("python3", "-"),
            stdin=(AWS / "collect.py").read_text(encoding="utf-8"),
            env={
                "AWS_CA_BUNDLE": host.ca_path,
                "PYTHONPATH": LIBRARY,
                "FINOPS_CHECKED_ON": checked_on.isoformat(),
                "FINOPS_REGIONS": ",".join(settings.regions),
                "FINOPS_ACCOUNT_NAME": settings.account_name,
                # Leave a minute for what comes after the events' own deadline.
                "FINOPS_SECONDS": str(READ_SECONDS - 60),
            },
            timeout_s=READ_SECONDS,
            # A big account's answer is long, and it is our own script's.
            output_limit_bytes=None,
        )
    if done.exit_code:
        # The last line says what AWS answered; the lines above it are where in boto3 it happened.
        said = done.stderr.strip().splitlines()[-1:] or [f"the read ended with code {done.exit_code}"]
        raise AwsReadFailed(f"The account couldn't be read: {said[0][-600:]}")
    if done.stdout_truncated:
        raise AwsReadFailed("The account's answer was cut short by the sandbox, so nothing in it was used.")
    return json.loads(gzip.decompress(base64.b64decode(done.stdout)))


async def tags_now(settings: AwsSettings, resources: tuple[Resource, ...]) -> tuple[Resource, ...]:
    """The same resources with their tags of this moment, None where they can't be read. These few fixed
    calls are our own and only read, so they need no sandbox, which would keep the approver waiting."""

    def read() -> tuple[Resource, ...]:
        import boto3

        key = json.loads(credentials(settings))
        aws = boto3.Session(key["access_key_id"], key["secret_access_key"], key.get("session_token"))
        account = aws.client("sts", region_name=collect.BILLING_REGION).get_caller_identity()["Account"]
        # Another account may be connected by now, and it would answer that it knows no tags.
        return tuple(
            replace(r, tags=collect.tags_now(aws, r.what, r.region, r.name, r.arn) if account in r.arn.split(":") else None)
            for r in resources
        )

    try:
        return await asyncio.to_thread(read)
    except Exception as error:
        logger.warning("The tags couldn't be read: %s", type(error).__name__)
        return tuple(replace(resource, tags=None) for resource in resources)


async def run_script(settings: AwsSettings, script: str) -> tuple[bool, str]:
    """Run a script the model wrote. Whether it worked, and what it printed.

    Only with a role: a person's own login may be allowed to change things, and nothing
    but the role's session limits what a script can do."""

    if not settings.role_arn:
        raise AwsReadFailed("Scripts need the read-only role. Set FINOPS_ROLE_ARN.")
    host = sandbox_host()
    async with aws_sandbox(settings, host) as runner:
        done = await runner.exec(
            ExecCommand.process("python3", "-"), stdin=script, env={"AWS_CA_BUNDLE": host.ca_path, "PYTHONPATH": LIBRARY}, timeout_s=READ_SECONDS
        )
    if done.stdout_truncated:
        return False, "The output was too long and was cut. Print less: ask AWS for less, or add it up in the script."
    return not done.exit_code, done.stdout if not done.exit_code else f"{done.stdout}\n{done.stderr}".strip()
