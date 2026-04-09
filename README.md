# File Automator

Configurable Python 3 file automation system. Watches folders and applies rules you define: **move**, **rename**, **delete**, or **compress** files automatically.

## Quick Start



## Configuration

Edit  (or ) to define your rules. Each rule specifies:

| Field | Required | Description |
|-------|----------|-------------|
|  | Yes | Human-readable rule name |
|  | Yes | , , , or  |
|  | No | List of file extensions to match (e.g., , ) |
|  | No | Regex pattern to match filenames |
|  | For move/compress | Target folder (supports  for home directory) |
|  | No | Only match files older than N days |
|  | No | Only match files larger than N megabytes |
|  | No | Only match files smaller than N megabytes |
|  | For rename | Template string with , , ,  |
|  | For compress | Delete original after compressing (default: false) |

### Example Rule



## Scheduling

### macOS/Linux (cron)


### Windows (Task Scheduler)
Create a scheduled task pointing to:


### Continuous Watch Mode


## Logging

All actions are logged with timestamps to :



## Error Handling

- Errors on individual files are logged and skipped (never halts the workflow)
- Duplicate filenames get auto-numbered ( -> )
- Missing destination folders are created automatically
- Invalid config files produce clear error messages

## Project Structure



## Requirements

- Python 3.8+
- Standard library only (os, pathlib, shutil, zipfile, json, re, logging, argparse)
- Optional:  for YAML config files (falls back to JSON)

## License

MIT
