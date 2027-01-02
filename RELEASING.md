# Releasing SNAGLINE

Checklist for cutting a release. Coordinate with the maintainer before creating
a tag or publishing to PyPI; release preparation changes (version bump,
changelog, this checklist) can be reviewed in a normal pull request first.

## 1. Prepare the release

- [ ] Make sure `master` is green in CI.
- [ ] Confirm `CHANGELOG.md` has `## [Unreleased]` and check the pending
      fragments in `changelog.d/` (see `changelog.d/README.md`).
- [ ] Compile the fragments into `CHANGELOG.md`:
      ```bash
      python .github/scripts/compile_changelog_fragments.py
      ```
      The script inserts each fragment into the matching `###` subsection of
      `## [Unreleased]` and deletes the consumed fragment files.
- [ ] Turn the compiled `## [Unreleased]` section into the release heading
      `## [X.Y.Z] - YYYY-MM-DD` and leave a fresh empty `## [Unreleased]`
      section at the top for future work.
- [ ] Bump the version in **both** hand-maintained locations:
      - `pyproject.toml` (`project.version`)
      - `src/snagline/__init__.py` (the fallback `__version__` literal)
- [ ] Update any version references in `README.md` (for example the PyPI
      status line).

## 2. Run the quality gates

Run the same gates as CI from a clean checkout of the release commit:

```bash
ruff check src tests
ruff format --check src tests
mypy src tests
python -m pytest tests/ -q
python benchmarks/detection_accuracy.py --fixtures benchmarks/fixtures --format table
bash tests/real_world_test.sh
```

Also validate the changelog contract and release-notes extraction the way the
release workflow does:

```bash
python .github/scripts/compile_changelog_fragments.py --check
VERSION=X.Y.Z python .github/scripts/extract_release_notes.py
```

`extract_release_notes.py` must find the exact `## [X.Y.Z]` section; it fails
closed if the heading is missing. Delete the generated `RELEASE_NOTES.md`
before committing.

## 3. Commit and tag

- [ ] Commit the release preparation with a message such as
      `chore(release): prepare vX.Y.Z`.
- [ ] Create and push an annotated tag whose name matches the version with a
      `v` prefix:
      ```bash
      git tag -a vX.Y.Z -m "vX.Y.Z"
      git push origin vX.Y.Z
      ```

Pushing a `v*` tag triggers `.github/workflows/release.yml`, which checks that
the tag version matches `pyproject.toml` before building.

## 4. Publish to PyPI

- [ ] Let the `Release` workflow run from the tag (or start it manually via
      `workflow_dispatch` with the tag name).
- [ ] Confirm the build job passes: sdist and wheel build, `twine check`,
      fragment validation, and release-notes extraction.
- [ ] Confirm the publish job succeeds via PyPI trusted publishing (OIDC), or
      via the `PYPI_TOKEN` repository secret fallback when OIDC is not
      configured. The same job creates the GitHub Release with the extracted
      release notes.

## 5. Verify the published release

- [ ] Install the published wheel into a fresh virtual environment and verify
      the installed version and CLI:
      ```bash
      python -m venv /tmp/snagline-verify
      source /tmp/snagline-verify/bin/activate   # Windows: .venv\Scripts\activate
      pip install --no-cache-dir "snagline==X.Y.Z"
      python -c "import snagline; print(snagline.__version__)"
      snagline --version
      ```
      Both version outputs must report `X.Y.Z`.
- [ ] Optionally run the local wheel smoke check before publishing:
      ```bash
      python -m build
      python -m venv /tmp/snagline-wheel
      source /tmp/snagline-wheel/bin/activate
      pip install dist/snagline-X.Y.Z-py3-none-any.whl
      python -c "import snagline; print(snagline.__version__)"
      ```
- [ ] Confirm the GitHub Release exists and its notes contain only the
      `## [X.Y.Z]` section (not `[Unreleased]` or older entries).
