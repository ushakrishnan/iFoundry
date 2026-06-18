# Product Overview FAQ

## What is iFoundry?
iFoundry is a multi-agent application that uses Microsoft Foundry-hosted models through Agent Framework.

## What does the writer-reviewer workflow do?
It creates a first draft, reviews the draft for clarity and tone, and outputs a refined final version.

## Why is governance enabled?
Governance policy gates sensitive actions such as sending email and destructive operations.

## Where is the governance policy configured?
The app reads policy from the environment variable `GOVERNANCE_POLICY_PATH`.
