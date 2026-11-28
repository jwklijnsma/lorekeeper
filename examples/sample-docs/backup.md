# Backups

## Proxmox Backup Server

All VMs on node04 are backed up nightly to the Proxmox Backup Server pbs01 at 02:00.
Retention is keep-daily 7 and keep-weekly 4.

## Restore

Use `proxmox-backup-client restore` to get single files back.
