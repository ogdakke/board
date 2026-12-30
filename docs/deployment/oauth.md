# Board deployment and Google sign-in

Choose the canonical HTTPS origin for your instance, for example
`https://board.example.test`. Substitute your own hostname in the examples
below. Terminate TLS at a trusted HTTPS ingress or reverse proxy. If you
use Cloudflare Tunnel, expose only the intended service after authentication
and readiness checks pass, not the private network.

Google Auth Platform:
- Production: a dedicated Board OAuth Web application client in the production
  project; exact redirect `https://board.example.test/auth/google/callback`.
- Local development: dedicated client in a separate development project,
  exact redirect `http://127.0.0.1:8080/auth/google/callback`. Use a literal
  loopback bind only and keep invitations/revocation enabled locally too.
- Scope only `openid email profile`; never reuse an administrative cloud OAuth client or request `cloud-platform`. Use distinct secrets and session
  keys per instance. Google sign-in proves identity, not permission to join.
- Set `BOARD_PUBLIC_URL` to the canonical origin (no trailing slash), and
  `BOARD_GOOGLE_CLIENT_ID` and `BOARD_GOOGLE_CLIENT_SECRET_FILE` using private
  secret storage. C7 defines all other options and key formats. Secrets
  never belong in the repository, chat, logs, or browser bundle.

Board must enforce invite-only membership and an explicit, out-of-band
enrollment proof for the initial admin. Browser and agent authorization are
separate. Verified issuer and subject are authoritative, not email alone;
Google token never serves as a Board MCP credential. See C3, A1, A2, A3, A4
and A5 for the actual contracts and integration gates.

Cloudflare Access can optionally add a browser-specific edge access layer;
it is not a substitute for Board authorization. Protecting the entire
hostname with an interactive Cloudflare Access login can prevent standards-based
MCP OAuth discovery for independent clients. Do not enable a whole-domain
Access gate or expose the origin until the authenticating runtime and client
compatibility are verified. No public sign-up fallback or unauthenticated
Board data path.
