# eSIM Gateway

A cellular receive-path for OTP/2FA: N removable eUICCs, one cellular module per line, driven by `lpac` from a container. This subsystem is **not** part of `playbooks/site.yml` — it documents a separate gateway host (a VM on a hypervisor with USB passthrough), and nothing here is rendered or deployed by this repository's roles.

## Scope

- **In scope**: eUICC card selection, reader/module selection, profile download and switching, acceptance testing, failure diagnosis.
- **Out of scope**: the gateway application itself (`mdd-sim-gateway`), the hypervisor and USB passthrough setup, carrier account registration, billing.
- **Non-goal**: guaranteeing that a given carrier accepts a given card. No card vendor can promise that (see [selection.md](selection.md#carrier-acceptance-risk)).

## Architecture

```
line 1..N:   eUICC (4FF) ── ISO 7816 ── LTE module ── USB ── gateway host
                                             │
                                    APDU passthrough (QMI UIM / AT+CSIM)
                                             │
                                        lpac (container)

reader:      1 × PC/SC reader ── USB ── gateway host        (recovery + batch writing only)
```

Three properties drive every design decision:

1. **No MEP.** `lpac` implements SGP.22 v2.2.2; cellular modules in this class expose one active USIM. One number online = one eUICC + one module. Capacity on a card buys *spares*, never *concurrency*.
2. **One APDU path is enough.** The module already carries APDUs to the card, so profiling works with the card left in the module (`LPAC_APDU=qmi`). The reader is a fallback, not a per-line requirement.
3. **Switching a profile drops the line.** Enabling/disabling a profile and re-seating a card both require the module to re-run its card power-up sequence (`AT+CFUN=1,1` or a USB reset). There is no seamless switch.

### When cellular is required

The module is not a given — what it is for depends on how the carrier delivers SMS.

| Path | Radio needed | Why |
|---|---|---|
| VoWiFi call | **no** | IMS over the host's IP; the SWu tunnel carries SIP and RTP |
| SMS over IP (SMSoIP) | **no** | the same tunnel |
| SMS over NAS (SGs) | **yes** | the message arrives on the signalling plane of an attached line |
| eSIM profile download | **no**, when a reader is attached | ES9+ is HTTPS from the host; the card is reached over PC/SC |
| 4G data / backup WAN | **yes** | that is what the radio is for |

Decision order:

1. **Does the carrier carry SMS over IMS?** Test it — the procedure and its interpretation are in [runbook.md](runbook.md#carrier-acceptance-test). If it does, a reader plus the wired network carries calls *and* OTP with no radio at all.
2. **If it does not**, the module is mandatory for OTP, and the critical path becomes band coverage, antenna placement, and the shielding of whatever encloses the host.
3. **Profile download never needs the radio when a reader is attached.** `lpac` runs with `LPAC_APDU=pcsc` and reaches the SM-DP+ over the host's own TCP/IP stack.

Consequence: "one module per line" is a decision, not a requirement. It is the right call when the carrier has no SMSoIP or when a data fallback is wanted; it is hardware with no job when the carrier does.

The application side runs in containers with `/dev/ttyUSB*`, `/dev/cdc-wdm*` and `/dev/bus/usb` passed through, on an internal port behind the edge's `chain-private@file`. ModemManager must be disabled on the host — it claims the same QMI devices and will fight the container.

## Three identities

Everything that fails in this subsystem fails at one of three layers. Keep them separate when diagnosing.

| Layer | Identifier | Who controls it | How it is checked | Fix |
|---|---|---|---|---|
| **Device** | IMEI (15 digits, TAC in the first 8) | baseband NV storage, i.e. the module vendor | carrier activation flow, SM-DP+ `deviceInfo`, EIR/attach, IMS headers | declare a different IMEI at profile download (`lpac -i`) — see [runbook.md](runbook.md#imei-declaration) |
| **Card** | EID (32 digits, EIN in the first 8) | the eUICC's COS | EID prefix allow-list, full-EID block-list, SM-DP+ provisioning | buy a card whose EIN is accepted; or a card that can present a virtual EID |
| **Certificate** | eUICC certificate chain | the EUM's GSMA CI enrolment | SM-DP+ verifies the chain before issuing a profile | buy a card with real GSMA CI material |

Decision order when a line cannot be provisioned:

1. Does the **certificate chain** verify? (failure is global — every carrier, every line)
2. Is the **EID prefix** on the carrier's allow-list? (failure is per-carrier)
3. Is the **TAC/IMEI** acceptable? (failure is per-carrier, and is the one you can change cheaply)
4. Is the profile installed but the **line not registering**? Then it is no longer a provisioning problem — go to attachment/IMS, not to the card.

Rule of thumb: **certificate → EID → IMEI → radio**. Never debug them in parallel.

## Glossary

Terms from GSMA RSP, ISO 7816, cellular and card manufacturing. Grouped by where you meet them.

### Provisioning and specification

| Term | Expansion | Note |
|---|---|---|
| **SGP** | — | Not an expandable acronym. GSMA document-series prefix: SGP.02 (M2M RSP), SGP.21 (RSP architecture), SGP.22 (RSP technical spec), SGP.23 (test spec), SGP.26 (test PKI) |
| **RSP** | Remote SIM Provisioning | The download/install/enable/delete flow |
| **eUICC** | embedded Universal Integrated Circuit Card | A UICC that hosts eSIM profiles |
| **EUM** | eUICC Manufacturer | Card/chip maker: Eastcompeace, Thales, IDEMIA, G+D, Kigen |
| **LPA** | Local Profile Assistant | Software managing the eUICC (`lpac`, `EasyEUICC`, the OS-built-in one) |
| **lpac** | — | The project's own description: "C-based eUICC LPA". Cross-platform CLI |
| **SM-DP+** | Subscription Manager – Data Preparation **Plus** | The carrier's profile server |
| **SM-DS** | Subscription Manager – Discovery Server | Optional deeper-lookup service; `lpac profile discovery` queries it |
| **SM-SR** | Subscription Manager – Secure Routing | The M2M-era equivalent of the DP+/DS split (SGP.02). Not used by `lpac` |
| **M2M** | Machine-to-Machine | The SGP.02 provisioning world (fixed SIMs, SM-SR). Distinct from the consumer SGP.22 world this gateway lives in |
| **TS** | Technical Specification | A 3GPP/ETSI document number, e.g. TS 27.007 (AT commands), TS 31.102 (USIM), TS 33.501 (5G security) |
| **MEP** | Multiple Enabled Profiles | SGP.22 v3.0 feature, multiple profiles active at once. Not used here |
| **ISD-R** | Issuer Security Domain – Root | The eUICC security domain every LPA operation selects first |
| **ISD-P** | Issuer Security Domain – Profile | One per installed profile; its AID varies per profile |
| **ECASD** | eUICC Controlling Authority Security Domain | Holds the eUICC private key and certificate |
| **PPR** | Profile Policy Rules | Rules carried in a profile the eUICC must enforce |

### Certificates and identifiers

| Term | Expansion | Note |
|---|---|---|
| **GSMA** | GSM Association | Specification body |
| **CI** | Certificate Issuer | GSMA-accredited root CA (operated by DigiCert / WISeKey) |
| **CI Key ID** | Certificate Issuer Key Identifier | Hash of the root public key, used to check a chain |
| **EID** | eUICC Identifier | 32 digits, immutable per SGP.22 |
| **EIN** | eUICC Identification Number | The first 8 digits of the EID; identifies the EUM |
| **IMEI** | International Mobile Equipment Identity | 15 digits; TAC(8) + serial(6) + check(1) |
| **TAC** | Type Allocation Code | First 8 digits of the IMEI: 2-digit reporting body + 6-digit model code |
| **ICCID** | Integrated Circuit Card Identifier | Up to 20 digits; identifies a *profile*, not a card |
| **SAS-SM / SAS-UP** | Security Accreditation Scheme – Subscription Management / UICC Production | GSMA audits of profile servers and card production lines |

### Subscriber identity and authentication

What a downloaded profile actually contains, and what every attach authenticates with. This is the layer that keeps working after provisioning and that nothing in the eUICC/IMEI space can influence.

| Term | Expansion | Note |
|---|---|---|
| **U(SIM)** | Universal Subscriber Identity Module | The 3G/4G/5G application on a UICC: holds the IMSI and the keys and runs AKA. A downloaded profile installs one |
| **ISIM** | IP Multimedia Services Identity Module | The IMS application used for VoLTE/VoWiFi; usually delivered inside the same profile |
| **IMSI** | International Mobile Subscriber Identity | Identifies the *subscriber*, not the phone number. MCC + MNC + MSIN, max 15 digits, stored in `EF_IMSI` |
| **MSISDN** | Mobile Station ISDN Number | The phone number. Mapped to the IMSI on the carrier side; never stored on the card |
| **MCC** | Mobile Country Code | First 3 digits of the IMSI (234 UK, 310–316 US, 454 HK, 262 DE, 204 NL) |
| **MNC** | Mobile Network Code | Next 2–3 digits; identifies the network within the country |
| **SUPI** | Subscription Permanent Identifier | 5G's name for the permanent subscriber identity; the IMSI is one form of it |
| **SUCI** | Subscription Concealed Identifier | The SUPI encrypted with the home network's public key (TS 33.501). The card needs SUCI capability or 5G SA attach can fail |
| **AKA** | Authentication and Key Agreement (TS 33.102; 5G in TS 33.501) | The mutual authentication and key agreement at every attach. Once a profile is installed this is the **only** authentication on the line |
| **RAND** | RANDom challenge | 128-bit nonce the network sends |
| **AUTN** | AUTHentication tokeN | Proves the network is genuine; the card verifies its MAC before answering |
| **RES** | RESponse | The value the card computes and returns; the network compares it |
| **CK** | Cipher Key | Derived confidentiality key |
| **IK** | Integrity Key | Derived integrity key |
| **KAUSF** | K_AUSF, the AUSF key | 5G anchor key derived by the card; the 5G counterpart of the CK/IK pair |
| **Ki** | subscriber authentication Key | 128-bit, shared between the card and the AuC/UDM. Never leaves either side |
| **OPc** | Operator variant Parameter, derived | `OPc = AES-CMAC(Ki, OP)`; stored on the card instead of OP and consumed by Milenage |
| **Milenage** | — | Not an acronym. The 3GPP algorithm set on AES-128 (TS 35.205–208) |
| **TUAK** | — | Not an acronym. The second 3GPP algorithm set (TS 35.231), 256-bit capable, an alternative to Milenage |
| **HLR** | Home Location Register | 2G/3G subscriber database; in 5G largely absorbed by the UDM |
| **AuC** | Authentication Centre | Holds Ki/OPc and generates authentication vectors |
| **UDM** | Unified Data Management | The 5G core function combining HLR and AuC responsibilities |
| **EF_IMSI** | Elementary File – IMSI | The file inside the USIM holding the IMSI. **EF** = Elementary File (ISO 7816-4 / TS 31.102) |

### Card form factors and internals

| Term | Expansion | Note |
|---|---|---|
| **UICC** | Universal Integrated Circuit Card | The card itself — the standard name for "SIM card" |
| **SIM** | Subscriber Identity Module | The 2G application; also used loosely for the whole card |
| **iSIM / iUICC** | integrated SIM / integrated UICC | SIM function integrated into the SoC. No card, no external APDU path, no swappable identity — none of the techniques in this document apply |
| **COS** | Card Operating System | Kigen CardOS, ESTKme COS, Eastcompeace's own COS |
| **AID** | Application Identifier (ISO/IEC 7816-5) | Selects an application on the card |
| **ARA-M** | Access Rule Application – **Master** | Card-side rule mapping *Android app signature hashes* to ISD-R access. Irrelevant to `lpac`, which uses no OMAPI |
| **OMAPI** | Open Mobile API | Android's channel from apps to a secure element |
| **APDU** | Application Protocol Data Unit | The command/response unit |
| **SE** | Secure Element | 双 SE = two independent secure elements in one card, each with its own EID |
| **ATR** | Answer To Reset (ISO/IEC 7816-3) | Card fingerprint; historical bytes are vendor-private, never decode by hand — compare the whole string |
| **CC / EAL5+** | Common Criteria (ISO/IEC 15408) / Evaluation Assurance Level 5 augmented | Security evaluation grade |

### Readers and host

| Term | Expansion | Note |
|---|---|---|
| **PC/SC** | Personal Computer / Smart Card | Host ↔ reader API |
| **CCID** | Chip/Smart Card Interface Devices | USB device class for readers. `lpac`/OpenEUICC need standard CCID + T=0 |
| **CT-API** | Card Terminal API | Older German reader API, usually a wrapper over PC/SC |
| **EMV** | Europay + Mastercard + Visa | Payment card standard (now EMVCo) |
| **PBOC** | People's Bank of China | Chinese financial IC card standard (UnionPay) |
| **CAC / PIV** | Common Access Card / Personal Identity Verification | US government smart ID cards (FIPS 201) |
| **MTBF** | Mean Time Between Failures | Reliability figure |
| **CMDB** | Configuration Management Database | Asset ledger; the EID ledger lives here |

### Cellular

| Term | Expansion | Note |
|---|---|---|
| **MSM** | Mobile Station Modem | Qualcomm's legacy modem/SoC brand |
| **QMI** | Qualcomm MSM Interface | Module control protocol; carries APDU over its UIM service |
| **uqmi** | — | OpenWrt's QMI command-line client (a tool name, not an acronym) |
| **cdc-wdm** | CDC = Communications Device Class; WDM = Wireless Device Management | Linux driver `cdc_wdm`; `/dev/cdc-wdm0` is the *control* channel |
| **AT / CFUN** | ATtention (Hayes) / 3GPP TS 27.007 "+CFUN – Set phone functionality" | `AT+CFUN=1,1` = full functionality + immediate reset |
| **CSIM** | Two meanings: (a) CDMA Subscriber Identity Module; (b) `AT+CSIM` = Generic SIM Access | (a) is a card application, (b) is raw APDU passthrough. Different things |
| **GCF / PTCRB** | Global Certification Forum / PCS Type Certification Review Board | Device certification schemes (global / North America) |
| **EIR** | Equipment Identity Register | Network-side IMEI black/grey list |

## Known limits

- **Single active profile per card.** Switching requires a module reset; expect a multi-second outage and a fresh network attach.
- **Activation codes are single-use.** A card is not backed up by copying. A "cold spare" is a *second number*, not a copy of the first.
- **IMEI is self-declared at download.** SGP.22 binds no device identity to the eUICC; the value comes from the LPA. See [runbook.md](runbook.md#imei-declaration).
- **Provisioning is one-shot.** After install the line authenticates with AKA only; the card's EID/IMEI are not re-verified per session. Device identity is still observable elsewhere (EIR, IMS).
- **No vendor guarantees carrier acceptance.** A card can be a perfectly valid SGP.22 eUICC and still be refused by one carrier's activation flow.

## Documents

| Doc | Covers |
|---|---|
| [selection.md](selection.md) | Card / reader / module matrices, EID prefix ledger, vendor backgrounds, carrier-risk model |
| [runbook.md](runbook.md) | Acceptance test, writing and switching profiles, failure decision tree, recovery |
