# Ephemeral in-memory Sessions with automatic revocation

Redeemed URnetwork Sessions (`by_jwt`) are held strictly in server memory and never persisted to disk, databases, or logs, and are revoked via `/network/revoke-session` on explicit disconnect, tab close, or idle timeout. Because redeeming a URnetwork Auth Code mints an independent full-account session, avoiding persistence establishes a clear trust boundary for a public web deployment and eliminates database maintenance; continuous background drift monitoring is intentionally deferred to the local CLI rather than held server-side.
