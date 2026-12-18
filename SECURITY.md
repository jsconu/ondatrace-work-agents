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

This repository holds fixtures, contracts and tests. It runs no service. The access model in `core/access.py` is a reference for expected behavior, not a security boundary.
