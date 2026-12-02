# Run an invite-only Frame Studio on Windows

Members sign in at one HTTPS address, open their own chats, submit work, and download their own clips. An administrator invites people from **Account → Invite a member**. This guide targets one operator-managed Windows machine with one physical GPU. Keep the offline Studio on a separate queue and artifact directory. For containers, use the [private Docker deployment guide](product-deployment.md).

## Prepare the host

Complete the native Python, pinned engine and model setup in the [local setup guide](local-setup.md). Install the account dependencies in the Studio environment and on computers running the authenticated control CLI.

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install -r requirements-product.txt
```

Use separate non-administrator Windows service accounts for the HTTPS proxy, Studio, and worker. Give operators a protected installation directory for the repository, Python environment, models and engine. Remove write access for ordinary users and the service accounts. On an encrypted local volume, create these directories and configure the Windows Security permissions **before** creating secrets or starting services. Preserve administrator and SYSTEM recovery access and remove broad inherited grants.

| Example location | Required access |
| --- | --- |
| `C:\FrameStudio\identity` | Studio can read and write account records, sessions, invitations and audit events. |
| `C:\FrameStudio\state` | Studio can read and write the product queue. |
| `C:\FrameStudio\artifacts` | Worker creates per-job outputs. Studio delivers files and removes expired outputs. |
| `C:\FrameStudio\broker` | Operator creates the key. Studio and worker can read it. |
| `C:\FrameStudio\worker-locks` | Worker can read and write locks. Use this same directory for all product workers on the device. |
| Proxy configuration and TLS storage | Only the proxy identity and operators need certificate/key access. |

Members access the HTTPS interface. They do not need host logins, share mounts or Windows permissions to these directories. An operator with host privileges can inspect private work. The worker is trusted with the prompts and outputs it processes. Protect its binary search path and workspace from other accounts, restrict outbound traffic, and allow the named pipe only to the intended local service identities. Block remote SMB/named-pipe access at the host firewall. Verify read/write access to the actual pipe under the worker service identity and denial for unrelated accounts before enabling member access.

Generate one binary worker key under the preconfigured ACL. The command uses exclusive creation.

```powershell
& $python -m services.product_broker C:\FrameStudio\broker\worker.key
```

## Connect the identity provider

Register a confidential OpenID Connect client. For the example origin `https://studio.example.com`, register the exact callback `https://studio.example.com/auth/callback`. Configure authorization code flow with S256 PKCE, RS256 signing and `openid email` scopes. The provider must supply a verified email during enrollment and an `acr` claim for the authentication method actually performed. Set distinct provider policies for member MFA and phishing-resistant administrator MFA. Use their exact ACR values and the first administrator's stable issuer-specific subject.

Configure the following environment **only for the Studio and authorized operator commands**. Replace sample OIDC values, install the client secret from your machine's secret store and run from the trusted project root. For an interactive setup, this prompts for the secret without adding it to command history.

```powershell
$env:STATE_DIR = 'C:\FrameStudio\state'
$env:ARTIFACT_DIR = 'C:\FrameStudio\artifacts'
$env:STUDIO_IDENTITY_DIR = 'C:\FrameStudio\identity'
$env:STUDIO_WORKER_KEY = 'C:\FrameStudio\broker\worker.key'
$env:STUDIO_WORKER_SOCKET = '\\.\pipe\FrameStudioJobs'
$env:STUDIO_WORKER_SID = ([Security.Principal.NTAccount]::new("$env:COMPUTERNAME\FrameStudioWorker")).Translate([Security.Principal.SecurityIdentifier]).Value
$env:STUDIO_ORIGIN = 'https://studio.example.com'
$env:STUDIO_OIDC_ISSUER = 'https://identity.example.com/your-tenant'
$env:STUDIO_OIDC_CLIENT_ID = 'replace-with-registered-client-id'
$env:STUDIO_OIDC_ADMIN_SUBJECT = 'replace-with-admin-subject'
$env:STUDIO_OIDC_MEMBER_ACR = 'replace-with-member-mfa-acr'
$env:STUDIO_OIDC_ADMIN_ACR = 'replace-with-phishing-resistant-acr'
$oidcSecret = Read-Host 'OIDC client secret' -AsSecureString
$env:STUDIO_OIDC_CLIENT_SECRET = [Net.NetworkCredential]::new('', $oidcSecret).Password
& $python -m services.web --product
```

Use fresh product directories for a new installation. The backend listens on `127.0.0.1:8765`. Run it under a service manager that restarts the Studio and its workers after interruptions, and stores sensitive environment settings with restricted access.

## Put HTTPS in front of Studio

Configure DNS for the member-facing hostname and supply a trusted certificate for it. The supplied Caddyfile passes only requests for the chosen origin to the loopback listener and sets the real client IP from its peer. Run Caddy as its own account with **only** the origin configured. For a publicly routable hostname, Caddy can obtain and renew its certificate automatically when the ACME challenge ports are reachable. For a private network, configure a certificate from your organization's trusted issuer using the Caddy site block's `tls` directive. Clients, including the CLI, must trust the certificate chain. [Caddy HTTPS guide](https://caddyserver.com/docs/automatic-https)

```powershell
$env:STUDIO_ORIGIN = 'https://studio.example.com'
caddy validate --adapter caddyfile --config deploy/Caddyfile.windows
caddy run --adapter caddyfile --config deploy/Caddyfile.windows
```

The sample assumes that Caddy receives client connections directly. Bind ingress to the intended network and restrict access with the host firewall. Keep port 8765 on loopback. Access URLs may contain invitations, search text or authorization codes. Leave request logging and tracing disabled or redact those fields in any additional infrastructure. [Proxy configuration](../deploy/Caddyfile.windows)

## Start a worker and check the first plan

Use a separate process environment under the worker account. Give it the engine/model configuration from the native setup and the four settings below. Keep identity storage, OIDC settings and provider secrets out of this environment. Allow the worker to connect to the configured pipe and read the shared key. The Studio starts the broker, so start the worker after the Studio.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:ARTIFACT_DIR = 'C:\FrameStudio\artifacts'
$env:STUDIO_WORKER_KEY = 'C:\FrameStudio\broker\worker.key'
$env:STUDIO_WORKER_SOCKET = '\\.\pipe\FrameStudioJobs'
$env:STUDIO_WORKER_LOCK_DIR = 'C:\FrameStudio\worker-locks'
& $python -m services.worker --product --mode plan
```

Open the HTTPS origin, sign in with the configured administrator account and create a member invitation. Send the link privately to the invited email address. The recipient has 24 hours to redeem it once. Have the member choose **New chat → Plan only**, enter a prompt and queue the plan. Check that it reaches **Plan ready**, that another member's search does not return it, and that **Account → Sign out here** closes the workspace in open tabs.

For rendering, set `FRAME_STUDIO_RENDER_PEAK_BYTES` and `FRAME_STUDIO_DISK_RESERVE_BYTES` in the **Studio** environment to positive byte counts based on measured peak temporary storage and the free disk space the operator wants to preserve. Restart Studio after changing them, then launch the worker with `--product --mode render`. Studio explains how to submit a plan when render storage budgets are unset. An admitted render waits if available space falls below the configured reserve. Model storage (29.31 GiB), the physical 4 GiB of GPU memory, and host RAM are separate budgets. Check actual host memory before enabling a profile and run one render backend per physical GPU. Keep other native and Docker installations off that GPU while it is in use.

## Private pilot acceptance

Use an isolated pilot installation with one administrator, two invited test members and an unrelated standard Windows account. Keep a dated pass or fail record for each row, including the deployment revision. Keep invitation links, credentials and private prompts out of that record.

| Check | Expected result |
| --- | --- |
| HTTPS and anonymous access | Run the HTTPS probe below from a member workstation. The configured origin passes certificate and hostname validation, the anonymous session identifies Private Studio, and the jobs API returns HTTP 401. |
| Provider and invitation | Sign in as administrator with the configured phishing-resistant policy. Invite the two test members and redeem each link with its intended verified address and member MFA. An uninvited account or a mismatched address is denied. Provider policy blocks sign-in without the required assurance. |
| Workspace isolation | Each member submits a different synthetic plan and reaches **Plan ready**. Swap job URLs and search for the other member's prompt. Neither member can open the other's job or find its chat. |
| Sign-out and suspension | Sign out one member and confirm a previously opened job returns to sign-in. Sign in again and create a test CLI credential. Suspend the member by their local account ID while their session is active. Confirm the old browser session and CLI credential are refused, fresh sign-in is denied, and the other member still has access. |
| Windows isolation | Verify the worker completed a plan under its own service identity. Confirm the paths below point to existing files and the broker is running. Then run the ACL probe as the unrelated standard user. All results must be `denied`. An absent file, stopped pipe or timeout is reported as `unverified` and fails the check. |

From the project root on the member workstation, use the exact origin you provisioned. Add `--ca-bundle C:\path\to\org-root.pem` if the organization supplies a separate PEM trust bundle.

```powershell
.\.venv\Scripts\python.exe -m tools.check_private_pilot https https://studio.example.com
```

On the Studio host, run this command as the unrelated standard Windows account from a location where that account has read and execute access to the probe and its Python dependencies. Replace the example paths with the deployment's actual paths, including an existing `worker.log` from a synthetic pilot job. The probe opens files and the pipe without reading secrets or submitting work.

```powershell
.\.venv\Scripts\python.exe -m tools.check_private_pilot windows-acl `
    --identity-db C:\FrameStudio\identity\identity.sqlite `
    --queue-db C:\FrameStudio\state\jobs.sqlite `
    --worker-key C:\FrameStudio\broker\worker.key `
    --artifact C:\FrameStudio\artifacts\PILOT_JOB_ID\worker.log `
    --pipe '\\.\pipe\FrameStudioJobs'
```

The probes report JSON and exit nonzero on failure. CI exercises the HTTPS probe with a generated certificate and the two-member application flow with a stub provider. Complete the table against the actual provider and host before admitting pilot members.

## Everyday use

- **Account & security** shows browser sessions and CLI credentials. Revoke a specific entry or choose **Sign out everywhere**. Accepted jobs continue after sign-out. A download that has already reached a member's device remains there. The provider controls account recovery and its own single-sign-on session.
- **Command-line access** generates a temporary credential. On the member's computer, run `python -m services.control --studio https://studio.example.com login` and paste it into the hidden prompt. Subsequent commands use the same `--studio` origin and the OS credential store. Run `logout` to disconnect the CLI. For a private certificate authority, point `STUDIO_CA_BUNDLE` at its PEM bundle.
- **Account → Workspace storage** shows each member's job count and usage. A member can use **Delete my account** to revoke access and schedule workspace removal. Sign in again with MFA if fresh authentication is required. Previously downloaded clips stay with their recipients. Encrypted backups age out under the operator's published retention schedule. Track account deletions outside each restore set so restoring a backup cannot reopen a deleted workspace.
- **Share to chat** links a result to another chat in the same workspace. **Delete job** removes the job and its chat links. A running job can be deleted after it finishes. The maintenance pass retries artifact cleanup. Failed jobs expire after seven days and other terminal jobs after 30 days. Prompts and links follow their job's expiry. Queued jobs remain until processed, cancelled or deleted.
- The operator can run `python -m services.identity_admin accounts`, `audit`, `invite EMAIL`, `suspend ACCOUNT_ID` and `enable ACCOUNT_ID` under the Studio environment. Suspension revokes credentials and cancels queued work. Keep local membership in sync when someone loses provider access. Configure a private destination for operational logs and assign an operator to review them.

## Import, restore and release checks

For legacy history, stop the Studio, workers and offline CLI writers. Record job and artifact counts. Back up both the queue and its corresponding artifacts to a protected destination and preserve absolute artifact paths needed by legacy records. With `STATE_DIR` pointing at the offline queue, run `python -m services.product_queue migrate --backup NEW_BACKUP_FILE`. Migrated history stays locked. Once you have verified that all of it belongs to one enabled account, stop the services and run `python -m services.product_queue assign ACCOUNT_ID`. If ownership is mixed or unknown, keep it locked. Test a protected restore before enabling imports on a live deployment.

For operating backups, quiesce the Studio, proxy and workers before taking a consistent encrypted snapshot of identity, queue, artifacts and private configuration. Record suspensions and deletion decisions separately under restricted operator control, using the local account IDs. Set a retention deadline for old backups and communicate it to members.

1. Keep ingress closed and restore the matched snapshot into an isolated installation. Record the start time and the snapshot timestamp.
2. Under the restored Studio environment, run `python -m services.identity_admin invalidate-credentials`. Replay recorded suspensions with `python -m services.identity_admin suspend ACCOUNT_ID`. For each recorded deletion whose member account is present in the snapshot, run `python -m services.identity_admin reapply-deletion ACCOUNT_ID`. This disables the account and queues workspace erasure.
3. Start Studio and allow its maintenance pass to finish while ingress is closed. Verify that deleted accounts, jobs and artifacts are gone, suspended accounts cannot sign in, old credentials fail, and retained work is accessible only to its owner. Record elapsed recovery time and the age of recovered data before reopening ingress.

Run the synthetic recovery drill from the project root on Windows with `.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_product_http.py -k recover -v`. The Windows and Linux unit suites also run it. The drill times the restore and verifies credential revocation, suspension, deletion and ownership with temporary state and a stub identity provider. Run the operating procedure with an encrypted snapshot on the target host to measure deployment recovery.

Test the real provider's MFA and denial flows with two accounts, HTTPS trust, sign-out, session revocation, worker pipe access under distinct Windows accounts, resource limits, cleanup, backup recovery and a 39-frame render on the target laptop before onboarding people. Sandbox the engine and media tools using OS controls appropriate to the host. This implementation relies on the operator for service provisioning, volume encryption, endpoint protection, provider offboarding and backup erasure. Use the separate product Compose deployment for private workspaces in containers. [Product security design](product-security.md)
