# RAUS API, version 1

For anyone who wants to connect a program to a RAUS machine. There are two ways in, with the same requests, rights and events:

- **On the internet:** the machine calls your service and keeps the connection open. Nothing has to be opened in the owner's router.
- **At home:** your app calls the machine: `https://<machine>.local:8643/v1/...`

`openapi.json` lists every request. `example_service/service.py` is a small working service. To test without a machine: `python launch.py virtual`.

## Connect a service on the internet

1. Offer `https://your-service/.well-known/raus.json`:
   ```json
   {"name": "Your service", "socket": "wss://your-service/raus/link", "rights": ["status.read", "results.read"]}
   ```
   `socket` must be on the same host. `rights` is what you ask for; the owner can give less.
2. The owner types your address on the machine. It opens the WebSocket, and both sides say hello:

   | From | Message |
   |---|---|
   | machine | `{"type":"hello","api":"1.0","machine":"raus-…","name":"RAUS","public_key":"<base64>"}` |
   | service | `{"type":"challenge","nonce":"<new random text, 16 to 200 characters>","time":"<your time>"}` |
   | machine | `{"type":"proof","signature":"<base64>"}` |
   | service | `{"type":"unknown"}` for a new machine, or `{"type":"ready","after":<last seq you stored>}` |

   Check the signature (Ed25519) over this text, with your own address as the origin: `raus-link-v1\n<origin>\n<machine>\n<nonce>`. Also check that the machine id is `raus-` plus the first 16 hex characters of the SHA-256 of the public key. Store the key when connecting, and refuse the machine if it ever changes.
3. For a new machine: it sends `{"type":"pair","code":"ABCD-EFGH","expires_in":300}`. A **logged-in** user types that code on your website. Allow only a few attempts per user. Then answer `{"type":"paired","account":"<who typed it, shown to the owner>"}`.
4. The machine answers `{"type":"approved","rights":[…]}` or `{"type":"declined"}`, closes the connection and calls again. Now you answer `ready`.

After `ready` the machine sends `{"type":"online","seq":…,"missed":false,"rights":[…],"status":{…}}`. `missed: true` means that events you never got are already deleted: read `batches` instead.

**Requests from you:** `{"type":"request","request":"<your number>","method":"POST","path":"batches","body":{…}}`. Answer: `{"type":"response","request":"<your number>","status":202,"body":{…}}`. Pictures come as `content_type` and `base64`.

**Events:** `{"type":"event","event":{…}}`. Store first, then confirm with `{"type":"ack","seq":<seq>}`. After a break, everything after your last `after` is sent again. Ignore an `id` you already have. `batch.progress` has no `seq`: it is not repeated and needs no confirmation.

## Connect an app at home

1. The owner taps Connect > Phone or app at home. The screen shows a code for 5 minutes.
2. `GET /v1/pair` gives `salt` and `fingerprint`. The certificate is made by the machine itself, so check it: `fingerprint` must be the SHA-256 (hex) of the certificate's public key (SubjectPublicKeyInfo, DER). Store it, and refuse any other key later.
3. `POST /v1/pair` with `{"name":"My app","rights":[…],"proof":"…"}`:
   ```
   key   = scrypt(code without "-", salt from hex, N=16384, r=8, p=1, 32 bytes)
   proof = HMAC-SHA256(key, fingerprint of the certificate you really see) as hex
   ```
   So the code itself is never sent, and a fake machine in between is noticed.
4. Ask `POST /v1/pair/wait` with `{"ticket":"…"}` every 2 seconds until `state` is `approved`. The `key` is given once. Send it with every request: `Authorization: Bearer <key>`.
5. Live events: WebSocket `/v1/events?after=<seq>`.

## Rules for commands

- Every command has a new `id` (8 to 64 letters, digits, `-` or `_`). The same command sent twice is done once and gets the same answer.
- Over the internet, `batches` and `queue/next` also need `expires_at`, at most 60 seconds ahead. It is judged by your clock, from the `time` in your challenge.
- Unknown fields and values outside the limits are refused. Read the limits from `GET machine`.
- A start from outside begins with a 5-second countdown on the touchscreen.
- `external_ref` (up to 200 characters) and `metadata` (up to 2 kB) are yours. The machine only gives them back to you, never to other services.
- About 20 requests per second, at most 16 kB each.

Errors look like `{"error":{"code":"busy","message":"The machine is busy."}}`. Codes: `busy`, `not_calibrated`, `compressor_resting`, `machine_offline`, `remote_off`, `not_allowed`, `expired`, `out_of_range`, `invalid`, `unknown_profile`, `profile_not_ready`, `not_next`, `queue_empty`, `queue_full`, `id_used`, `not_found`, `too_many`.

## Rights and events

| Right | Requests | Events |
|---|---|---|
| `status.read` | `GET status, queue, profiles` | `machine.online`, `batch.countdown`, `batch.started`, `batch.progress`, `batch.cancelled`, `queue.changed`, `queue.waiting`, `profile.changed` |
| `results.read` | `GET batches, batches/{id}` | `batch.finished` |
| `pictures.read` | `GET batches/{id}/pictures, …/{picture}` | `pictures.ready` |
| `health.read` | `GET health` | `health.changed`, `error.raised`, `error.cleared` |
| `run.start` | `POST batches, queue/next` | |
| `run.stop` | `POST stop` (always works, even with remote control off) | |
| `queue.write` | `POST queue`, `PATCH, DELETE queue/{id}` (own batches only) | |
| `profiles.write` | `PUT, DELETE profiles/{id}` | |

## Bean profiles

A profile is what one kind of beans looks like, plus three settings: `strict`, `target_rate` and `stop_after`. `batches` and `queue` take the `id` of a profile; without one, the beans chosen on the machine are used. `settings` in a batch changes single values for that batch only.

The colour can only be taught at the machine, with real beans. A profile that you create with `PUT profiles/{id}` has `ready: false` until then, and `batches` answers `profile_not_ready`. The air pressure belongs to the machine and cannot be changed from outside.

If the first 100 beans look clearly different from the profile, the machine stops: `batch.finished` with `outcome: "failed"` and `reason: "wrong_profile"`. The owner can continue at the machine. That is a new batch with the same `external_ref`.

`removed` counts everything the machine blew out, including a few good beans. `weight_g` is always empty for now. Pictures stay on the machine for 30 days, or less if its storage fills up.

New versions only add fields and events. Ignore what you do not know.
