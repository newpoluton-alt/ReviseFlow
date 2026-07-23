# Security policy

## Supported versions

ReviseFlow is currently an early-stage reference project. Security fixes are
made on the latest commit of the `main` branch; no released version is yet
eligible for long-term support.

## Reporting a vulnerability

Please do not open a public issue for a suspected vulnerability or include
private dataset contents, access tokens, credentials, or exploit details in
public channels.

Use GitHub's **Report a vulnerability** private advisory flow for this
repository. Include:

- the affected revision and component;
- a concise impact assessment;
- reproducible steps or a proof of concept using synthetic data;
- any known workarounds;
- a safe way to contact you for follow-up.

If private vulnerability reporting has not been enabled by the repository
owner, contact the owner through the private address listed on their GitHub
profile and ask for a secure reporting channel. Do not send sensitive details
until that channel is confirmed.

You should receive an acknowledgement within five business days. Timelines for
validation, remediation, and coordinated disclosure depend on severity and
whether upstream dependencies are involved.

## Scope notes

The repository uses local development credentials in `.env.example`; they are
not production secrets. The project is not currently presented as compliant
with any regulatory framework. Review [the threat model](docs/threat-model.md)
before deploying it with non-public data.
