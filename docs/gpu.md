# GPU-capable image variants

The image table in [images.md](images.md) pins the **CPU** tag (latest stable). The following components also publish **hardware-accelerated tag variants** that the playbook auto-selects when the **single global `hardware.gpu.enable`** switch (per node in `host_vars/<hostname>/main.yml`) is on and a matching host device is detected (see the `gpu_detect` helper). Backend selection: the per-component `<component>_hwaccel_backend` wins, then the host-level `hardware.gpu.backend` (default `auto`), then detection. Values are `auto|nvidia|amd|intel|none`; `auto` priority is NVIDIA (`/dev/nvidiactl`) → AMD (`/dev/kfd` + a `0x1002` DRI node) → Intel (`/dev/dri/renderD128`) → `none`. Set `none` to force a component onto its CPU image even when a GPU is present (e.g. an image whose CUDA build the host driver cannot satisfy). A forced backend whose device is absent, or an `auto` run that finds a display device with **no kernel driver bound** (a passed-through GPU missing its driver), **fails** with guidance (install the driver in the host supply layer, or set the backend to `auto`). When no device is found the component uses its plain CPU image. The `docker` role MERGES its managed keys into `/etc/docker/daemon.json` (managed keys win; every other key is preserved), so an operator-registered GPU runtime (`runtimes.nvidia`/`runtimes.amd`/...) or other daemon settings survive a deploy instead of being enumerated by the role (the toolkit/driver itself remains a host-supply prerequisite).

**Multi-GPU**: `gpu_detect` enumerates devices with **stable identifiers** (NVIDIA UUIDs/indexes, `/dev/dri` render nodes) and exposes them as `<prefix>_device_ids` (NVIDIA) / `<prefix>_dri_mounts` (AMD/Intel). Pin a component to a specific card on a multi-GPU host with `<component>_hwaccel_device` (an NVIDIA UUID/index, a `/dev/dri` render node like `renderD129`, or a PCI address); empty = all devices of the chosen backend. Per-component overrides are declared in `roles/hms/defaults/main.yml` (`jellyfin_*`, `subgen_*`, `storyteller_*`, `immich_*`). NVIDIA containers pin via `deploy.resources.reservations.devices[].device_ids`; AMD/Intel mount only the selected render node(s).

| Component | Backend | Tag variant / device mounts |
|---|---|---|
| jellyfin | NVIDIA | same tag + `deploy` nvidia reservation |
| jellyfin | AMD | same tag + `/dev/dri` + `/dev/kfd` + video group gid |
| jellyfin | Intel | same tag + `/dev/dri/renderD128` + render group gid |
| subgen | NVIDIA | `mccloud/subgen:<subgen_version>` + `deploy` nvidia reservation (whisper.cpp selects the GPU) |
| subgen | AMD | `mccloud/subgen:amd` (Vulkan) + `/dev/dri` (no `/dev/kfd`) |
| subgen | Intel | no Intel variant → falls back to CPU (`WHISPER_CPP_DEVICE=cpu`) |
| immich-machine-learning | NVIDIA | `ghcr.io/immich-app/immich-machine-learning:<immich_ml_version>-cuda` + `deploy` nvidia reservation |
| immich-machine-learning | AMD | `ghcr.io/immich-app/immich-machine-learning:<immich_ml_version>-rocm` + `/dev/dri` + `/dev/kfd` + video group gid |
| immich-machine-learning | Intel | `ghcr.io/immich-app/immich-machine-learning:<immich_ml_version>-openvino` + `/dev/dri` |
| storyteller | NVIDIA | `registry.gitlab.com/storyteller-platform/storyteller:<storyteller_version>-cuda-13.1.0` / `-cuda-12.9.0` / `-cuda-11.8.0` (auto-selected by host CUDA version) + `deploy` nvidia reservation |
| storyteller | AMD | `registry.gitlab.com/storyteller-platform/storyteller:<storyteller_version>-rocm` + `/dev/dri` + `/dev/kfd` + video group gid |
| storyteller | Intel | `registry.gitlab.com/storyteller-platform/storyteller:<storyteller_version>-sycl` + `/dev/dri` + render/video group gids |

The Storyteller CUDA variant is **auto-selected** from the host CUDA driver version (detected via `nvidia-smi` when `hardware.gpu.enable` and an NVIDIA GPU is present): `cuda-13.1.0` for CUDA 13.1+, `cuda-12.9.0` for 12.x/13.0.x, `cuda-11.8.0` for 11.x, else CPU fallback. Set `storyteller_cuda_variant` (e.g. `cuda-12.9.0`) to override — e.g. for an RTX 10-series GPU or a driver whose CUDA version the auto-match would misjudge. AMD (ROCm) uses `HSA_OVERRIDE_GFX_VERSION` for per-GPU-architecture driver overrides (not auto-detectable from device nodes); Intel (SYCL) has a single variant with no version matching.

## After a Docker or GPU driver upgrade

The GPU is injected into a container's device cgroup and `/dev` when the container
is **created**. After a host NVIDIA driver upgrade/reload or a Docker engine
upgrade, a long-running container keeps the old rules and loses access even though
the nodes are still present: opening `/dev/nvidiactl` inside it fails with
`Operation not permitted`, `nvidia-smi` reports `Failed to initialize NVML:
Unknown Error`, and the GPU dashboard panels show **No data** — while `nvidia-smi`
on the host and a freshly created container both work.

A restart is **not** enough, the container has to be recreated:

```
docker rm -f jellyfin subgen storyteller immich_ml nvidia_gpu_exporter
make deploy TAGS=jellyfin,subgen,storyteller,immich,nvidia_gpu_exporter
```

`make deploy` alone does not recreate a container whose compose file is unchanged,
so remove it first (or run `docker compose up -d --force-recreate <service>` in the
stack directory). `scripts/apps/bench.sh` exercises the same paths and fails loudly on a
broken GPU.

Verify with `docker exec jellyfin nvidia-smi -L`, `docker exec subgen nvidia-smi -L`
(the current subgen image runs whisper.cpp CUDA and has no `torch` module; a cached
`ggml-*.bin` model exercises the compute path via `whisper-cli`), and the
`nvidia_smi_*` series on the exporter's `/metrics`.

Jellyfin's transcoding settings are managed from
`inventory/host_vars/<host>/.config/jellyfin/encoding.yml` (merged over the role
defaults and written into `config/config/encoding.xml` of the config volume while
the container is stopped), so `HardwareAccelerationType` follows the detected
backend automatically — no UI step. The other components pick the GPU up from the
device alone.

