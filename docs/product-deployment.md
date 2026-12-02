# Deploy private Frame Studio with Docker

Use this setup for invited members on one Linux Docker host or Docker Desktop with Linux containers. The default configuration runs a planner. A second Compose file adds the RTX 3050 Ti renderer. The product uses its own named volumes for accounts, jobs and artifacts.

## Configure the installation

1. Prepare the pinned vendor checkout with the README setup command. Register a confidential OIDC client with the exact callback `https://studio.example.com/auth/callback`, replacing the hostname with your own. Follow the [identity provider setup](private-studio.md#connect-the-identity-provider) to configure MFA, passkey assurance, verified email and the initial administrator.
2. Point the member-facing hostname at the ingress address. Obtain a certificate chain and matching PEM private key for it. Install the issuing CA on member devices if you use a private issuer. Configure expiry monitoring and renew the certificate before it expires.
3. Create four files in a protected directory outside the checkout. Save the TLS chain, TLS key, OIDC client secret and a random binary worker key there. To generate the 32-byte worker key once, run `python -m services.product_broker PATH_TO_NEW_KEY`. Keep this directory and backup media accessible only to service administrators.
4. Supply the variables below through the operator environment or a protected Compose environment file. The TLS, OIDC and worker secret variables contain **file paths**. Compose mounts only the required files into each service. With Linux file-backed Compose secrets, give numeric UID 10003 read access to TLS files, UID 10001 read access to the OIDC file, and GID 10002 read access to the worker key. POSIX file ACLs can grant these rights without granting other local users read access. Verify the effective permissions after mounting on Docker Desktop.

| Setting | Value |
| --- | --- |
| `STUDIO_TLS_HOST` | DNS hostname on port 443, for example `studio.example.com` |
| `STUDIO_LISTEN_IP` | Host IP that accepts HTTPS. Defaults to `127.0.0.1`. Choose a specific LAN interface for invited remote users. |
| `STUDIO_TLS_CERT_FILE`, `STUDIO_TLS_KEY_FILE` | Absolute paths to the chain and private key |
| `STUDIO_OIDC_ISSUER`, `STUDIO_OIDC_CLIENT_ID` | Registered provider issuer and client ID |
| `STUDIO_OIDC_CLIENT_SECRET_FILE` | Absolute path to the text file containing the client secret |
| `STUDIO_OIDC_ADMIN_SUBJECT` | Initial administrator's issuer-specific subject |
| `STUDIO_OIDC_MEMBER_ACR`, `STUDIO_OIDC_ADMIN_ACR` | Provider assurance values for member MFA and phishing-resistant administrator MFA |
| `STUDIO_WORKER_KEY` | Absolute path to the binary worker key |
| `FRAME_STUDIO_QUEUE_LIMIT` | Installation-wide queued-job cap, default 64 |

## Start and verify the planner

Run from the project root. If using an environment file, include `--env-file PATH` after `docker compose` in each command.

```powershell
docker compose -f compose.product.yaml config --quiet
docker compose -f compose.product.yaml up -d --build
docker compose -f compose.product.yaml ps
```

Open the configured HTTPS origin, sign in as the administrator and use **Account → Invite a member**. Have the invited member submit a **Plan only** job, refresh its chat and confirm it finishes. Verify another account cannot find that chat, job or result through search or its URL. Administrative account and audit commands run inside Studio, for example `docker compose -f compose.product.yaml exec studio python -m services.identity_admin accounts`.

Caddy is the only published service. It receives browser connections directly and supplies their peer IP to the backend. Studio and proxy share a network namespace so Studio can bind its backend to loopback. Their files and service identities are separate. The worker runs without a network interface for external traffic and connects over a read-only mounted Unix-socket directory. It receives job data through the broker. Only Studio mounts the identity and queue databases. The worker writes per-job media and the Studio removes files during retention cleanup. Protect host Docker access as an administrative privilege.

## Check service readiness

Compose starts workers once the Studio readiness probe succeeds. To diagnose an unhealthy Studio, run `docker compose -f compose.product.yaml exec studio python -m services.product_health`. Its JSON response identifies a failing configuration, identity database, queue database, HTTP service or authenticated broker connection. Run the same module under the native Studio account on Windows. Supply `--port` if the backend uses a custom port. The check opens databases read-only and claims zero jobs. A real sign-in and completed plan exercise the provider and worker separately.

## Check planner completion

From a workstation that trusts the deployment's HTTPS certificate, use a dedicated invited member workspace. Sign in with the provider and create a CLI credential under **Account**. Run these commands from the repository root using the Windows project environment with the product dependencies installed.

```powershell
.\.venv\Scripts\python.exe -m services.control --studio https://studio.example.com login
.\.venv\Scripts\python.exe -m tools.check_private_worker --studio https://studio.example.com --timeout 60
```

For unattended use, run under the account that owns the OS credential store or pass `--credential-file` with the path to a file readable only by the monitoring account. The probe uses the same HTTPS trust settings as the CLI, including `STUDIO_CA_BUNDLE` when configured. Replace expiring CLI credentials through the normal Studio account flow.

Run one probe at a time. It submits a 39-frame synthetic plan, waits for the result, and returns one JSON record. It exits with code 0 when the job reaches `planned`, or 1 on probe failure. The result includes the job ID once submission succeeds. The polling budget starts after submission and individual HTTPS requests use a five-second timeout.

| Reason | What to check |
| --- | --- |
| `claim_timeout` | Check whether the plan worker is running, how deep the plan queue is, and whether the broker is accepting the worker. |
| `completion_timeout` | The worker claimed the plan. Inspect its process and planner diagnostics. |
| `unexpected_terminal_status` | Inspect the returned status and the job's operator diagnostics. |
| `submission_failed`, `status_unavailable` or `job_missing` | Check HTTPS, the member credential, workspace access, and the Studio readiness check. |

The probe removes successful plans and queued timeout jobs. A failed plan reports `cleanup: retained` and keeps its diagnostics under the normal failed-job retention period. Use the job ID to investigate. A running job reports `cleanup: deferred`. A removal request whose outcome could not be confirmed reports `cleanup: unconfirmed`.

CI stops the Compose plan worker, verifies Studio readiness still passes, and checks that a synthetic job reports `claim_timeout`. It restarts the worker and requires a fresh plan to reach `planned` through the same HTTPS interface.

## Enable rendering

Verify the model hashes against the pinned manifest and keep the four weights on SSD. The model footprint is 29.31 GiB. Set `MODEL_DIR` to that existing directory, `FRAME_STUDIO_RENDER_PEAK_BYTES` to the measured worst-case temporary artifact footprint, and `FRAME_STUDIO_DISK_RESERVE_BYTES` to the free disk reserve you want to retain. The last two values are positive byte counts on the artifact volume. Independently size `STUDIO_RENDER_RAM_LIMIT` for the host and Docker VM based on a measured run, for example `12g` only if the VM has that much available after system, Studio and proxy overhead. The 4 GiB GPU memory budget is separate.

```powershell
docker compose -f compose.product.yaml -f compose.product.gpu.yaml config --quiet
docker compose -f compose.product.yaml -f compose.product.gpu.yaml up -d --build
```

This adds a dedicated renderer with GPU 0 and read-only models. Keep the native and offline Docker renderers stopped on this GPU. Check a 39-frame render, its accepted AVI, browser playback, deletion and reclaimed storage before increasing the frame count. New render submissions require two positive disk settings. A queued render waits for sufficient free space at claim time. Check the renderer logs and GPU/VM limits when diagnosing a queued job.

## Backup and restart

Stop services before making a consistent backup of the identity, state and artifact volumes. Preserve the host's protected configuration, TLS material and keys separately. Use encrypted storage, a retention deadline, an isolated restore test, and the [restore and credential invalidation procedure](private-studio.md#import-restore-and-release-checks). Docker Compose `down` preserves volumes. Protect them when changing project names or moving the installation. For certificate renewal, replace the certificate files and recreate the proxy and Studio together so both use the current network namespace and mounted files.
