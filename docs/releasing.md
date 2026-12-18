# Releasing

## How a release happens

1. Run the **Create a release PR** workflow (Actions → Create a release PR → patch / minor / major; `current` keeps the
   version, which the first release, v0.1.0, takes). It bumps the version in `VERSION` (`scripts/bump-version.sh`),
   regenerates `CHANGELOG.md` with git-cliff from the conventional commits, and opens a pull request titled `Release
   vX.Y.Z` with the release notes as its body.
2. Review and merge it. The **Release** workflow tags the merge commit and creates the GitHub release with the notes.
3. The **Publish** workflow makes the source archive with `scripts/source-archive.sh` (`git archive`, everything under
   `confined-run/`, reproducible), checks that the tag matches `VERSION`, builds, tests and installs what is in it,
   builds the Arch Linux package from it (`packaging/arch/PKGBUILD`, through `scripts/package.sh`, whose `check()` runs
   `make check`) and installs it, signs GitHub attestations of the provenance of both, writes `SHA256SUMS` and its GPG
   signature, and uploads them to the release.
4. Publish then adds the package to the `confined-run` pacman repositories (`scripts/pacman-repo.sh`), kept in
   pre-releases of their own: `pacman-x86_64` and `pacman-aarch64` for releases, `pacman-latest-x86_64` and
   `pacman-latest-aarch64` for builds of main. The package is for any architecture, so each of them gets it. Each holds
   the repository database (`confined-run.db`, `confined-run.files`) and the packages under versioned names
   (`confined-run-0.1.0-1-any.pkg.tar.zst`), each with its signature (`.sig`) by the release signing key, as are the
   database files. Older packages stay: every release, and the newest 100 builds of main. A version that is there
   already is never replaced, since pacman caches packages by name. The pre-releases are created on the first publish.
   Run by hand (Actions → Publish, with `repositories-only`), Publish adds a release's package to the repositories
   again without building it.

Every push to `main` also updates the `latest` pre-release (the **Latest** workflow): the tag moves to the new commit,
the notes list the unreleased changes, and Publish uploads the same files, signed the same way, with `VERSION` in the
archive marked as a build of main (`0.1.1-dev.205+abc1234`: the commits up to it, so it grows with every push, and the
commit), which `confined-run --version` prints. Its package takes that number as an Arch Linux version that is newer
than the release once it is out and older before it (`0.1.1.dev205.abc1234` or `0.1.1dev205.abc1234`), so pacman
upgrades from one build to the next and from the last build to the release. The pre-release is never marked as GitHub's
latest release, so `releases/latest` keeps pointing at the newest `vX.Y.Z`.

Asset names never change, so `https://github.com/nikarh/confined-run/releases/latest/download/<name>` always points
at the newest file:

| Asset | Contents |
| --- | --- |
| `confined-run.tar.gz` | The source: `make`, `make check`, `make install` (see the README) |
| `confined-run.pkg.tar.zst` | The Arch Linux package (`any`), built from the archive |
| `SHA256SUMS`, `SHA256SUMS.asc` | The checksums of both and their detached GPG signature |

The pacman repositories' pre-releases (`pacman-x86_64`, `pacman-aarch64`, `pacman-latest-x86_64`,
`pacman-latest-aarch64`) have `confined-run.db`, `confined-run.files`, the packages
`confined-run-<version>-1-any.pkg.tar.zst`, and a `.sig` of each.

Dependabot's pull requests are merged by the **Auto-merge** workflow once every required check is green.

## Checks

The required checks of the `main` ruleset are the CI jobs `build, lint, tests` (in an Arch Linux container: the man
pages, ruff, the unit tests, the example profiles parsed by AppArmor 5.0's parser, shellcheck, the pinned and allowed
actions, an install into a folder, the Arch Linux package built and installed) and `tests on Python 3.11`, and
`dependency review`. The CI job `integration (VM)` runs `tests/vm/run.sh` with KVM; it is not required.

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

"confined-run releases" (`EC129CD6B65C736865D6F16BE3D462A9706E1AAB`, ed25519, until `2029-12-17`) is in the maintainer's
GPG keyring, its passphrase in the desktop keyring (`secret-tool lookup service confined-run-release-gpg`). The public
key is [`signing-key.asc`](signing-key.asc). To set the secrets again:

```sh
secret-tool lookup service confined-run-release-gpg | gh secret set GPG_PASSPHRASE --env release --repo nikarh/confined-run
secret-tool lookup service confined-run-release-gpg \
  | gpg --batch --pinentry-mode loopback --passphrase-fd 0 --armor \
    --export-secret-keys EC129CD6B65C736865D6F16BE3D462A9706E1AAB \
  | gh secret set GPG_PRIVATE_KEY --env release --repo nikarh/confined-run
```
