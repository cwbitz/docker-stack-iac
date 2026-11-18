# eSIM Gateway — Runbook

Acceptance testing, profile writing, switching, and failure diagnosis. Every command runs on the gateway host; substitute the card/line you are working on.

## Acceptance test

Run on arrival, before payment confirmation. Ten minutes, no carrier involvement.

### 1. Card is a real SGP.22 eUICC

```bash
pcsc_scan                      # reader visible?
lpac chip info
```

| Field in the JSON | Read it as |
|---|---|
| `eidValue` | Card identity. Compare the first 8 digits against the [EID ledger](selection.md#eid-prefix-ledger) — this is the only reliable way to confirm what you bought |
| `EUICCInfo2.rspCapability` | Must contain `additionalProfile`, or no new profile can be installed |
| `EUICCInfo2.freeNonVolatileMemory` | Real free space. Divide by 40 KB for a realistic profile count; vendor "460K / 15 profiles" claims are the optimistic end |
| `EUICCInfo2.svn` / version fields | COS revision — log it, compare against the vendor's changelog |

Do not decode the ATR by hand. Its historical bytes are vendor-private; compare the whole string against the vendor's published value if one exists (sysmo publishes `3B9F96803F87828031E073FE211F574543753130136502` for the C2G).

### 2. Card is empty or as expected

```bash
lpac profile list
```

An empty list on a new card is normal. A profile you did not install is a reason to stop.

### 3. Module exposes the card

```bash
ls /dev/ttyUSB* /dev/cdc-wdm*
LPAC_APDU=qmi lpac chip info
lpac driver apdu list
```

`chip info` over QMI must return the same EID as the reader did. If it does not, the module is not passing APDUs — fix that before blaming the card.

### 4. Module identifies itself

```bash
mmcli -L
mmcli -m 0 --command='ATI'        # expect the Quectel model string
```

ModemManager must be **stopped** on the host when the container owns the device; it is used here only for out-of-band checks before the container starts.

## Writing a profile

The write is identical on both transports: `ES10b.LoadBoundProfilePackage` feeds the bound profile package to the card in segments, and the card builds a new ISD-P from it. Only the APDU pipe differs — CCID through a reader, QMI or AT through a module. Nothing of the profile is stored on the host; it exists in memory for the length of the download.

### Choosing the APDU backend

| `LPAC_APDU` | Transport | Use |
|---|---|---|
| `pcsc` | PC/SC reader | batch writing, recovery, chip-info checks. Tried first when `LPAC_APDU` is unset |
| `qmi` | QMI UIM service | **steady state** — what the container uses |
| `mbim` | MBIM | modules exposing MBIM instead of QMI |
| `at` | `AT+CCHO`/`CCHC`/`CGLA` — managed logical channel | reads only |
| `at_csim` | `AT+CSIM` — unmanaged raw APDU | reads only |
| `uqmi` | OpenWrt's `uqmi` CLI | OpenWrt hosts only |

`lpac driver apdu list` prints the device variable the build expects. The knobs that matter here:

| Variable | Default | Meaning |
|---|---|---|
| `LPAC_APDU_QMI_DEVICE` | `/dev/cdc-wdm0` | QMI control channel |
| `LPAC_APDU_QMI_UIM_SLOT` | `1` | multi-slot modules, numbered from 1 |
| `LPAC_APDU_AT_DEVICE` | `/dev/ttyUSB0` | serial port for the AT backends |
| `LPAC_CUSTOM_ISD_R_AID` | `A0000005591010FFFFFFFF8900000100` | only for a card that does not answer on the default |
| `LPAC_CUSTOM_ES10X_MSS` | `120` | max bytes per ES10x APDU segment (6–255) |

**Never provision through `at` or `at_csim`.** Upstream labels the AT backend demo-only: its response window is about 300 ms, which a profile install does not fit into, so `download` and `delete` fail intermittently. Use it to look at a card, never to write one. The `+CME ERROR: 3` it returns is a module-internal restriction, not a card fault.

### TLS verification is off by default

`LPAC_HTTP_SSL_VERIFY` defaults to `false`, so lpac accepts any certificate the SM-DP+ presents unless told otherwise. On a path that installs an operator identity onto a card, verify it explicitly and pin the GSMA bundle:

```bash
LPAC_HTTP_SSL_VERIFY=true \
LPAC_HTTP_TRUST_STORE=/etc/ssl/gsma-ci-bundle.pem \
lpac profile download -a 'LPA:1$<sm-dp+>$<matching-id>'
```

The bundle is published at `euicc-manual.osmocom.org/docs/pki/ci/bundle.pem`. Without it, TLS interception on that hop can install a profile the carrier never issued.

### Through the reader

```bash
lpac profile download -a 'LPA:1$<sm-dp+>$<matching-id>'
```

Single-quote the activation code: `$` is a shell expansion character.

### Through the module (no card removal)

```bash
LPAC_APDU=qmi lpac profile download \
  -a 'LPA:1$<sm-dp+>$<matching-id>' \
  -i <15-digit-imei>
```

Both paths produce the same result; the QMI path is what the container uses in steady state.

The download logs a progress sequence — `es10b_get_euicc_challenge_and_info` → `es9p_initiate_authentication` → `es10b_authenticate_server` → `es9p_authenticate_client` → `es8p_metadata_parse` → `es10b_prepare_download` → `es9p_get_bound_profile_package` → `es10b_load_bound_profile_package`. **Where it stops tells you who refused**:

| Last step reached | Meaning |
|---|---|
| `es10b_get_euicc_challenge_and_info` | card/module path problem — nothing reached the server |
| `es9p_initiate_authentication` | activation code wrong, or card certificate/EID rejected |
| `es9p_authenticate_client` | eUICC certificate not accepted (or TLS to the SM-DP+ broken) |
| `es8p_metadata_parse` | profile issued for a different EID/IMEI, or already installed |
| `es10b_load_bound_profile_package` | card-side write failure — space, or COS incompatibility |
| `success` | installed; still need to enable it |

A TLS failure at `es9p_initiate_authentication` (`HTTP transport failed`) is an HTTP-layer problem on the host: a libcurl built against a TLS stack that cannot negotiate with that SM-DP+, or — once `LPAC_HTTP_SSL_VERIFY` is on — a certificate the trust store does not accept.

## Enabling, disabling, switching

```bash
lpac profile list                        # note ICCID and profileState
lpac profile enable <ICCID>               # ICCID without trailing F padding
```

After a switch, the module must re-run card power-up before the new profile is used:

```bash
echo -e 'AT+CFUN=1,1\r' > /dev/ttyUSB<AT-port>
```

or power-cycle the module over USB. Skipping this is the most common "the profile is installed but the line is dead" cause. On some modules a target profile is simply never initialised after a hot card swap (`euicc_init` errors until reset).

Notes:

- **Only one profile is active.** This is a spec limitation, not a configuration choice.
- Some COS revisions need a retry with AID instead of ICCID, or an explicit refresh flag (`lpac profile enable <AID|ICCID> 1`). Known on Eastcompeace-derived cards.
- Switching drops the line. Do not schedule switches on a line that is mid-authentication.

## IMEI declaration

There are two entirely different operations, and only one of them is safe and reversible:

| Operation | What changes | Risk |
|---|---|---|
| **Declare** an IMEI at profile download (`lpac -i`, or `#<IMEI>` appended to an activation code in ESTKme's STK/Cloud Enhance flow) | Only the `deviceInfo` field sent to the SM-DP+ | Low, reversible — the module keeps its real IMEI |
| **Rewrite** the module's IMEI (AT command, NV/EFS edit) | The baseband's stored identity, visible to the network | High, may brick the module, and is criminal in some jurisdictions |

SGP.22 does not bind a device identity to the eUICC: the IMEI is supplied by the LPA, unauthenticated, and the eUICC authenticates only itself. So the download request can carry any syntactically valid IMEI — which is exactly why carriers treat it as a weak signal and layer allow-lists on top.

For this deployment, **always declare, never rewrite**. Declaring is enough to get past a TAC allow-list and it leaves the hardware untouched.

Legal boundary: the UK's Mobile Telephones (Re-programming) Act 2002 makes changing an IMEI — and possessing equipment for doing so — an offence; other jurisdictions have their own rules. Use declared IMEIs only on hardware you own and lines you control. Do not use a declared IMEI to impersonate a real device (that creates an IMEI collision that can get a whole model range blocked), to evade billing, or on networks you are not authorised to test.

## Failure decision tree

```
Line cannot receive OTP
│
├─ Is the profile installed?            lpac profile list
│  └─ no → provisioning problem
│     ├─ Does another carrier's profile install on the same card?
│     │  ├─ yes → carrier-side gate (EID/IMEI/code) → go to "Provisioning refused"
│     │  └─ no  → card-side problem
│     │     ├─ another card works in the same module? → card at fault
│     │     └─ no card works                    → module APDU path at fault
│     └─ Provisioning refused
│        ├─ rejected before es9p_initiate_authentication → check activation code
│        ├─ rejected at es9p_authenticate_client         → certificate chain
│        ├─ rejected at es8p_metadata_parse               → EID/IMEI binding
│        └─ rejected by the carrier's web/app flow        → EID prefix or TAC allow-list
│
└─ Is the profile enabled and the line registered?
   ├─ no  → AT+CFUN=1,1, re-check; profile state after reset
   ├─ yes → radio problem, not a card problem
      ├─ no data            → APN / band / antenna
      ├─ data but no SMS    → SMS over NAS / carrier provisioning
      └─ SMS but no VoWiFi  → IMS registration; device model may be rejected
```

Rule: **certificate → EID → IMEI → radio.** Each layer's failure is distinguishable by *what installed where*, so isolate by swapping one variable at a time — a known-good card into the suspect module, then the suspect card into a known-good module.

## Carrier acceptance test

Run once per carrier, on a spare line, and record the result. Compatibility claims are worthless without this table filled in.

| Field | Value |
|---|---|
| Carrier / plan | |
| Date | |
| Card (model, EIN, full EID) | |
| Module + firmware | |
| Declared IMEI (TAC) | |
| Activation channel (web / app / code) | |
| Result | download ok / refused / installed-not-attached / attached-no-SMS / attached-no-VoWiFi |
| Refusal message or error step | |
| Notes (region, KYC, IP) | |

Failure modes mean different things:

- **Refused at download** → the card's identity was rejected. Change EID prefix or declared IMEI, not the module.
- **Installed but never attaches** → the profile is fine, the radio or band plan is not.
- **Attaches, no SMS** → carrier-side provisioning; usually needs the profile's SMS service activated.
- **Attaches, SMS works, VoWiFi does not** → IMS rejects the device identity; see the knobs below.

### Three identity knobs, not one

`mdd-sim-gateway` exposes three separate device identities. A carrier can reject on any of them, and each rejection looks different.

| Knob | Where it is sent | Failure it fixes |
|---|---|---|
| download IMEI (`lpac -i`) | `ES9+.InitiateAuthentication` → `deviceInfo.imei` | refusal at `es9p_initiate_authentication`; `es8p_metadata_parse` when the profile is bound to an EID |
| `SWU_IMEI` / `SWU_IMEISV` | the ePDG's `DEVICE_IDENTITY` request during EAP-AKA | `IMEI_NOT_ACCEPTED (11005)` |
| SIP `user_agent` | the `REGISTER` User-Agent header | IMS `403` after USIM authentication already succeeded |

The middle one is easy to miss: the IMEI a carrier sees **during VoWiFi** is not the one `lpac` sends at download. The last one is not the IMEI at all — some IMS whitelist the User-Agent, so a perfectly correct IMEI changes nothing.

### EID versus IMEI

Two bindings, and only one of them is adjustable from here.

| Binding | Set by | Adjustable from the gateway |
|---|---|---|
| **IMEI** (device eligibility) | the carrier's record at order time | yes — declare the same IMEI at download |
| **EID** (cryptographic target) | the profile is issued for one EID | no — the carrier must re-issue against this card's EID |

An eSIM already active on a phone cannot be extracted: it lives on that phone's eUICC. Ask the carrier for a new issuance against **this card's EID**, and declare the phone's IMEI only to satisfy the eligibility check. Read the failure position: `es8p_metadata_parse` means the profile targets a different EID; `es9p_authenticate_client` is the certificate chain.

### VoWiFi and SMS over IP

Two separate capabilities. The second one decides whether an OTP line survives with no cellular coverage at all.

```bash
# 1. take cellular out of the picture
#    disable 4G, then enable airplane mode on the line
# 2. enable VoWiFi and watch the diagnostics in order
#    SWu connected -> USIM authentication -> IMS registered
# 3. from another phone, text this line
# 4. send one SMS from the line (the balance/keep-alive page sends a real, billed SMS)
```

| Observation | Meaning |
|---|---|
| stalls before `SWu connected` | ePDG unreachable — DNS, country exit, or UDP 500/4500 blocked |
| `SWu` fine, IMS `403` | User-Agent or device-model whitelist — change `user_agent`, not the IMEI |
| `PLMN_NOT_ALLOWED (11011)` | the carrier refuses the device/entitlement after EAP-AKA |
| IMS registered, inbound SMS never arrives | **no SMSoIP** — SMS is not carried over IMS, so the line needs cellular |
| inbound works, outbound fails | SMS over IP partially enabled, or the plan blocks MO SMS |

Record both answers per carrier. "VoWiFi works" without "SMSoIP works" is not enough for a line whose only path is the tunnel.

## Recovery

**Card no longer visible to Android after a profile switch.** Some cards let a downloaded profile override the ARA-M record. The card is not dead — read it with the PC/SC reader and delete the offending profile.

**Module stops enumerating after a hot swap.** Reset the module (`AT+CFUN=1,1`) or cycle USB power. Do not re-seat the card while the module is powered if you can avoid it; insert with the module down.

**`SCardListReaders() failed` with an 8-digit code.** Translate the code before anything else: `80100069` card not seated, `80100066` no response (clean the contacts), `8010002E` communication error, `8010000F` not an eUICC or the wrong reader selected (use `lpac driver apdu list` and set the interface).

**A profile was deleted by mistake.** It is gone, and the activation code is normally single-use. Re-issue from the carrier (new eSIM/QR) and record what happened — this is the failure mode that makes "a spare is a second number, not a copy" matter.

**A card is suspected of exposing keys.** If it has been handled by untrusted software or physically accessible to third parties, rotate the number and retire the card. Profiles carry `Ki`/`OPc`; a card whose COS is known-vulnerable (e.g. pre-mitigation Kigen CardOS) should not hold a number you care about.

## Maintenance

- Log `lpac chip info` for every card on arrival and after any firmware-level change; keep EID, EIN, capacity and ATR in the CMDB.
- Re-check vendor changelogs when adding a line: card COS revisions have fixed real compatibility bugs (profile-switch failures on specific basebands, MediaTek first-use detection).
- Keep one reader and one spare card that are **known-good against a real carrier**. Without them every incident starts from zero.
