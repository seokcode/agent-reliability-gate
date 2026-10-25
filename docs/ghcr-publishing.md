# ARG container images on GHCR

This guide defines the repository's image publishing convention for GitHub Container Registry (GHCR).

> **Current repository state:** the repository has no ARG application Dockerfiles, release-gate command, Helm chart, or deployable images yet. The file paths and workflow below are implementation templates; they become runnable after those source files and the blocking DeepEval release gate are added. Do not claim an ARG image has been published until the package and digest can be pulled and verified.

## Image names and release identity

Use one package per ARG runtime image:

| Component | GHCR image |
|---|---|
| ARG Web | `ghcr.io/seokcode/arg-web` |
| ARG API | `ghcr.io/seokcode/arg-api` |
| Optional isolated evaluation runner | `ghcr.io/seokcode/arg-eval-runner` |

DeepEval is a required CI release gate. An evaluation runner image is only needed if ARG later runs evaluations as Kubernetes Jobs; it is not a permanently running DeepEval service. PostgreSQL and optional monitoring images remain upstream images, pinned separately by their chart/manifests.

Publish human-readable tags such as `sha-<commit>` and release versions for discovery. Deploy by immutable digest, for example:

```yaml
image: ghcr.io/seokcode/arg-api@sha256:<verified-digest>
```

Never deploy `latest` as a release identity. Record the source commit, DeepEval gate result, image digest, and target profile together.

## Publish from a developer workstation

Run from the repository root after the component Dockerfile exists. For a workstation push, use a GitHub **classic personal access token** with `write:packages`; prefer the GitHub Actions `GITHUB_TOKEN` workflow below when available. Keep a token in a local secret manager or untracked environment variable, never in Git, shell history, a command literal, or a shared document. GitHub Actions needs only job-scoped `packages: write` permission to publish.

```bash
export GHCR_USER="<github-username>"
export IMAGE="ghcr.io/seokcode/arg-api"
export TAG="sha-$(git rev-parse --short=12 HEAD)"

printf 'GHCR token: '
read -r -s GHCR_TOKEN
printf '\n'
printf '%s' "$GHCR_TOKEN" | docker login ghcr.io \
  --username "$GHCR_USER" --password-stdin

docker buildx build \
  --platform linux/amd64 \
  --file apps/arg-api/Dockerfile \
  --tag "$IMAGE:$TAG" \
  --push .

docker buildx imagetools inspect "$IMAGE:$TAG"
docker logout ghcr.io
unset GHCR_TOKEN
```

The initial Zadara node is `linux/amd64`; add `linux/arm64` only after the application and all native dependencies pass that architecture's build and runtime checks. The Dockerfile should include `org.opencontainers.image.source=https://github.com/seokcode/agent-reliability-gate` so the package can be connected to this repository. Unset `GHCR_TOKEN` after use and do not enable shell tracing while handling it.

## Publish from GitHub Actions

The workflow must run the required release gate before publishing. Configure the same gate as a required status check in branch protection; this repository has not yet configured that check. The example assumes `apps/arg-api/Dockerfile` and `make release-gate` are added by the application implementation. It is a template and is not runnable against the current repository contents.

Save as `.github/workflows/publish-arg-api.yml` when those paths exist:

```yaml
name: Publish ARG API image

on:
  push:
    branches: [main]
    tags: ["arg-api-v*.*.*"]
  workflow_dispatch:

permissions:
  contents: read

jobs:
  release-gate:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run tests and required DeepEval release gate
        run: make release-gate

  publish:
    needs: release-gate
    runs-on: ubuntu-latest
    permissions:
      contents: read
      packages: write
    steps:
      - uses: actions/checkout@v4
      - name: Set up Docker Buildx
        uses: docker/setup-buildx-action@v3
      - name: Log in to GHCR
        uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - name: Prepare image metadata
        id: meta
        uses: docker/metadata-action@v5
        with:
          images: ghcr.io/seokcode/arg-api
          tags: |
            type=sha,format=long,prefix=sha-
            type=ref,event=tag
      - name: Build and publish
        id: build
        uses: docker/build-push-action@v6
        with:
          context: .
          file: apps/arg-api/Dockerfile
          platforms: linux/amd64
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          cache-from: type=gha
          cache-to: type=gha,mode=max
      - name: Print immutable image reference
        env:
          DIGEST: ${{ steps.build.outputs.digest }}
        run: echo "ghcr.io/seokcode/arg-api@${DIGEST}"
```

Before production use, replace every action version tag (`@vN`) with the verified full commit SHA and keep the upstream action version in a comment. Verify each SHA against the action's official release/tag, review the action source, and update pins deliberately. Use `GITHUB_TOKEN` with the narrow `packages: write` permission instead of a long-lived personal token. When publishing a package that was first created manually, connect the package to this repository and grant the workflow repository the needed package access.

The printed `sha256:` digest is the deployment reference. Promote the same digest between Local and Zadara after the same release gate and conformance checks; do not rebuild separately for each target.

## Pull from Kubernetes

New GHCR packages default to private. Public GHCR container packages can be pulled anonymously; making a package public cannot be reversed to private. Keep the package private until the intended public release and package contents have been reviewed. For a private package, create a dedicated classic token with only `read:packages` and create a namespace-scoped pull secret without putting the token in shell history or YAML:

```bash
set -eu
export DOCKER_CONFIG="$(mktemp -d)"
trap 'rm -rf "$DOCKER_CONFIG"' EXIT

printf '%s' "$GHCR_READ_TOKEN" | docker --config "$DOCKER_CONFIG" login ghcr.io \
  --username "$GHCR_USER" --password-stdin

kubectl create namespace arg --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret generic ghcr-pull -n arg \
  --from-file=.dockerconfigjson="$DOCKER_CONFIG/config.json" \
  --type=kubernetes.io/dockerconfigjson \
  --dry-run=client -o yaml | kubectl apply -f -
```

Reference it in each private-image Pod template:

```yaml
spec:
  imagePullSecrets:
    - name: ghcr-pull
  containers:
    - name: arg-api
      image: ghcr.io/seokcode/arg-api@sha256:<verified-digest>
```

Keep the pull token read-only, rotate it under the operator's credential process, and never commit the generated Secret or Docker config. For public images, omit `imagePullSecrets`.

## Official references

- [GitHub Container registry](https://docs.github.com/en/packages/working-with-a-github-packages-registry/working-with-the-container-registry)
- [Publish and install packages with GitHub Actions](https://docs.github.com/en/packages/managing-github-packages-using-github-actions-workflows/publishing-and-installing-a-package-with-github-actions)
- [GHCR package visibility and access](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)
- [Docker Buildx build-push-action](https://github.com/docker/build-push-action)
- [GitHub Actions workflow permissions](https://docs.github.com/en/actions/security-for-github-actions/security-guides/automatic-token-authentication)
