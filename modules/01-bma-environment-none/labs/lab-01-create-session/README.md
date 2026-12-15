# Lab 01 — Create an agent and a session

**What you learn:** the two things every BMA workflow starts with. You create an
**agent** (the saved configuration), then a **session** that runs it, submit the
first prompt, and stream the agent's reply.

## Concept

### 1. The agent

An **agent** is the saved configuration of how the assistant behaves. You create
it once with the `/agents` API and get back an `agent_id`:

- **`model`** — required. An inference profile ID, such as
  `global.openai.gpt-5.6-luna`.
- **`instructions`**, **`name`**, `tools`, and model settings — optional.
- **`role_arn`** — the IAM role BMA assumes to run inference for sessions that do
  not name their own. The typed SDK does not expose this field yet, so it is
  passed through `extra_body`.

### 2. The session

A **session** is the durable, server-side container for one conversation with an
agent. You create it once, then submit **turns** (one user prompt + the agent's
response) against it. BMA keeps the full history on the server, so later turns —
even from a different terminal — see everything that came before.

Creating a session from an agent needs only:

- **`agent_id`** — the agent from step 1. The session copies the agent's model,
  instructions and role when it is created, so you send no `agent` object and no
  `role_arn`.
- **`environment`** — `{"type": "none"}` for this module: no sandbox is
  provisioned, so the agent reasons and produces text output but cannot run code
  or local tools. That is the simplest setup and the right place to start.

The first prompt goes in `input` as a list of messages, each with `content` parts
of type `input_text`.

Two things are worth knowing about saved agents:

- A session **copies** the agent's configuration when it is created. Updating or
  deleting the agent later does not change sessions that already exist.
- You can also describe an agent **inline** by sending an `agent` object (and a
  `role_arn`) in the session call, with no saved agent. Labs 03 and 06 do that.
  See the
  [saved agents guide](https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai-saved-agents.html)
  for overriding a saved agent for one session.

## What you'll run

`create_session.py` builds the client, resolves the role ARN, creates the agent
with `agents.create(...)`, calls `sessions.create(agent_id=...)`, and then
**drains the turn** — opens the event stream and reads lifecycle events until the
turn completes:

- prints the final text on `agent.session.turn.output_text.done`,
- stops on `agent.session.turn.completed` / `agent.session.completed`,
- raises on any failure event (`turn.failed`, `turn.cancelled`,
  `session.failed`, `environment.failed`, `error`).

## The command

Before your first run, complete the one-time
[prerequisites](../../00-prerequisites.md) (create the venv and configure your
AWS profile). As the recommended first check, run the read-only preflight from
the module root to confirm your Python/SDK, AWS identity, Region, session role,
and IAM config are in place:

```bash
python preflight.py
```

It reports each check as CONFIRMED / UNVERIFIED / FAILED; fix anything FAILED
(using the printed next action) before running the lab. See
[Verify you're ready](../../00-prerequisites.md#6-verify-youre-ready) for
details.

Then, in each new terminal, from the module root
(`modules/01-bma-environment-none`), activate the venv and make sure your AWS
profile is set (`export AWS_PROFILE=<your-aws-profile>` or pass `--aws-profile`):

```bash
python labs/lab-01-create-session/create_session.py "What is the capital of France?"
```

Override the agent's name, model, instructions, Region, profile, or role as
needed:

```bash
python labs/lab-01-create-session/create_session.py \
    --name my-terse-agent \
    --model global.openai.gpt-5.6-luna \
    --instructions "You are a terse assistant." \
    --region us-west-2 \
    --aws-profile <your-aws-profile> \
    "Explain SigV4 in one sentence."
```

Start another session from the agent you already created, without creating a new
one. Replace `agent_abc123` with the real agent id from the `Created agent:` line
of your first run's output:

```bash
python labs/lab-01-create-session/create_session.py --agent-id agent_abc123 "Name three rivers."
```

Pass `--help` for the full flag list.

> **Note:** a non-default `--model` only works if the session role's inference
> policy allows that model (see
> [prerequisites](../../00-prerequisites.md#2-configure-aws-credentials-and-a-region));
> otherwise inference is denied.

## Expected output

The new ids print to stdout; progress and the final turn event print to stderr.
You will see something like:

```text
Created agent: agent_abc123
Created session: sess_abc123
--- prompt: 'What is the capital of France?'
{
  "type": "agent.session.turn.output_text.done",
  "text": "The capital of France is Paris."
}

Agent kept: agent_abc123
Session kept open: sess_abc123
  * another session, same agent: python labs/lab-01-create-session/create_session.py --agent-id agent_abc123 "<prompt>"
  * inspect its items:  python labs/lab-02-interpret-results/interpret_results.py --session-id sess_abc123
  * delete the session: python labs/lab-05-delete-session/delete_session.py sess_abc123
  * delete the agent:   python labs/lab-01-create-session/create_session.py --delete-agent agent_abc123
```

The ids above are illustrative; yours will differ. Copy the `sess_...` id — the
next labs reuse it.

## What to notice

- **Two calls, two jobs.** `agents.create(...)` saves the configuration and
  returns an `agent_id`; `sessions.create(agent_id=...)` runs a conversation. The
  session call has no `agent={...}` and no `role_arn`.
- **The role lives on the agent.** You pass the role once, when you create the
  agent, so a session from an agent needs no `iam:PassRole` of its own. Who may
  run as the agent's role is decided by `bedrock:CreateOpenAISession` on the
  agent's ARN.
- **`stream=False` on `create()`** returns the session object immediately; the
  turn's events are streamed separately with `events.stream()`. The create call
  still *starts* the first turn — that is why there is a turn to drain.
- **Agents are Region-scoped.** Use the same `--region` (and `--aws-profile`)
  that created the agent, or `--agent-id` returns a 404 "no agent found".
- **Nothing is deleted for you.** The agent and the session both stay until you
  delete them.

## Cleanup

When you are done, delete the session with
[Lab 05](../lab-05-delete-session/README.md), then delete the agent. Deleting an
agent is final, and it does not affect sessions that were already created from
it. Replace `sess_abc123` and `agent_abc123` with your real ids from the output:

```bash
python labs/lab-05-delete-session/delete_session.py sess_abc123
python labs/lab-01-create-session/create_session.py --delete-agent agent_abc123
```

## Next

Continue to [Lab 02 — Interpret results](../lab-02-interpret-results/README.md)
to read what the agent actually produced.
