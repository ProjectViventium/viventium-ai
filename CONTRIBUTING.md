# Contributing

Welcome, and thank you for helping. Viventium AI is built in the open, and every bug report, idea, fix and question
makes it better for everyone who uses it. You do not need to know the whole project to start.

## A good first task

- Issues marked [good first issue](https://github.com/ProjectViventium/viventium-ai/labels/good%20first%20issue) are
  small, clear and ready to pick up. Say in the issue that you are taking it.
- Words people read: a sentence in the app, the README or the [install guide](docs/install.md) that is unclear or
  wrong. Plain words and short sentences.
- A bug you met yourself: a short way to see it again is already a big help, even without a fix.
- Questions, and what you made with it: [Discussions](https://github.com/ProjectViventium/viventium-ai/discussions).

## Before you start

- A bug or an idea: [open an issue](https://github.com/ProjectViventium/viventium-ai/issues/new/choose).
- A security problem: never in public; see [SECURITY.md](SECURITY.md).
- A larger change: open an issue first, so we can agree on the shape before you write it.

## Run it from source

Follow [Install from source](README.md#install). `./vx up` gets the Mac ready and starts Viventium AI;
`./vx status` shows what runs and from which revision.

## Check your change

The public source does not carry the test suite, so check your change by running it:

- Any change: `./vx up`, then use the part you changed. `./vx status` shows what runs.
- A change to the pages, in `call/ui`:

```bash
pnpm exec tsc --noEmit && pnpm lint && pnpm build
```

Say in the pull request what you ran and what you saw.

## Keep it private

Use made-up data in issues, tests, logs and screenshots. Never include keys, tokens, signed links, personal
information, conversation history or files from your Life folder.

## Licence

By contributing you agree that your contribution is released under this repository's [licence](LICENSE).

## Conduct

Everyone here follows the [code of conduct](CODE_OF_CONDUCT.md).
