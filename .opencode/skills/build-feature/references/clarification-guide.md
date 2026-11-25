# Clarification guide

Ask this whole round **once**, up front, with concrete options where possible.
Do not drip-feed. Omit questions the request has already answered, and say which
you skipped and why.

## Scope

- What exactly should exist when this is done, in one sentence?
- What is explicitly **out of scope**?
- Which project and module/file does this belong in?
- Is this new behavior, a change to existing behavior, or a fix?
- Does anything existing depend on what is changing?

## Surface

- How is it reached: CLI flag, subcommand, function, API endpoint, file output?
- What are the inputs, their types, and their valid ranges?
- What is the exact output shape, and is it machine-readable (`--json`) or human?
- Are there new config keys or environment variables?

## Data and environments

- Where does the data come from, and can it be unavailable?
- Which environment(s) must this work in: testnet, prod, both?
- Are fixtures or recorded samples available, or do they need creating?

## Behavior and failure

- What should happen on bad input, empty input, or a failed dependency?
- Is any behavior forbidden (e.g. substituting data, silent fallback)?
- Does it need to be idempotent or safe to re-run?

## Acceptance criteria

- Beyond the TDD baseline, what would make you say this is done?
- Any performance, compatibility, security, or documentation requirements?
- Is there a criterion that cannot be covered by an automated test, and if so how
  should it be verified?

## Sequencing

- Is there a hard deadline, or a subset that must land first?
- Should the spec be committed, or kept local until approved?
