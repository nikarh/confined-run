# Releasing

## How a release happens

1. Run the **Create a release PR** workflow (Actions → Create a release PR → patch / minor / major; `current` keeps the
   version, which the first release, v0.1.0, took). Its first job bumps the version in `VERSION`
   (`scripts/bump-version.sh`) and regenerates `CHANGELOG.md` with git-cliff from the conventional commits, with a
   read-only token; the second commits those two files to the `release` branch and opens (or updates) a pull request
   titled `Release vX.Y.Z` with the release notes as its body, as `github-actions[bot]`. GitHub holds the checks of a
   pull request opened with the workflow's token for approval; the workflow approves the runs of the commit it pushed.
2. Review and merge it. The **Release** workflow tags the merge commit, creates the GitHub release with the notes, and
   calls Publish. Everything is done with the workflow's own `GITHUB_TOKEN`, whose events start no workflows, so each
   workflow starts the next itself.
3. **Publish** publishes only a tag whose commit is on `main` (its first job checks that). It makes the source archive
   with `scripts/source-archive.sh` (`git archive`, everything under `confined-run/`, reproducible) and its SBOM with
   Syft (`confined-run.tar.gz.spdx.json`, SPDX JSON; it lists no components, since the archive vendors nothing),
   checks that the tag matches `VERSION`, builds the Arch Linux package from the archive (`packaging/arch/PKGBUILD`,
   through `scripts/package.sh`, whose `check()` runs `make check`) and installs it. Then, each in a job of its own:
   signed GitHub attestations of the provenance of the archive and the package, and of the archive's SBOM; the new
   pacman databases; `SHA256SUMS` and its GPG signature, and the signatures of the repositories' packages and
   databases (`scripts/sign-release.sh`); and the upload to the release and the repositories.
4. The package goes into the `confined-run` pacman repositories (`scripts/pacman-repo.sh`), kept in pre-releases of
   their own: `pacman-x86_64` and `pacman-aarch64` for releases, `pacman-latest-x86_64` and `pacman-latest-aarch64` for
   builds of main. The package is for any architecture, so each of them gets it. Each holds the repository database
   (`confined-run.db`, `confined-run.files`) and the packages under versioned names
   (`confined-run-0.1.0-1-any.pkg.tar.zst`), each with its signature (`.sig`) by the release signing key, as are the
   database files. Older packages stay: every release, and the newest 100 builds of main. A version that is there
   already is never replaced, since pacman caches packages by name. The pre-releases are created on the first publish.
   Run by hand (Actions → Publish, with a tag), Publish builds and publishes that release again; packages the
   repositories have already stay as they are.

### Who holds what

A step can read every secret and token of its job, so each job of the release workflows holds one credential at most,
and a job that holds one runs only the runner's own tools (git, gh, gpg, coreutils) and GitHub's actions, on files the
other jobs hand over as artifacts:

| Job | Holds | Runs |
| --- | --- | --- |
| Create a release PR: Prepare | a read-only token | mise, git-cliff |
| Create a release PR: Pull request | `contents`, `pull-requests`, `actions: write` | git, gh |
| Release: Create the release | `contents: write` | gh |
| Latest: Release notes | a read-only token | mise, git-cliff |
| Latest: Move the latest tag | `contents: write` | gh |
| Publish: Check the tag, Build, pacman repository | a read-only token | git, pacman, makepkg, make, mise, Syft |
| Publish: Attest | GitHub's OIDC token | `actions/attest` |
| Publish: Sign | the GPG key, no token | gpg, coreutils (`scripts/sign-release.sh`, fetched from the commit published) |
| Publish: Upload | `contents: write` | gh (`scripts/pacman-repo.sh upload`) |

Third-party actions are pinned to commit SHAs and limited to [`.github/allowed-actions.txt`](../.github/allowed-actions.txt)
(`scripts/check-actions.sh` checks both in CI, the repository's Actions settings enforce them).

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
| `confined-run.tar.gz.spdx.json` | Its SBOM (SPDX JSON, by Syft) |
| `confined-run.pkg.tar.zst` | The Arch Linux package (`any`), built from the archive |
| `SHA256SUMS`, `SHA256SUMS.asc` | The checksums of the files above and their detached GPG signature |

The pacman repositories' pre-releases (`pacman-x86_64`, `pacman-aarch64`, `pacman-latest-x86_64`,
`pacman-latest-aarch64`) have `confined-run.db`, `confined-run.files`, the packages
`confined-run-<version>-1-any.pkg.tar.zst`, and a `.sig` of each.

Dependabot proposes an update only once its release is a week old (`cooldown` in `.github/dependabot.yml`). Its
updates of GitHub Actions are merged by hand after a look at what changed, since actions run next to the release
credentials; the **Auto-merge** workflow merges its other pull requests once every required check is green.

## Checks

The required checks of the `main` ruleset are the CI jobs `build, lint, tests` (in an Arch Linux container: the man
pages, ruff, the unit tests, the example profiles parsed by AppArmor 5.0's parser, shellcheck, the pinned and allowed
actions, an install into a folder, the Arch Linux package built and installed) and `tests on Python 3.11`, and
`dependency review`. The CI job `integration (VM)` runs `tests/vm/run.sh` with KVM; it is not required.

## One-time setup

### The `release` environment

The `release` environment (Settings → Environments) only allows the `main` branch and `v*` tags, and holds the only
secrets, the signing key's, which only Publish's Sign job uses:

| Secret | Value |
| --- | --- |
| `GPG_PRIVATE_KEY` | ASCII armored private key that signs `SHA256SUMS` and the pacman repositories |
| `GPG_PASSPHRASE` | Its passphrase |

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
