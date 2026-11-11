# Jellyfin per-host content

The role renders the transcoding configuration into
`config/config/encoding.xml` of the `jellyfin_config` volume (the container is
stopped while it is written, then the deploy starts it again) and stamps the
applied content in `{{ default_app_config_root }}/jellyfin/.encoding.sha256`.
`encoding.yml` holds the operator overrides; every key not listed here keeps the
role default in `roles/hms/defaults/main.yml`.

Settings that are not in this file (libraries, users, plugins, Live TV sources)
are application state and stay in the Jellyfin UI. Changing transcoding in the UI
is overwritten on the next deploy — change `encoding.yml` instead.

| Key | Meaning |
|---|---|
| `HardwareAccelerationType` | `none`, `nvenc`, `qsv`, `vaapi`, `amf`; follows the host GPU automatically |
| `EnableHardwareEncoding` / `EnableHardwareDecoding` | use the GPU for encoding / decoding |
| `HardwareDecodingCodecs` | codecs decoded on the GPU (`h264`, `hevc`, `vc1`, `vp9`, `mpeg2video`, `av1`) |
| `AllowHevcEncoding` / `AllowAv1Encoding` | allow HEVC / AV1 output; AV1 needs Ada or newer |
| `EnableTonemapping` + `TonemappingAlgorithm` | HDR→SDR tone mapping (reevaluated live) |
| `EnableThrottling` / `ThrottleDelaySeconds` | pause transcoding while the client buffers ahead |
| `EnableSegmentDeletion` / `SegmentKeepSeconds` | delete spent HLS segments (live TV grows the temp dir otherwise) |
| `H264Crf` / `H265Crf` | software-encoder quality (lower = better/larger) |
| `EncodingThreadCount` | software encoder threads, `-1` = auto |
| `DeinterlaceMethod` / `DeinterlaceDoubleRate` | deinterlacing for interlaced live channels |
| `MaxMuxingQueueSize` | packets buffered while the output stream negotiates |

This directory is not used for Live TV sources or EPG: those are configured in
the Jellyfin UI (or imported from Dispatcharr as an HDHomeRun tuner).
