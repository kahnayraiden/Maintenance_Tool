Drop-in drivers / selector overrides for MaintenanceTool
=========================================================

Files in this folder are loaded when MaintenanceTool starts (or via Tools > Reload drivers).
No rebuild of MaintenanceTool.exe is needed.

1) Fix selectors after a firmware update (no code):
       drivers\cisco_sb\selectors.yaml        (or drivers\cisco_sb.selectors.yaml)
   Put only the keys you change; they are merged over the built-in file.

2) Add a new device type (Python driver):
       drivers\<name>\driver.py  +  drivers\<name>\selectors.yaml
   Start from the _template folder (copy it, rename it, edit it).
   Folders and files whose name starts with "_" are ignored.

Only put files you trust here: a driver is Python code that runs inside the tool.
Full guide: docs\ADDING_A_DEVICE.md
