# Security policy

Hello_World is a research project: a set of method files, hand-kept event
logs, archived public data and a few Python scripts that score them. There is
no hosted service, no user accounts and no released package, so there are no
versions to support. Only the current `main` branch is maintained.

## Reporting a problem

If you find something that should not be here, such as a credential, personal
information, or data whose licence does not allow it to be republished,
please open a private report through GitHub's **Security** tab
("Report a vulnerability") rather than a public issue. Expect a first reply
within two weeks.

Every push is checked by `tools/check_publishable.py` and a gitleaks secret
scan; see `.github/workflows/ci.yml`.
