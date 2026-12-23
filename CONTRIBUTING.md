# Contributing

Issues and pull requests are welcome.

- **A bug:** open an issue with what you did, what happened and what you expected. Leave out account
  ids, resource names and costs.
- **A change:** for anything larger than a fix, open an issue first so we can agree on it. Keep this
  project small: it is a template, read and copied more than it is run. A feature that only some people
  need belongs in a recipe, a page in `recipes/` that says how to add it, and not in the code.
- **Before you send it,** run the checks at the end of the README. After a change in `web/src`, also run
  `npm --prefix web ci && npm --prefix web run build` and commit `web/static`.
- **Tests** never reach AWS, GitHub or a model. Sample data is made up.

We bring an accepted change in ourselves, with you as its author, so your pull request may be closed
rather than merged. By contributing you agree to license your work under Apache 2.0.

Found a security problem? See [SECURITY.md](SECURITY.md) instead.
