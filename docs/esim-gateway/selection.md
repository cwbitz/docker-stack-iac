# eSIM Gateway — Selection

Card, reader and module selection for the OTP receive path, plus the vendor background and the carrier-risk model that decides whether a purchase works. Prices are RMB unless stated; they are estimates from the retail channel named in the row, not quotes.

Everything below was checked against vendor documentation in **2026-11**. Carrier acceptance is *never* guaranteed by a vendor — see [Carrier acceptance risk](#carrier-acceptance-risk).

## Requirement

For each online line: **one eUICC + one LTE module + one antenna**. One PC/SC reader for the whole gateway. Memory is not the selection axis — see [Card capacity](#card-capacity).

## Card matrix

| Card | EIN (EID prefix) | Capacity | Body | Certificate | Approx. price | Verdict |
|---|---|---|---|---|---|---|
| **sysmoEUICC1-C2G** | 89044045 | 800 KB flash / ~300 KB free, **max 10 profiles** | 2FF/3FF/4FF seamless | GSMA CI (exp. 2049-12-31) | ¥380 (Taobao) / €23.80 (vendor) | **Reference card.** Buy one |
| sysmoEUICC1-C2T | 89049044 | as above | as above | **SGP.26 test — commercial profiles rejected** | €95.20 | **Do not buy** unless you run your own SM-DP+ |
| **ESTKme Go 1** | 89049032 | 640 KiB, ~6–12 profiles | Industrial unibody | GSMA CI | ~¥72 (HKD 78, official store) | **Main card.** Buy N−1 |
| ESTKme Plus+ | 89049032 + 89034011 (dual SE) | 1024 KiB, ~13–26 | Industrial unibody | GSMA CI | ~¥147 (HKD 160) | Over-spec for one profile per card |
| ESTKme C (Beta) | 89049032 | 512 KiB | Consumer-grade soft plastic | GSMA CI | ¥138 (Taobao) / HKD 70 | Beta line + soft body — avoid for 24/7 |
| ESTKme Go 0 | 89034011 | 640 KiB | Consumer-grade soft plastic | GSMA CI | ~HKD 78 | Prefix is outside common allow-lists — avoid |
| 9eSIM v0 | 89086030 (Eastcompeace) | 420 KB | — | GSMA CI | ~¥10–55 | Equivalent to a white card, with a brand |
| 9eSIM v1 / v2 / v3 | mixed | 1 MB / 1.6 MB / 1.5 MB | — | GSMA CI | ¥78 / ¥138 / ¥158 | Viable alternative to ESTKme; version-to-version EUM differs |
| nextcard | unknown | 420K / 860K | unknown | **undocumented** | ¥163 / ¥193 | No verifiable vendor material. Treat as an unbranded card |
| Generic white card | 89086030 (usually Eastcompeace) | 210K / 420K / 460K | soft plastic | unverifiable per batch | ¥12.7–45 | PoC and disposable lines only |

### Why the reference card earns its price

The sysmo C2G is the only card in this list that publishes: a 43-page manual, a per-revision changelog, an ATR, write/erase endurance, a profile count limit, and a **security bulletin** (2025-07, extractable `Ki`/`OPc` and eUICC private key in the Kigen CardOS; mitigated). Its value in this deployment is not throughput — it is that when a line fails you can prove whether the card is at fault.

### Card capacity

One profile is 40–110 KB. A 210K card holds one comfortably, two tightly. So:

- **One profile per card**: 210–640 KiB is enough. Do not pay for 1.6 MB.
- **Keep room for a second profile**: when a carrier dies you need to install the replacement before deleting the dead profile (deleting frees space, but you are offline until the new one works). 2–3 slots of headroom is the practical floor.
- **Capacity is not quality.** A 210K card and a 640K card differ far less than their certificate chain and EIN do.

## EID prefix ledger

The EIN (EID digits 1–8) identifies the EUM and is what carrier allow-lists match on. Record the observed prefix per card in the CMDB on arrival.

| EIN | EUM | Seen on | Allow-list note |
|---|---|---|---|
| 89049032 | (large EUM prefix; ESTKme reports it) | ESTKme Go 1 / Plus+ / C Beta / older | On the b-mobile (JP) allow-list |
| 89033023 | (EUM prefix) | ESTKme Max / Max+ | On the b-mobile allow-list |
| 89034011 | (EUM prefix) | ESTKme Go 0, Plus+ second SE | **Not** on the b-mobile allow-list |
| 89044045 | 9eSIM / sysmo | sysmoEUICC1-C2G | Not on the b-mobile allow-list |
| 89049044 | sysmocom (test PKI) | sysmoEUICC1-C2T | Test cards only |
| 89086030 | Eastcompeace (东信和平) | most 420K white cards | Not on the b-mobile allow-list |

The b-mobile list (`89049032 / 89033023 / 89033024 / 89043051 / 89043052`) is one Japanese MVNO's published device list — it is evidence that prefix allow-lists exist, not a model of every carrier. The authoritative prefix → EUM mapping is the eUICC Manual's EUM page (`euicc-manual.osmocom.org/docs/pki/eum/`).

**Consequence**: the same brand sells cards with different prefixes. Choose the model, not the brand.

## Reader matrix

| Reader | Slot | Interface | Use |
|---|---|---|---|
| **ESTKme Dot** | 4FF nano, push-push self-locking | USB-C, CCID / PC-SC | **Primary for nano cards.** Native 4FF and no adapter stack; the ejector pin stores in the body. No BLE, so nothing is paid for a phone path a headless host never uses. Note the vendor states the slot is a consumable **outside warranty** |
| **ACR40T** (Standard/Premium, Type-A or Type-C) | 2FF (ID-000) | USB, CCID / PC-SC, ISO 7816 A/B/C, T=0/T=1 | **Second leg.** Industrial spec (100k insertions), firmware-upgradeable, in current production; a 4FF card needs a 4FF→2FF shell |
| ESTKme Red | 4FF nano, low-wear flip cover | USB-C CCID + **BLE CCID** | Only when the card must be written from a phone; BLE is dead weight on a server |
| ACR39T-A1 | 2FF | USB | Previous-generation; only when the ACR40T is unavailable |
| ACR38U-I1 / ACR39U-NF / -N1 | Full-size ID-1 | USB | Contact bank/ID/PKI cards. An eUICC needs a 4FF→2FF→ID-1 adapter stack, and the ACR38U-I1 is end-of-life |
| Any CCID + T=0 reader | — | — | Works, but OpenEUICC only supports standard USB CCID with T=0 |

Vendor: **ACS = Advanced Card Systems Ltd.**, Hong Kong, founded 1995-10-31, main-board listed (SEHK: 2086, transferred from GEM 8210 in 2015), top-3 worldwide PC-linked reader supplier, EMV L1 and PBOC L1 certified. The listed parent has changed hands/name over time; the ACS product line is continuous.

Quantity: **one**, or two if a dead reader would block provisioning — the vendor calls the ESTKme slot a consumable and excludes it from warranty, so a cheap second unit is cheaper than a stalled deploy. The module already carries APDUs; the reader exists for recovery and for batch-writing when a module's passthrough is broken.

## Antennas inside a metal cabinet

A rack is a steel box, so it behaves as a shielded enclosure: roughly **20–30 dB** of attenuation at 1.8–2.6 GHz once the door is shut. Compare that with the two things antenna shopping actually trades in:

| Property | Effect |
|---|---|
| 4 dBi → 6 dBi | +2 dB |
| 3 m of RG174 at 1.8 GHz | −3 dB |
| **Inside a closed steel cabinet** | **−20 … −30 dB** |

Placement outside the cabinet dominates every antenna specification. Consequences for this build:

- **A band-specific whip is a trap.** A 433 MHz (LoRa) antenna on a 2.1 GHz module is a random piece of wire: no gain, poor match, and it looks identical to the ones that work.
- **A directly mounted whip never leaves the box.** Anything that plugs straight into the module's SMA is inside the enclosure by construction; 4 dBi and 6 dBi are both meaningless there.
- **The antenna worth buying is the one with a cable long enough to leave the cabinet.** A 3 m RG174 whip on the outside beats a 6 dBi whip on the inside by roughly 17 dB net, even after its cable loss. Fit two per line (main + diversity), at least 20 cm apart and cross-polarized.
- **Cellular may not be needed at all.** `mdd-sim-gateway` lists VoWiFi as available from a plain PC/SC reader with no modem attached: the SWu tunnel needs an IP path and card access, both of which the host already has over Ethernet. In a shielded rack, writing the profile outside the cabinet and running VoWiFi over the wired network is the primary path; the module exists for 4G data and for SMS delivered over NAS.

## Module matrix

`EC25` is a family of 14 variants, not a module. The suffix is the whole decision: `-E` and `-AF` share the package and share **no** LTE band beyond B5.

| Variant | LTE-FDD | LTE-TDD | WCDMA | GSM/EDGE |
|---|---|---|---|---|
| **EC25-E** | B1/B3/B5/B7/B8/B20 | B38/B40/B41 | B1/B5/B8 | B3/B8 |
| EC25-EU / -EUX | B1/B3/B7/B8/B20/**B28A** | B38/B40/B41 | B1/B8 | B3/B8 |
| EC25-EM | B1/B3/B5/B7/B8/B20/B28 | B38/B40/B41 | B1/B5/B8 | B3/B8 |
| **EC25-AF** | B2/B4/B5/B12/B13/B14/B66/B71 | **none** | B2/B4/B5 | **none** |
| EC25-AU | B1/B2/B3/B4/B5/B7/B8/B28 | B40 | B1/B2/B5/B8 | quad |
| **EM12-G** | global (Cat 12) | B38–B43, B46, B48 | B1–B5, B8 | yes |

Form factors: EC25 in **LCC** (29.0 × 32.0 × 2.4 mm, solder-down) or **Mini PCIe** (30 × 51 × 4.9 mm, USB on the edge connector); EM12-G in **M.2 (NGFF) Key B**, 42 × 30 mm. All of them expose one (U)SIM interface plus USB, which is all this gateway uses.

### Carrier coverage

Bands the carriers actually deploy in 4G, and what each module can attach to:

| Carrier | Network bands | EC25-E | EC25-AF | EM12-G |
|---|---|---|---|---|
| giffgaff (UK) | O2: B1/B3/B8/B20 | ✅ all | ❌ none | ✅ |
| T-Mobile US | B2/B4/B12/B66/B71 | ❌ none | ✅ all | ✅ |
| clubsim (HK) | csl: B1/B3/B7/B8 | ✅ all | ❌ none | ✅ |
| Vodafone DE | B1/B3/B7/B8/B20 | ✅ all | ❌ none | ✅ |
| Simyo (DE) | O2: B1/B3/B8/B20 | ✅ all | ❌ none | ✅ |
| O2 DE | B1/B3/B8/B20 | ✅ all | ❌ none | ✅ |

**No single EC25 SKU covers this set.** `-E` misses North America entirely; `-AF` carries none of B1/B3/B7/B8/B20, so in Europe it attaches to nothing. Covering both means two SKUs (`-E`/`-EU` for EMEA+APAC, `-AF` for North America) or one EM12-G.

Pick the SKU per line, not per fleet: a line bound to T-Mobile US needs `-AF` and can never serve a European profile. `-EU`/`-EUX` over `-E` only when B28 (700 MHz, common across APAC) matters.

**VoWiFi is not available from any of them.** VoLTE is an optional feature of the data+voice EC25 variants; WiFi calling needs an ePDG/IPsec client and an IMS stack over a non-3GPP access, which these module firmwares do not include. SMS arrives over NAS and needs no IMS at all, so the OTP path does not depend on either.

Vendor: **Quectel (移远通信, Shanghai)** — founded 2010, SSE 603236, the largest cellular IoT module vendor by shipments. Upstream: baseband (Qualcomm, MediaTek, UNISOC, ASR), RF front end, memory. Downstream: automotive, CPE, gateways, POS, metering.

**Relationship to the EUMs**: not a supply chain in the removable-card case.

- *Soldered eUICC (MFF2/iSIM)*: the module vendor is a **customer** of the EUM and buys eUICC chips to mount on the module. Automotive and metering deployments look like this.
- *Removable eUICC*: there is **no commercial relationship at all** — the card is a part the operator sources separately. The module contributes only the ISO 7816 interface and the APDU passthrough channel (`AT+CSIM` / QMI UIM).

Consequence: a module advertised as "eSIM capable" usually means it can host a soldered MFF2 eUICC. It says nothing about accepting your removable card, and it carries no eSIM device certification.

## Vendor backgrounds

| Vendor | Entity | Relevance |
|---|---|---|
| **sysmocom** | sysmocom – systems for mobile communications GmbH, Germany; founded by Harald Welte (netfilter, Osmocom) | Sells GSMA-CI eUICCs with full documentation and a security-bulletin process. Small, engineering-led, publishes everything |
| **ESTKme** (eSTK.me) | ESTKME TECHNOLOGY LIMITED, Hong Kong | Maintains `lpac` and `libeuicc` (the copyright holder in the `lpac` tree) and collaborated on the EasyEUICC app. Own COS ("ESTKme COS", current 6.x) and, from the T3 generation, an own chip; the T3 commemorative edition is carded by G+D. Large, confusing model line; public firmware changelog; 365-day warranty |
| **Eastcompeace** (东信和平) | Eastcompeace Technology Co., Ltd., Zhuhai; founded 1998, SZSE 002017 (2004), part of the CETC Dongxin group; ~500 M cards/year, 800+ customers in 60+ countries; GSMA SAS accredited, CC EAL5+ | Produces the card bodies behind most Chinese white cards. The hardware is legitimate; the certificate material, batch and after-sales are the unknown |
| **ACS** | Advanced Card Systems Ltd., Hong Kong (SEHK: 2086) | Readers. See above |
| **Quectel** | 移远通信, Shanghai (SSE 603236) | Modules. See above |
| **Kigen** | UK, spun out of ARM in 2020 | Supplies eSIM OS / CardOS and RSP platforms — an OS vendor, not a card brand. sysmo's C2G runs Kigen CardOS |
| **Thales** | France; absorbed Gemalto (2019), which was Axalto + Gemplus (2006) | One of the three large EUMs |
| **G+D** | Giesecke+Devrient, Munich, 1852, family-owned (banknote printing + cards) | One of the three large EUMs; makes ESTKme's T3 cards |
| **IDEMIA** | France (private, Advent); Oberthur + Morpho (2017) | Third of the three |

## Carrier acceptance risk

**No card vendor can confirm compatibility with a specific carrier**, and any page that claims otherwise is describing a test someone ran once. The only honest statement is the one ESTKme puts on its own product pages: whether a carrier accepts a card depends on that carrier's own verification and risk rules.

What carriers actually check, in decreasing hardness:

| Check | Type | Bypassable |
|---|---|---|
| eUICC certificate chain against GSMA CI | hard | no — buy the right card |
| EID prefix allow-list | hard | only on a card with virtual EID |
| Full-EID block-list | hard | no |
| TAC / device model allow-list | hard | declare a different IMEI at download |
| Device attestation (Apple/Google) | hard | no — this is why some carriers only issue from their own app |
| Activation-region / IP / app-version rules | soft | sometimes, and it is a ToS grey area |
| Activation code single-use + bound to first EID | business | no |

Practical tiering for the target carriers — **structural expectation, to be replaced by measured results in [runbook.md](runbook.md#carrier-acceptance-test)**:

| Carrier | Dominant gate | Expectation |
|---|---|---|
| T-Mobile US (and T-Mobile MVNOs such as Tello) | device-model allow-list + US billing | **highest risk**; needs a declared IMEI and probably an EID prefix that is accepted |
| Vodafone DE / O2 DE / Simyo | German address/KYC + carrier app flow | medium-high; registration is the hurdle more often than the card |
| clubsim (HK) | app flow + local identity/KYC | medium; depends on the plan |
| giffgaff (UK, O2 network) | app-based SIM swap, UK-centric flow | medium |
| RedteaGO and similar travel eSIMs | none of the above | low — the usual way to validate a card at all |

Record the *failure mode*, not just pass/fail: "download rejected" and "downloads but never attaches" and "attaches but no SMS" are three different problems with three different owners.

## Anti-patterns

| Do not | Why |
|---|---|
| 5ber (discontinued), xesim, eSIM.me-class vendor-managed cards | Service shutdown = dead card; the whole point is not depending on one vendor's cloud |
| A second reader per line | Readers are not on the data path; ADPU goes through the module |
| USB/IP (usbip) for modules | QMI/MBIM and PC/SC both drop; the modem disappears mid-session |
| SIM bank / multiplexer under ~6 lines | Solves swapping, not concurrency, at higher cost |
| Unpowered desktop USB hub | Module TX peaks near 2 A; a passive hub browns out under registration |
| Cheap "industrial 4G router" appliances | Locked firmware; ModemManager cannot see the module, so `lpac` cannot either |
| 1.6 MB cards for one profile each | Capacity is the cheapest thing on the card and the least useful here |

## BOM

Prices are the ranges from the retail channel, per line unless noted.

| Tier | Composition | Card side | Approx. total |
|---|---|---|---|
| **PoC (1 line)** | 1 white card + 1 ACR40T + 1 module + adapter + antenna + 4-port powered hub | ¥13–45 + ¥80 | ¥800–1100 |
| **Stable (1 line + spare)** | 1 sysmo C2G + 1 ESTKme Go 1 + 1 reader + UPS + cooling | ¥380 + ¥72 + ¥80 | ¥1400–1900 |
| **4 lines** | 1 sysmo C2G + 3 ESTKme Go 1 + 1 reader + 4 modules/adapters/antennas + 7-port hub + PCIe USB card | ¥380 + ¥216 + ¥80 | ¥3300–4200 |
| **5 lines (recommended mix)** | 1 sysmo C2G + 4 ESTKme Go 1 + 1 ACR40T | ¥380 + ¥288 + ¥80 | card+reader ≈ ¥750 |

Module, adapter and antenna costs dominate the bill either way; the card line is the one place where a small premium removes an entire class of failure.
