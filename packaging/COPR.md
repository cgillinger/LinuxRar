# Publishing through Fedora COPR

**Status: paused (owner, 2027-01-01).** The COPR project does not exist yet. COPR only
takes free software, so a package that ships `rar` could never go there. RARLAB has been
asked whether `rar` may be shipped with Day 41; the answer decides whether COPR is the
way for the rar-free package or whether a repository of our own is needed. The steps
below need the owner's Fedora account. Nothing else in the repository may say that the COPR
exists until it does.

COPR signs the packages with its own key for the project, so no separate signing
is needed.

## Once, by the owner (not yet done)

1. Sign in at <https://copr.fedorainfracloud.org/> and create the project `day41` with the chroot
   `fedora-44-x86_64` (`noarch` packages are built there).

   The account name `cgillinger` is assumed from GitHub and not checked. If the
   Fedora name differs, change the `dnf copr enable` line here and in the README.
2. Add the package `day41` to the project:
   - source type: SCM
   - clone URL: `https://github.com/cgillinger/day41.git`
   - build method: `make_srpm`
   - spec file: `packaging/day41.spec`
   - subdirectory and committish: empty
   - auto-rebuild: ticked
3. Build the package once by hand and check that it succeeds, then delete that
   build. It is made from `main`, which may hold unreleased changes under the
   version number of the last release, and `dnf` would never replace it with the
   real package of the same number. The first build to keep is the one for the
   next release tag; `v0.5.0` and earlier lack `.copr/Makefile`.
4. In the COPR project's settings, under Integrations, copy the GitHub webhook
   URL and append the package name: the tags are `vX.Y.Z`, from which COPR
   cannot tell which package to build.

       https://copr.fedorainfracloud.org/webhooks/github/<ID>/<UUID>/day41/

5. On GitHub, add a webhook to the repository with that payload URL, content type
   `application/json`, and under "Let me select individual events" only
   "Branch or tag creation". The URL contains a secret; do not commit it.

The field names in step 2 are from COPR's documentation and have not been checked
in the web interface.

`.copr/Makefile` builds the source package. It reads the version from
`src/day41/__init__.py` and writes it into the spec inside the package.

## For users (not yet available)

```sh
sudo dnf copr enable cgillinger/day41
sudo dnf install day41
```
