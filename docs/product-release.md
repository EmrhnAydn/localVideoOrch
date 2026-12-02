# Private Studio releases

The first release package targets the Docker planner. Download the ZIP, manifest and checksums from the [GitHub release](https://github.com/EmrhnAydn/localVideoOrch/releases). Packaging a release tag such as `v0.1.0` uses the tag as the bundle version. Development builds use the first 12 characters of the source commit. Each package contains the committed source ZIP, `release.json` with the full source commit, pinned VideoTurko revision and dependency file hashes, and `SHA256SUMS` for the ZIP and manifest. Obtain these files together from the trusted build and verify the checksums before extracting. The GitHub Actions artifact is published after the rehearsal succeeds.

From a source checkout, reproduce a bundle by selecting the same release tag and Git version. The output destination must be outside the installation directories. Only committed files are archived.

```powershell
.\.venv\Scripts\python.exe tools/package_release.py --ref COMMIT_OR_TAG --output C:\FrameStudio\releases
```

## Install on a clean host

1. From the downloaded release directory on the Docker host, run `sha256sum --check SHA256SUMS` or compare both digests using PowerShell's `Get-FileHash -Algorithm SHA256`. Extract the ZIP into a fresh directory and record the full commit from `release.json`.
2. Run `python tools/prepare.py` from the extracted source and check its output against `videoturko_commit` in the manifest. The host needs access to the pinned vendor source and the build's package registries.
3. Configure HTTPS, OIDC and protected secret files according to the [deployment guide](product-deployment.md#configure-the-installation). Store configuration outside the extracted directory. Use explicit absolute paths in the protected configuration, including external model paths if applicable.
4. Pick a stable Compose project name and reuse it for every upgrade of that installation. The project name controls volume names.

```sh
docker compose -p frame-studio --env-file /secure/studio.env -f compose.product.yaml config --quiet
docker compose -p frame-studio --env-file /secure/studio.env -f compose.product.yaml up -d --build --wait
```

Verify the [planner completion check](product-deployment.md#check-planner-completion) and the [pilot access checks](private-studio.md#private-pilot-acceptance). Record the Docker and Compose versions, host architecture, and deployed image IDs from `docker compose images --format json` using the same project, configuration and Compose file. A source package reproduces the build inputs carried in Git. Preserve the deployed images with `docker image save` if you need the exact binaries for rollback, since external image tags and registries can change.

## Upgrade

1. Verify and extract the new bundle alongside the old installation. Prepare its pinned vendor source and validate its Compose configuration before downtime.
2. Close ingress and stop the old stack. Take an encrypted matched snapshot of identity, queue, artifacts and private configuration. Label the snapshot with the old bundle commit and image IDs. Store recorded suspensions and deletions separately as described in the [restore procedure](private-studio.md#import-restore-and-release-checks).
3. Start the new bundle with the same project name and configuration so it reuses the existing volumes. Keep ingress closed while checking the app, the worker and an existing member workspace. Reopen it after verification.

## Roll back

Stop the upgraded stack. Restore the old bundle's matching snapshot into fresh protected volumes in an isolated Compose project. Keep the upgraded volumes available for investigation and reconciliation. The restored workspace reflects the snapshot time. Record any work done after that snapshot before switching traffic.

Use the prior bundle and its preserved images where available. Load saved images with `docker image load` and tag the prior images for the isolated project if using Compose-generated names. Start that stack with `--no-build --pull never` to use those images. While ingress is closed, invalidate old credentials and replay suspensions and deletions. Confirm an existing workspace and its artifacts are readable only by their owner, then run a new plan before routing traffic back. [Recovery procedure](private-studio.md#import-restore-and-release-checks)

CI rehearses the planner on a clean runner using synthetic data. It installs the pinned previous bundle, preserves its built images and a matched snapshot, upgrades with the same volumes, and restores the old bundle and images into a separate Compose project. It checks retained data, revoked credentials, absence of post-snapshot work, and a new authenticated plan. Production requires an encrypted snapshot and the organization’s actual identity provider. GPU rendering requires the separate target-host validation.
