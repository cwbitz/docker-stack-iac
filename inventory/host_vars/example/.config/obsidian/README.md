# Obsidian per-host content

The role renders an empty required-minimum `local.ini` (the CouchDB image
defaults are enough to start and bind `0.0.0.0:5984`) and appends the `*.ini`
files of this directory in filename order. The Obsidian LiveSync wiring lives
here: `require_valid_user`, CORS for the Obsidian/capacitor clients, and the
document/request size limits. `obsidian.ini` is the reference set.

The file this produces is `/home/<data_user>/stacks/obsidian/local.ini`, mounted
read-only at `/opt/couchdb/etc/local.d/local.ini`.
