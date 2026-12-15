"""Shared helpers for the Module 1 BMA labs (environment=none).

Every lab script in this module imports this file to build its client and
resolve the IAM session role the same way, so the labs stay small and
consistent. It centralizes:

  * the Regions BMA supports during preview and the defaults we use,
  * the common CLI flags (``--region`` / ``--aws-profile`` / ``--role-arn``),
  * ``make_client`` — construct the OpenAI SDK client wired to BMA, and
  * ``resolve_role_arn`` — figure out which session role ARN to pass to BMA.

BMA (Amazon Bedrock Managed Agents for OpenAI) is in **public preview**: APIs, default models, and
Region availability can change. See the docs:

  https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai.html
  https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai-sessions.html
"""

from __future__ import annotations

import argparse
import os
import sys
from typing import TYPE_CHECKING

# boto3 and openai are imported lazily, inside the functions that need them,
# so importing this module (and preflight.py, --help, and the missing-
# dependency diagnostic) works even before the SDKs are installed.
if TYPE_CHECKING:
    from openai import OpenAI

# Regions where BMA is available during preview. We expose these as the
# allowed choices for --region so a typo fails fast instead of hitting an
# endpoint that does not exist.
SUPPORTED_REGIONS = ("us-east-1", "us-west-2", "us-east-2")

# Region used when --region is not given.
DEFAULT_REGION = "us-east-1"

# BMA endpoint on the Amazon Bedrock service. SigV4, service "bedrock".
BMA_BASE_URL = "https://bedrock.{region}.amazonaws.com/openai/v1"

# Default model BMA uses for inference. On the bedrock endpoint a model is named
# by its inference profile ID (geography prefix + model id): us.openai.gpt-5.4
# (US Regions only) or global.openai.gpt-5.4 (any commercial Region). A
# foundation model ID such as openai.gpt-5.4 is refused with a 400. BMA is in
# public preview, so which models are available depends on your Region and
# account; override with --model if this one is not enabled for you.
DEFAULT_MODEL = "global.openai.gpt-5.6-luna"

# A simple, general-purpose system instruction used by the labs that just
# need the agent to answer. Labs that demonstrate a specific behavior
# (e.g. the shared to-do list in Lab 03, the Gateway agent in Lab 06) define
# their own instructions locally instead.
DEFAULT_INSTRUCTIONS = (
    "You are a concise assistant. Answer the user's questions directly and "
    "accurately."
)

# Lifecycle events that mean the turn (or whole session) failed. When
# draining a turn we stop and raise on any of these instead of waiting
# forever for a completion that will never come.
FAILURE_EVENTS = {
    "agent.session.turn.failed",
    "agent.session.turn.cancelled",
    "agent.session.failed",
    "agent.session.environment.failed",
    "error",
}

# Default name of the IAM role that BMA assumes to do customer-authorized work
# (chiefly model inference). The calling identity must be allowed to
# iam:PassRole this role to BMA. The scripts/create_session_role.py helper
# creates a role with this name by default. Override at runtime with
# --role-arn or the BMA_INFERENCE_ROLE_ARN env var if yours differs.
DEFAULT_ROLE_NAME = "BedrockManagedAgentsPreviewInferenceServiceRole"


def add_connection_args(parser: argparse.ArgumentParser) -> None:
    """Add the AWS/BMA connection flags shared by every lab script."""
    parser.add_argument(
        "--region",
        default=DEFAULT_REGION,
        choices=SUPPORTED_REGIONS,
        help=f"AWS Region to call BMA in (default: {DEFAULT_REGION}).",
    )
    parser.add_argument(
        "--aws-profile",
        default=os.environ.get("AWS_PROFILE"),
        help=(
            "Named profile from ~/.aws/config|credentials to sign requests "
            "with (default: $AWS_PROFILE, or the AWS default credential chain "
            "if unset). Use this if your 'default' profile has stale or invalid "
            "credentials (e.g. an expired SSO session or rotated static keys), "
            "which otherwise shows up as a 401 AuthenticationError."
        ),
    )


def add_role_arn_arg(parser: argparse.ArgumentParser) -> None:
    """Add the --role-arn flag (only needed for session-creating calls)."""
    parser.add_argument(
        "--role-arn",
        default=os.environ.get("BMA_INFERENCE_ROLE_ARN"),
        help=(
            "ARN of the IAM session role BMA assumes for inference. Required "
            f"for this preview. Default: ${{BMA_INFERENCE_ROLE_ARN}}, or "
            f"'arn:aws:iam::<account-id>:role/{DEFAULT_ROLE_NAME}' using the "
            "calling identity's account id if neither is set."
        ),
    )


def connection_flags(args: argparse.Namespace) -> str:
    """Reconstruct the connection flags the user ran with, as a CLI suffix.

    Sessions are REGION-SCOPED: a follow-up command (continue, inspect, delete)
    must target the SAME Region (and profile) the session was created in, or
    the service returns a 404 "no managed agent session found" because it looks
    in the wrong Region. The lab scripts print follow-up commands, so they
    append this suffix to make those commands copy-paste correct.

    Returns e.g. " --region us-west-2 --aws-profile bma-test" (leading space),
    or "" when the defaults were used. Only non-default values are emitted:
    --region when it differs from DEFAULT_REGION, and --aws-profile when one
    was given (explicitly or via $AWS_PROFILE).
    """
    parts = []
    region = getattr(args, "region", None)
    if region and region != DEFAULT_REGION:
        parts.append(f"--region {region}")
    profile = getattr(args, "aws_profile", None)
    if profile:
        parts.append(f"--aws-profile {profile}")
    return (" " + " ".join(parts)) if parts else ""


def make_client(region: str, aws_profile: str | None) -> OpenAI:
    """Build an OpenAI client wired to the BMA ``bedrock`` endpoint.

    Requests go to ``https://bedrock.<region>.amazonaws.com/openai/v1`` and are
    SigV4-signed for the ``bedrock`` service with your AWS credentials -- there
    is no OpenAI API key. The credentials must be an IAM ROLE session: an IAM
    user, the account root, or a federated user is refused with 403. Passing
    ``profile`` pins which ~/.aws profile signs the request instead of relying
    on whatever the default credential chain resolves to (which can silently
    pick up a stale/expired "default" profile).

    ``endpoint="runtime"`` makes the SDK sign for the ``bedrock`` service (the
    SDK's ``mantle`` endpoint signs for ``bedrock-mantle``); ``base_url`` then
    points it at the BMA host instead of the ``bedrock-runtime`` one.
    """
    from openai import OpenAI  # noqa: E402 — lazy; see top of file
    from openai.providers import bedrock  # noqa: E402

    return OpenAI(
        provider=bedrock(
            region=region,
            endpoint="runtime",
            base_url=BMA_BASE_URL.format(region=region),
            profile=aws_profile,
        )
    )


def resolve_role_arn(explicit_role_arn: str | None, aws_profile: str | None) -> str:
    """Resolve the session role ARN BMA assumes for inference.

    Precedence: an explicit --role-arn / BMA_INFERENCE_ROLE_ARN wins; otherwise
    we build the default role name in the caller's own account id (looked up
    via STS get-caller-identity).
    """
    if explicit_role_arn:
        return explicit_role_arn

    import boto3  # noqa: E402 — lazy; see top of file

    session = boto3.Session(profile_name=aws_profile)
    account_id = session.client("sts").get_caller_identity()["Account"]
    role_arn = f"arn:aws:iam::{account_id}:role/{DEFAULT_ROLE_NAME}"
    print(
        f"No --role-arn given; defaulting to {role_arn} "
        "(override with --role-arn or BMA_INFERENCE_ROLE_ARN if this role "
        "does not exist or isn't the one you want BMA to assume).",
        file=sys.stderr,
    )
    return role_arn


def drain_turn(client: OpenAI, session_id: str, print_output: bool = True) -> None:
    """Stream the in-flight turn's events until it completes.

    A "turn" is one request/response cycle on a session. After a turn starts
    (by creating the session with an initial ``input``, or by submitting a
    message to the events endpoint), the agent emits a stream of events:
    reasoning, output-text deltas, the final output-text, and finally a
    turn-completed event. This opens the event stream and consumes it until
    the turn is done:

      * when ``print_output`` is True, print the final assistant text when we
        see ``...turn.output_text.done`` (its ``to_json()`` shows role,
        content, item id, etc.),
      * stop on ``...turn.completed`` / ``...session.completed``,
      * raise on any ``FAILURE_EVENTS`` so a failed turn is loud, not silent.

    Lab 02 passes ``print_output=False`` because it inspects the session's
    durable items afterward rather than echoing the streamed text.
    """
    with client.beta.agents.sessions.events.stream(session_id) as events:
        for event in events:
            if event.type in FAILURE_EVENTS:
                raise RuntimeError(f"Agent lifecycle failure: {event.type}")
            if print_output and event.type == "agent.session.turn.output_text.done":
                print(event.to_json())
            if event.type in {"agent.session.turn.completed", "agent.session.completed"}:
                break
