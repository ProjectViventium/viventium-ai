# Run your own relay

The Mac opens an outbound control WebSocket. Each accepted phone request creates one outbound Mac WebSocket and one local TCP connection. The broker can join those sockets. It has no command to connect to a host, port, URL, file, or shell.

## Build and verify

From the repository root, run `python3 tools/companion-relay/prepare.py "$NEW_DIRECTORY"` with a new private directory outside the checkout. This includes the Mac connector and protocol used by the app. Run the standalone commands below in that directory. With the pinned dependencies installed, run `python -B -m unittest test_service` before deployment. The integrated Mac uses `call.relay.access` for pairing and rotation. The standalone connector is for testing a separate deployment.

## Host it

Any host works that offers: one long-running Python 3.13 process; HTTPS in front with WebSocket (WSS) upgrades passed through; one persistent folder that keeps its contents across restarts and deployments and supports file locks and sync; and outbound traffic you can see the price of. It was tested on a small Linux web-app host of that kind (one instance, a persistent `/home/data` mount, its own TLS front end); that is an example, not a requirement.

Deploy **only** `broker.py`, `wire.py`, `quota.py`, and `requirements.txt` at the application root. Install the pinned dependencies under Python 3.13. Start **one instance with one Python process** using the following application command.

```sh
python -B broker.py
```

- Macs register themselves: with `MAC_PUBS=any`, any Mac that signs its registration with its own Ed25519 key gets a route, held only while that Mac stays connected (at most 1,024 at once). To admit only some Macs, set `MAC_PUBS` to one through sixteen distinct 64-character lowercase hex Mac public keys, separated by commas with no spaces. A missing, empty or malformed value prevents startup, so a lost setting never opens the relay.
- The operator chooses a monthly spending cap; the broker turns it into a byte allowance. Three settings, all in US dollars, each with a default used when it is not set:
  - `RELAY_MONTHLY_USD` (default 50): the most the operator wants the relay to cost in a month, hosting included.
  - `RELAY_FIXED_USD` (default 18): the host's own fixed monthly price, taken off the cap first.
  - `RELAY_USD_PER_GB` (default 0.087): the host's price per GB of outbound traffic.

  On a relay open to every Mac, no single Mac uses more than a twentieth of the allowance in a month; past it, that Mac's phones work at home only until the next month, and everyone else goes on. All Macs behind one internet address use at most a quarter together. A relay with a list has no such shares.

  The allowance is (`RELAY_MONTHLY_USD` - `RELAY_FIXED_USD`) / `RELAY_USD_PER_GB`, less 15% for headers and TLS, never above the 60,000,000,000-byte ceiling below. A cap at or below the fixed price allows no traffic. Set all three from your own host's prices.
- The broker binds the container's IPv4 interfaces at `PORT`, default 8000. Keep this HTTP origin private to the trusted ingress. Enable WSS upgrades and HTTPS-only traffic. Have the ingress replace `X-Forwarded-Proto` with `https`. A forwarded header alone provides no protection on a directly reachable origin.
- Keep the persistent `/home/data` folder (the broker's default state location) available across deployments. The worker needs read, write, file-lock and sync support. Its only saved state is `/home/data/relay-quota/state`. Keep this directory across upgrades. Never start a separate relay with a fresh volume for the same allowance.
- Use `GET /health` for a generic HTTP 200 body of `ok`. It checks process availability. It gives no route, registration, quota, or call details. The application suppresses access logs. Disable external request URL logging or redact route segments at ingress because they identify a Mac.
- Check the version with `python -B broker.py --version` or `python -B connector.py --version`. Both return `2.0`.

## Mac connector

Use a private directory for enrollment files outside the server deployment bundle. Set the shell variables below to the approved origin, key file paths, and the three current ports. The relay origin contains the scheme `wss`, host, and optional port only.

```sh
python -B connector.py keygen --private "$MAC_KEY" --public "$MAC_PUBLIC"
python -B connector.py connect --relay "$RELAY_ORIGIN" \
    --private "$MAC_KEY" --phone-pub "$PHONE_PUBLIC" \
    --page-port "$PHONE_PAGE_PORT" --call-port "$PHONE_CALL_PORT" \
    --media-port "$ICE_TCP_PORT"
```

Key generation creates raw 32-byte files and refuses to overwrite existing files. Keep the owner-only Mac private key on the Mac. Convert only the public file to lowercase hex for the server allowlist and phone route.

The connector targets distinct ports on IPv4 loopback. Use the phone-only HTTPS page, phone-only WSS signaling door and that profile's LiveKit ICE/TCP listener. Verify their owners before launch. The connector does not discover listeners or determine their process identity. Stop it before changing those listeners. Preserve the inner Mac certificate pin, normal phone pairing, signaling authentication and WebRTC media checks. The outer relay does not replace them.

The connector reads the raw phone public key at startup and every half second. A missing, malformed or unreadable file keeps it offline. Atomically replace the file to rotate the phone. Removing it withdraws registration. The connector closes existing streams before a new registration. Alternatively pass the 64-character public key through `PHONE_PUB_HEX` and omit `--phone-pub`. That mode requires a process restart to rotate. The server holds the current phone public key in memory only while its Mac is connected.

The connector validates the relay with the Python trust store. For an isolated self-signed test, supply `--pin` with the exact SHA-256 hex digest of the relay leaf's DER certificate. Obtain it independently. Pin mode uses this exact certificate match, so rotate the pin when the certificate changes. Plaintext origins and redirects are rejected. The connector retries a dropped control connection with delays from 0.5 to 8 seconds. A lost stream must be reopened by its client.

Optional Mac-only limits are `--ttl` in seconds, `--until` in Unix seconds, and `--max-bytes` across both directions. Without them the connector runs until revoked. Send SIGINT or SIGTERM to stop a process and close its links. SIGUSR1 emits process totals as JSON. These counters measure payload accepted for forwarding. They do not establish delivery, call length or audible speech.

## Protocol

Use a separate WSS connection per stream. Both clients must use the same lowercase hex Mac public key in their path. No URL query is permitted.

- `GET /<mac-public-hex>/phone` returns a 64-character lowercase hex nonce. Sign the UTF-8 bytes of `viv-proof-v1 <nonce> <service>` with the phone's Ed25519 private key. Reply once with `open <service> <lowercase-hex-signature>`. The only services are `page`, `call`, and `media`. Wait for text `ok` before sending binary data.
- `GET /<mac-public-hex>/mac` issues its own fresh nonce. Sign `viv-mac-v1 <nonce> <command>` with the Mac key and send `<command> <lowercase-hex-signature>`. Commands are `register <prefix> <phone-public-hex>` and `join <service> <slot>`. Each registration uses a new random 32-character hex prefix. A second control socket cannot replace an active registration.
- The broker appends fresh random hex to the registration prefix for each phone challenge. It checks the proof before forwarding `<service> <slot> <nonce> <signature>` to the Mac. The Mac independently checks the signature, prefix, and single-use nonce before opening a local port. Both peers receive `ok` only after a matching Mac join. Each stream then accepts nonempty binary messages up to 64 KiB from the phone and 32 KiB from the Mac.

## Limits and recovery

The service allows **60,000,000,000 binary payload bytes per UTC calendar month** across all routes and both directions. Each payload is debited once before forwarding. A locked, checksummed counter prepays up to 1 MiB at a time and syncs before use. A restart loses unused prepaid bytes. How much each Mac and each address has used is counted in memory only, under a mark made new at every start: no Mac's key and no address is stored or logged, and a restart counts anew. A cap lowered below what is already used waits for the next month. An exhausted allowance rejects new phone streams and further payloads until the next UTC month. A missing counter in an existing state directory, damaged record, clock rollback, concurrent worker, or failed reservation blocks service. A missing or replaced entire persistent volume cannot be distinguished from a first installation. Verify mount continuity at deployment.

The payload cap excludes transport headers, control frames, failed requests, ingress, hosting and other platform charges. It cannot guarantee a monetary ceiling. Use independent billing alerts and provider-side ingress limits where available.

Each route permits 24 paired or pending streams. Control and phone handshakes use separate token buckets with a burst of 48 and a refill of six per second. One internet address has a burst of 128, 16 per second, and 256 of the connections, so one caller cannot shut the others out, while the many homes a provider can put behind one address still fit; an IPv6 home counts as its /56. All homes together have two more budgets. Homes whose Mac has proven its key since the relay started (every listed Mac counts as proven) share a burst of 1,024 and 128 per second, eight times one address. All others, random keys included, share a burst of 256 and 64 per second, twice and four times one address, so a burst of random keys cannot use up what proven homes need. That budget is smaller because an unanswered handshake can hold a route for 5.5 seconds: at the most 608 of the 1,024 routes. The address is read from `Client-IP`, which Azure App Service writes itself, over whatever a caller sent. Behind another ingress, have it set that header the same way: without it nothing is counted by address, two of them or one that is no address is refused with 403, and if callers can write it the counts mean nothing. Many addresses together can still fill an open relay: four of them can keep new homes out with random keys, or hold all 1,024 routes with registered keys of their own, and eight can use up the proven homes' handshakes. This separation wears down: every key that has signed once counts as proven, and the relay keeps only a short mark of each, so within hours one address with keys of its own can make most random keys count as proven until the relay starts again. After a restart every home is new until its Mac has registered. List your Macs in `MAC_PUBS` when that matters. At most 2,048 WebSockets can be active: 1,024 waiting Macs, and about 170 phones in use at once with three streams each. The broker raises its own open-file limit to fit them; give it a hard limit of at least 2,112. Calls reach the host's processor before that limit: on a fast desktop, 50 calls at once took a quarter of one core. A small host carries fewer; watch its processor. Failed authentication consumes temporary capacity. It never removes an allowlist entry. The Mac ignores an offer that is malformed, forged, replayed or beyond the 24 streams; its running streams go on. Once its replay set holds 65,536 entries, the registration renews at the first offer that finds no stream open, and that phone dials again. Until then it takes up to 262,144, then ignores new offers.

## Local verification

The tests run in the folder that `prepare.py` makes (see **Build and verify**), not in the checkout. There, in a Python 3.13 environment, install `requirements.txt`, then run `python -B -m unittest -v test_service`. The suite creates synthetic keys, local TCP endpoints and a TLS certificate under a temporary test directory. It exercises actual broker and connector CLI processes. All network listeners are loopback only.

For a manual local TLS broker, set `MAC_PUBS` and use a fresh private local quota directory and a test certificate.

```sh
python -B broker.py --bind 127.0.0.1 --port "$PORT" \
    --local-quota "$QUOTA_TEST_DIR" --cert "$TEST_CERT" --key "$TEST_TLS_KEY"
```
