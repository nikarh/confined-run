# Releasing

## How a release happens

1. Run the **Create a release PR** workflow (Actions → Create a release PR → patch / minor / major). It bumps the
   version in `VERSION` (`scripts/bump-version.sh`), regenerates `CHANGELOG.md` with git-cliff from the conventional
   commits, and opens a pull request titled `Release vX.Y.Z` with the release notes as its body.
2. Review and merge it. The **Release** workflow tags the merge commit and creates the GitHub release with the notes.
3. The **Publish** workflow makes the source archive with `scripts/source-archive.sh` (`git archive`, everything under
   `confined-run/`, reproducible), checks that the tag matches `VERSION`, builds, tests and installs what is in it,
   signs a GitHub attestation of its provenance, writes `SHA256SUMS` and its GPG signature, and uploads them to the
   release.

Every push to `main` also updates the `latest` pre-release (the **Latest** workflow): the tag moves to the new commit,
the notes list the unreleased changes, and Publish uploads the same files, signed the same way, with `VERSION` in the
archive marked as a build of main (`0.1.1-dev.205+abc1234`: the commits up to it, so it grows with every push, and the
commit), which `confined-run --version` prints. The pre-release is never marked as GitHub's latest release, so
`releases/latest` keeps pointing at the newest `vX.Y.Z`.

Asset names never change, so `https://github.com/nikarh/confined-run/releases/latest/download/<name>` always points
at the newest file:

| Asset | Contents |
| --- | --- |
| `confined-run.tar.gz` | The source: `make`, `make check`, `make install` (see the README) |
| `SHA256SUMS`, `SHA256SUMS.asc` | The archive's checksum and its detached GPG signature |

The Arch Linux package in [arch-repo](https://github.com/nikarh/arch-repo) builds from a release's
`confined-run.tar.gz`, at `https://github.com/nikarh/confined-run/releases/download/vX.Y.Z/confined-run.tar.gz`.

Dependabot's pull requests are merged by the **Auto-merge** workflow once every required check is green.

## Checks

The required checks of the `main` ruleset are the CI jobs `build, lint, tests` (in an Arch Linux container: the man
pages, ruff, the unit tests, the example profiles parsed by AppArmor 5.0's parser, shellcheck, the pinned and allowed
actions, an install into a folder) and `tests on Python 3.11`, and `dependency review`. The CI job
`integration (VM)` runs `tests/vm/run.sh` with KVM; it is not required.

## One-time setup

### Release bot and the `release` environment

The release workflows act as a GitHub App (`nikarh-release-bot`), like the other nikarh repositories: the app needs
*Contents* and *Pull requests* read & write, and to be installed on the repository. The `release` environment
(Settings → Environments) only allows the `main` and `release` branches and `v*` tags, and holds these secrets:

| Secret | Value |
| --- | --- |
| `APP_CLIENT_ID` | The app's client ID (`Iv…`, on the app's settings page) |
| `APP_PRIVATE_KEY` | A private key of the app (PEM) |
| `GPG_PRIVATE_KEY` | ASCII armored private key that signs `SHA256SUMS` |
| `GPG_PASSPHRASE` | Its passphrase |

```sh
gh secret set APP_CLIENT_ID --env release --repo nikarh/confined-run --body <client id>
gh secret set APP_PRIVATE_KEY --env release --repo nikarh/confined-run < release-bot.private-key.pem
```

### GPG signing key

"confined-run releases" (`<FINGERPRINT>`, ed25519, until `<EXPIRY>`) is in the maintainer's GPG keyring, its
passphrase in the desktop keyring (`secret-tool lookup service confined-run-release-gpg`). The public key is
[`signing-key.asc`](signing-key.asc). To set the secrets again:

```sh
secret-tool lookup service confined-run-release-gpg | gh secret set GPG_PASSPHRASE --env release --repo nikarh/confined-run
secret-tool lookup service confined-run-release-gpg \
  | gpg --batch --pinentry-mode loopback --passphrase-fd 0 --armor \
    --export-secret-keys <FINGERPRINT> \
  | gh secret set GPG_PRIVATE_KEY --env release --repo nikarh/confined-run
```
