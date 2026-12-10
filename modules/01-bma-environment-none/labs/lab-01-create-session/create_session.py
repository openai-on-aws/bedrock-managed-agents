"""Lab 01 — Create an agent, then a BMA session from it, and stream the first reply.

This is the "hello world" of Amazon Bedrock Managed Agents for OpenAI. It
introduces the two things you always work with, in order:

  * an AGENT: the saved configuration (model, instructions, role). You create it
    once with ``POST /openai/v1/agents`` (``client.beta.agents.create``) and it
    gets an ``agent_id``.
  * a SESSION: one durable conversation that runs the agent. You create it with
    the ``agent_id`` and no repeated configuration.

It does the smallest useful thing end to end:

  1. build the client (SigV4-signed, no OpenAI API key),
  2. create the agent (model + instructions + the session role it runs as),
  3. create a session from the agent with NO execution environment
     (``environment={"type": "none"}``) and submit the first prompt as that
     session's first turn, and
  4. stream the lifecycle events until the turn finishes, printing the
     agent's text output.

It never deletes the agent or the session — it prints their ids so later labs
(interpret results, continue the session, list, delete) can reuse them. Use
``--agent-id`` to start another session from the same agent, and
``--delete-agent`` to remove an agent when you are done.

Run it (from the module root, with the venv active):

    python labs/lab-01-create-session/create_session.py "What is the capital of France?"

Docs:
  https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai.html
  https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai-saved-agents.html
  https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai-sessions.html
"""

import argparse
import os
import sys

# --- Import the shared module helpers ------------------------------------
# Each lab lives two directories below the module root:
#   modules/01-bma-environment-none/labs/lab-01-create-session/create_session.py
#   module root ----------------------^
# bma_common.py sits at that module root. Insert it on sys.path so
# `import bma_common` works no matter which directory you run the script
# from. os.path.dirname three times walks up from this file to the module root.
MODULE_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, MODULE_ROOT)

import bma_common  # noqa: E402 — must come after the sys.path shim above
from openai import NotFoundError  # noqa: E402 — 404 from the API
# The model, system instructions, failure-event set, and the event-draining
# loop are shared across the Module 1 labs and live in bma_common.py:
#   bma_common.DEFAULT_MODEL         — default inference model
#   bma_common.DEFAULT_INSTRUCTIONS  — the "concise assistant" instructions
#   bma_common.drain_turn(client, session_id)  — stream a turn to completion
# This lab just uses them so the create-agent and create-session flow below
# stays the focus.

DEFAULT_AGENT_NAME = "bma-lab-agent"


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Create a BMA agent, then an environment=none session from its "
            "agent_id, and stream the session's first reply."
        )
    )
    parser.add_argument(
        "prompt",
        metavar="PROMPT",
        nargs="?",
        help=(
            "The first user prompt, submitted as the session's first turn "
            "(required unless you use --delete-agent)."
        ),
    )
    parser.add_argument(
        "--agent-id",
        default=None,
        help=(
            "Reuse an existing agent instead of creating a new one. "
            "--name, --model and --instructions are ignored."
        ),
    )
    parser.add_argument(
        "--delete-agent",
        metavar="AGENT_ID",
        default=None,
        help="Delete this agent and exit (no session is created).",
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_AGENT_NAME,
        help=f"Name for the new agent (default: {DEFAULT_AGENT_NAME}).",
    )
    parser.add_argument(
        "--model",
        default=bma_common.DEFAULT_MODEL,
        help=f"Model id for the new agent (default: {bma_common.DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--instructions",
        default=bma_common.DEFAULT_INSTRUCTIONS,
        help="System instructions for the new agent.",
    )
    bma_common.add_connection_args(parser)
    bma_common.add_role_arn_arg(parser)
    args = parser.parse_args(argv)
    if not args.delete_agent and not args.prompt:
        parser.error("PROMPT is required (unless you use --delete-agent).")
    return args


def main(argv=None) -> int:
    args = parse_args(argv)

    # make_client wires the OpenAI SDK to the regional bedrock
    # endpoint and signs with your AWS credentials — no OpenAI API key.
    client = bma_common.make_client(args.region, args.aws_profile)

    # --delete-agent: an agent is never deleted automatically. Deleting it does
    # not affect sessions already created from it (they copied its
    # configuration and role when they were created).
    if args.delete_agent:
        deleted = client.beta.agents.delete(args.delete_agent)
        print(f"Deleted agent: {deleted.id}")
        return 0

    agent_id = args.agent_id
    if agent_id is None:
        # The IAM role BMA assumes to run inference. resolve_role_arn uses
        # --role-arn / $BMA_INFERENCE_ROLE_ARN if set, else builds the default
        # role name in your own account id (via STS get-caller-identity). The
        # agent stores it, so sessions started from this agent need no role_arn.
        role_arn = bma_common.resolve_role_arn(args.role_arn, args.aws_profile)

        # STEP 1 — create the agent: which model to use and how it should behave.
        #   model, instructions, name    -> the agent's saved configuration.
        #   extra_body {"role_arn": ...} -> the typed SDK does not expose
        #                                   role_arn yet, but the BMA preview
        #                                   API accepts it as a top-level body
        #                                   field; extra_body merges it into
        #                                   the request.
        agent = client.beta.agents.create(
            name=args.name,
            model=args.model,
            instructions=args.instructions,
            extra_body={"role_arn": role_arn},
        )
        agent_id = agent.id
        print(f"Created agent: {agent_id}")
    else:
        print(f"Reusing agent: {agent_id}", file=sys.stderr)

    # STEP 2 — create the session AND start its first turn, naming the agent.
    #   agent_id                     -> start from the saved agent. The session
    #                                   copies the agent's model, instructions
    #                                   and role when it is created, so there is
    #                                   no agent object and no role_arn here.
    #   environment {"type": "none"} -> no sandbox; the agent reasons and
    #                                   produces text but runs no code/tools.
    #   input [...]                  -> the first user message, as content
    #                                   parts of type "input_text".
    #   stream=False                 -> create() returns the session object;
    #                                   we stream the turn's events separately
    #                                   below via events.stream().
    try:
        sess = client.beta.agents.sessions.create(
            agent_id=agent_id,
            environment={"type": "none"},
            input=[
                {
                    "role": "user",
                    "content": [{"type": "input_text", "text": args.prompt}],
                }
            ],
            stream=False,
        )
    except NotFoundError:
        # Agents are REGION-SCOPED (and tied to the account/profile that made
        # them). A 404 here almost always means --region / --aws-profile differ
        # from the run that created the agent, or the agent was deleted.
        print(
            f"No agent {agent_id!r} was found in Region {args.region}.\n"
            "Agents are Region-scoped: pass the same --region (and --aws-profile) "
            "you used when you created it, or check the id from the "
            "'Created agent:' line. If you deleted it, run without --agent-id to "
            "create a new one.",
            file=sys.stderr,
        )
        return 1
    session_id = sess.id

    # The session id is the handle for everything else: continue it, list its
    # items, or delete it. Print it to stdout so it is easy to capture.
    print(f"Created session: {session_id}")
    print(f"--- prompt: {args.prompt!r}", file=sys.stderr)

    # Drain the first turn that create() already started.
    bma_common.drain_turn(client, session_id)

    # Reproduce the connection flags so the printed follow-up commands target
    # the SAME Region/profile — sessions and agents are region-scoped, and a
    # mismatched Region yields a confusing 404 on inspect/delete.
    conn = bma_common.connection_flags(args)
    print(
        f"\nAgent kept: {agent_id}\n"
        f"Session kept open: {session_id}\n"
        "  * another session, same agent: python labs/lab-01-create-session/"
        f'create_session.py{conn} --agent-id {agent_id} "<prompt>"\n'
        "  * inspect its items:  python labs/lab-02-interpret-results/"
        f"interpret_results.py{conn} --session-id {session_id}\n"
        "  * delete the session: python labs/lab-05-delete-session/"
        f"delete_session.py{conn} {session_id}\n"
        "  * delete the agent:   python labs/lab-01-create-session/"
        f"create_session.py{conn} --delete-agent {agent_id}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
