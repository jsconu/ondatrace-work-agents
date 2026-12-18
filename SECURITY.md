# Security

## Reporting a problem

Please report a vulnerability through GitHub's private vulnerability reporting for this repository (the Security tab, then "Report a vulnerability"). Don't open a public issue for it.

## What counts

The most serious failures for this project are:

- An unauthorized identity getting restricted content, including through counts, caches, search or notifications.
- An unapproved write to an external system.
- Private evidence leaking into a shared summary or link.
- Imported content being treated as an instruction.

A failing permission test is a security issue, not just a test failure.

## Rules for contributors

- Use synthetic fixtures only. Never include real customer, employee or ticket data in an issue, pull request or example.
- Add a permission failure test with any change to access rules. The excluded viewer in `examples/acme` must keep seeing nothing.
- The first release uses shared folders only where everyone with access may read everything in them. This project does not claim fine-grained access or reliable deletion of downloaded copies from a shared folder.

## Scope today

This repository holds fixtures, contracts, a downloadable single-user skill and tests. It runs no service. `core/access.py` and `core/service.py` model the expected behavior so it can be tested; neither is a security boundary. In the team pilot, the organization's storage permissions do the real access control.
