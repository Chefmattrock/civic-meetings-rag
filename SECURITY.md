# Security policy

## Reporting a vulnerability

Please report a vulnerability privately, not in a public issue.

Use GitHub's private vulnerability reporting: open this repository's **Security** tab and choose **Report a vulnerability**. Include what you found, the steps to reproduce it, and the version (the commit hash or release you tested).

You can expect an acknowledgement within a week. This is a small project maintained by one person, so a fix may take longer; the reply will say what to expect.

## What is in scope

This repository is software that you run yourself. A report is in scope when it shows a flaw in the code or the default configuration shipped here, for example:

- a request that reaches data or an action it should not (the admin API, another visitor's chats, the request-access email),
- a default that is unsafe on a fresh install,
- a secret or personal detail committed to the repository.

It is out of scope when it concerns a deployment someone else runs, or a setting an operator chose against the advice in [`docs/operating-safely.md`](docs/operating-safely.md).

## Supported versions

This repository is a published snapshot with one commit per release. Only the latest release is supported; a fix lands as a new release.

## If you run an instance

Read [`docs/operating-safely.md`](docs/operating-safely.md) first. In particular, `QUERY_LIMIT` is counted per browser ID and is not a spend cap: set a hard spending limit with your LLM provider.
