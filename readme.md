What are these machines?

HMI - Human Machine Interface, aka. the operator's console. When the operator clicks "set pump to 50%", the HMI sends a command over the network telling the PLC to write 50 to the pump speed register.

PLC - Programmable Logic Controller. Computer wired to motors, valves, sensors. Holds state in registers.

Simulation: HMI -> sends commands -> PLC -> changes registers

A protocol is just an agreed format for messages so both sides understand each other. Like agreeing that an envelope always has "recipient, then sender, then message" in that order. Your protocol.py defines that envelope: "a message is always transaction_id, then function_code, then register, then value." Both HMI and PLC follow the same rule, so they can read each other.


The foundational model of all cybersecurity — the CIA triad:

1. Confidentiality — can an outsider read the message? (secrecy)
2. Integrity — can an outsider change the message without being caught? (tampering)
3. Availability — is the system up and responsive when needed?

Plus two more that matter here:
- Authentication — is the sender really who they claim to be?
- Freshness / anti-replay — is this a new message, or an old one someone recorded and is re-sending?

unsecured protocol fails: integrity, authentication, freshness
secured version fixes integrity, authentication, freshness

Attacker's position: from HMI to PLC the attacker places a device, the message passes through it
"mitm_attack.py" simulates being in that spot, acting as a proxy the HMI unknowlingly talks to.

Mitm attack: the HMI talks to the proxy instead, and the proxy modifies the value of the pump on its way to the PLC

Replay attack: attacker doesnt need to understand or change the message, it just needs to record a valid one and send it again later.

In project: capture the bytes of one legitimate "open valve" command. An hour later you re-send those exact bytes. The PLC sees a perfectly valid message and opens the valve again — because the protocol has no sense of time or novelty. Every message looks fresh. (Real-world analogy: recording the radio code that opens a garage door, then replaying it.)

Two defenses, each killing one weakness:

1. HMAC — defeats tampering & forgery (MITM).
   HMAC = a keyed fingerprint of the message. The HMI and PLC share a secret key. The HMI computes HMAC(key, message) and attaches it. The PLC recomputes it on arrival and checks they match.
   - Attacker changes the message? The fingerprint no longer matches → PLC rejects it.
   - Attacker tries to forge a new fingerprint? They can't — they don't have the key.
   - This gives you integrity + authentication at once. (It's a hash with a secret, which is why your spec says "hashing or encryption.")
2. Nonce or timestamp — defeats replay.
   Add a "freshness token" to each message:
   - Nonce = a number used once. PLC remembers nonces it has seen; a repeat → reject.
   - Timestamp = the time the message was made. PLC rejects anything too old.
   - Replayed message carries an old nonce/timestamp → PLC rejects it.
   - Crucial detail: the freshness token must be inside what the HMAC covers, so the attacker can't just swap in a fresh-looking timestamp — that would break the fingerprint.

So the secured message = [the command] + [freshness token] + [HMAC over all of it]. MITM edits → HMAC fails. Replay → freshness fails. Both attacks now bounce off.


## MITM attack — implemented (mitm_attack.py)

The proxy sits on the path between HMI and PLC. To the HMI it looks like the PLC (the HMI connects to it); to the PLC it looks like the HMI (it opens its own connection to the real PLC). Every 7-byte frame passes through it, so it can read it (confidentiality fails) and rewrite it (integrity fails). The HMI and PLC never notice — the plaintext protocol has no fingerprint to check.

```
   ┌───────┐   :5020      ┌──────────────┐   :5021   ┌───────┐
   │  HMI  │─────────────▶│  MITM proxy  │──────────▶│  PLC  │
   │victim │◀─────────────│ tampers WRITE│◀──────────│       │
   └───────┘              └──────────────┘           └───────┘
```

The attack: every WRITE is forced to `TAMPER_VALUE` on its way to the PLC. The operator sets the pump to 50%, the pump actually goes to 100%.

Key detail — the victim HMI is never modified. The proxy binds the port the HMI already trusts (5020); the real PLC steps aside to 5021 via a new optional port argument on `plc_server.py` (`serve(port)`, default still 5020).

Run order (three terminals):

```
python plc_server.py 5021      # the real PLC, moved aside
python mitm_attack.py          # proxy: listen 5020, forward to 5021
python hmi_client.py           # unchanged victim, still points at 5020
```

To see the tamper fire, set the HMI's WRITE value to something other than 100 (e.g. value=50). The proxy logs `WRITE reg 1: 50 -> 100 (tampered)`, and the HMI's READ-back comes back 100 — the forged command was accepted with no way to tell it wasn't really from the HMI (integrity + authentication fail).

Two extensions:
- `forge_reply()` is currently pass-through, so a READ-back exposes the attack (console shows 100, not 50). Rewrite it to echo the operator's intended value back and the console lies completely while the pump runs at 100%.
- This is exactly the attack the HMAC defense has to defeat: once the message carries a keyed fingerprint, the PLC recomputes it, the tampered bytes don't match, and the write bounces.


## Replay attack — implemented (replay_attack.py)

Unlike the MITM, the replay attacker never reads, understands, or builds a message. It records one genuine frame and re-sends those exact bytes later. The PLC accepts the recording because the plaintext protocol has no sense of time or novelty: `plc_server.py` applies every WRITE unconditionally and remembers nothing, so a captured frame stays valid forever. (Analogy: recording the radio code that opens a garage door, then replaying it.)

Capture is a real sniff. The MITM proxy already sits in the path, so it saves the genuine pre-tamper WRITE frame to `captured_frame.bin` (`capture()` in `mitm_attack.py`). The replay script reads that 7-byte blob and sends it straight to the real PLC on a fresh connection — treating it as opaque, never decoding it to attack.

```
capture:  HMI ──▶ MITM proxy ──▶ PLC        proxy writes captured_frame.bin
replay:   replay_attack.py ─────▶ PLC        resends the recorded bytes
```

Run order (four terminals — the first three are the capture half):

```
python plc_server.py 5021      # the real PLC
python mitm_attack.py          # proxy on 5020 -> 5021, records captured_frame.bin
python hmi_client.py           # operator WRITE reg1=100 -> captured
python replay_attack.py 5021   # attacker replays the recording at the PLC
```

The script narrates the impact: it reads reg 1 (100), stages a safe state as if the operator closed the valve (reg 1 = 0), then replays the recording and reads reg 1 back as 100 — the valve reopened with no operator action. The PLC's ack even echoes the captured `transaction_id`, the tell-tale sign it is an old frame. (`captured_frame.bin` is git-ignored; it is a per-run artifact.)

This is the attack the freshness defense has to defeat: with a nonce or timestamp inside the HMAC, the replayed frame carries a stale token, the PLC rejects it, and the replay bounces.


<!-- 
          127.0.0.1:5020
   ┌──────────┐   TCP    ┌─────────────────────────────┐
   │   HMI    │─────────▶│         PLC server          │
   │ client   │◀─────────│                             │
   └──────────┘  7-byte  │  registers: dict[int,int]   │
                 frames  │  ┌───────────────────────┐  │
                         │  │ accept → recv_exactly │  │
                         │  │   → decode → handle   │  │
                         │  │   → encode → sendall  │  │
                         │  │   → loop              │  │
                         │  └───────────────────────┘  │
                         └─────────────────────────────┘ -->