# Releases

The app, the image and the chart share one version number. A version tag publishes them to GitHub's container registry, and the [changelog](../CHANGELOG.md) section becomes the release notes.

## Publish a release

1. A pull request sets the new version in `agent/pyproject.toml`, `agent/uv.lock` and both lines of `deploy/chart/Chart.yaml`, and adds a section for it at the top of [CHANGELOG.md](../CHANGELOG.md). CI fails when the chart and the agent disagree, or when the section is missing.
2. After the merge, a tag on `main` starts the `release` workflow:

   ```bash
   git tag vVERSION
   git push origin vVERSION
   ```

3. The workflow runs the kind install test for the tagged commit, starts the image on each architecture, then publishes the image and the chart. Last, it creates a GitHub release with that section as its notes. It stops when the tag does not match the chart's version, is not on `main`, or was published before. A run that failed halfway can be started again. When only the notes failed, **Re-run failed jobs** creates them without publishing anything twice.

GitHub creates each new package as private. After the first release, both packages need **Change visibility** once, under **Package settings**, before anyone else can pull them. A public package cannot be made private again.

## Build an image

This covers a commit that has no release, or a private registry. The commands run from the root of a clone.

```bash
TAG="$(git rev-parse --short HEAD)"
docker build --platform linux/amd64 --build-arg GIT_COMMIT="$TAG" -t REGISTRY/hpc-ops-agent:"$TAG" .
docker push REGISTRY/hpc-ops-agent:"$TAG"
helm upgrade --install hpc-ops-agent deploy/chart -n hpc-ops -f values.yaml \
  --set image.repository=REGISTRY/hpc-ops-agent --set-string image.tag="$TAG"
```

`GIT_COMMIT` ends up in every run record as `agentCommit`, because an image has no git checkout to ask.
