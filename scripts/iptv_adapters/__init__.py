"""Source adapters that write the project's metadata.yml schema.

Each adapter exposes ``run(provider, metadata, out_path, sources_path,
epg_sites)`` and returns a process exit code. Register a new adapter in
``generate_iptv_metadata.ADAPTER_FUNCTIONS`` and allow its name in
``metadata.adapter``; the playlist builder and deploy stay unchanged.
"""
