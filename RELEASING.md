# Releasing para

`para` is released on GitHub, as binaries, in two ways:

- **`continuous`**: the newest build of `main`, replaced on every push once CI
  has passed (`ci.yml`, `publish`). Nothing to do.
- **Numbered**, `vVERSION`: the same build of a tagged commit, never replaced
  (`release.yml`). The version is `workspace.package.version` in `Cargo.toml`.
  `v0.4.3` and earlier are the Python generator's tags.

Nothing is published to a package registry. On crates.io the name `para-site`
is only to be reserved, by hand; no workflow publishes there.

No setup is needed: the workflow releases with the repository's own token.

## Each release

1. Set the version in `Cargo.toml`, bring `Cargo.lock` up to date, write the
   entry in `CHANGELOG.md` and the version in the examples of `README.md`,
   `docs/install.md` and here, commit, push; wait for CI.
2. A rehearsal: run the "Release" workflow by hand (`gh workflow run
   release.yml`). It runs all of CI; nothing is released, and `continuous` and
   the documentation site are left as they are.
3. `git tag v0.5.1 && git push origin v0.5.1`. The workflow checks that the tag
   is the crates' version, runs CI, and makes the release with the seven
   tarballs (one per platform, Linux's for glibc and for musl), their
   `SHA256SUMS`, a build provenance attestation and the CHANGELOG's entry.

The installer then takes it by default. A site pins one with the installer at
that tag:

```sh
curl -fsSL https://raw.githubusercontent.com/ickc/parasite/v0.5.1/scripts/install | sh -s -- DIR v0.5.1
```
