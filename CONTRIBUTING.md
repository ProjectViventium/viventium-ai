# Contributing

Thank you for helping. Bugs, ideas and code are all welcome.

## Before you start

- A bug or an idea: [open an issue](https://github.com/ProjectViventium/viventium-ai/issues/new/choose).
- A security problem: never in public; see [SECURITY.md](SECURITY.md).
- A larger change: open an issue first, so we can agree on the shape before you write it.

## Run it from source

Follow [Install from source](README.md#install-from-source). `./vx up` gets the Mac ready and starts Viventium;
`./vx status` shows what runs and from which revision.

## Tests

Run the tests your change touches, from the repository folder:

```bash
.venv/bin/python -B tests/<name>_test.py
```

```bash
node tests/<name>.mjs
```

For a change to the pages, in `call/ui`:

```bash
pnpm exec tsc --noEmit && pnpm lint && pnpm build
```

Say in the pull request which tests you ran and what they printed.

## Keep it private

Use made-up data in issues, tests, logs and screenshots. Never include keys, tokens, signed links, personal
information, conversation history or files from your Life folder.

## Licence

By contributing you agree that your contribution is released under this repository's [licence](LICENSE).

## Conduct

Everyone here follows the [code of conduct](CODE_OF_CONDUCT.md).
