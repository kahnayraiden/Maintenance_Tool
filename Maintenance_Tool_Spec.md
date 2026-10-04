# Cisco SG300 / SG350 Maintenance Automation Tool

## 1. Project Goal

Build a **Windows portable desktop tool** for routine maintenance of Cisco Small Business switches, primarily:

- Cisco SG300
- Cisco SG350
- Similar Cisco Small Business switch web interfaces where the UI is compatible

The main purpose is to automate the repetitive maintenance workflow:

1. Enter one or more switch IP addresses.
2. Enter the switch username and password.
3. Automatically open a browser.
4. Connect to the switch Web UI over HTTPS.
5. Handle the browser HTTPS/self-signed certificate warning when necessary.
6. Log in.
7. Open the **Dashboard** page and save a screenshot.
8. Open the **System Information / System Summary** page and save a screenshot.
9. Open the appropriate **File Management / Backup Configuration** page.
10. Download/backup the switch configuration.
11. Save all results into a structured folder.
12. Continue automatically with the next switch.
13. Show success/failure status and a maintenance log.

The tool must be usable on a **company Windows PC without Administrator privileges**.

---

## 2. Critical Non-Functional Requirements

### 2.1 No Administrator Privileges

This is mandatory.

The application must NOT require:

- Run as Administrator
- Windows Service
- Registry modification
- System-wide installation
- Driver installation
- IIS
- Docker
- Node.js installed on the user's PC
- Python installed on the user's PC

The final deliverable should preferably be a **portable `.exe`** that can be copied to a normal user folder and executed directly.

Examples:

```text
C:\Users\<user>\Desktop\SwitchMaintenance\SwitchMaintenance.exe
```

or

```text
D:\Tools\SwitchMaintenance\SwitchMaintenance.exe
```

### 2.2 Existing Browser

Prefer to use a browser that is already installed on the company PC:

- Microsoft Edge
- Google Chrome
- Firefox if practical

Do not require the user to install a separate browser.

The implementation should detect available supported browsers where possible.

### 2.3 Credential Security

Do not permanently store the switch password in plain text.

Requirements:

- Password should only be held in memory for the current operation/session.
- If settings/history are saved, never save the plaintext password.
- Username may optionally be saved.
- The UI should use a password field.
- Do not print passwords into logs.

---

# 3. Recommended Technology

Use a technology that can produce a portable Windows executable and automate an existing browser.

Preferred approach:

- Python
- Playwright
- GUI framework such as Tkinter or PySide6
- PyInstaller for packaging

Alternative implementation is acceptable if it satisfies all requirements, but the final application must be easy to build into a portable Windows `.exe`.

Important:

The automation should interact with the Web UI using **DOM elements, selectors, URLs, labels, and page content**, not screen-coordinate clicking.

Do NOT make the automation dependent on fixed mouse coordinates such as:

```text
click(123, 456)
```

because screen resolution and browser window size can vary.

---

# 4. Target Cisco Web UI

The target UI is the older Cisco Small Business Web interface similar to Cisco SG350.

Typical visual characteristics:

- Cisco blue header
- Left navigation menu
- Main content area
- Menus such as:
  - Getting Started
  - Dashboard
  - Configuration Wizards
  - Status and Statistics
  - Administration
  - Port Management
  - VLAN Management
  - Spanning Tree
  - MAC Address Tables
  - Multicast
  - IP Configuration

Example reference screenshot:

```text
Cisco SG350-28 Web Interface
```

The attached/reference screenshot may be used as a visual reference, but do NOT assume exact HTML selectors from the screenshot alone.

The implementation should be designed to support firmware variations.

---

# 5. Main User Interface

Design a simple professional desktop GUI.

Suggested layout:

```text
┌──────────────────────────────────────────────────────────┐
│ Cisco Switch Maintenance Tool                           │
├──────────────────────────────────────────────────────────┤
│ Credentials                                              │
│                                                          │
│ Username:  [ admin                                   ]  │
│ Password:  [ ********                                ]  │
│                                                          │
├──────────────────────────────────────────────────────────┤
│ Switch IP List                                           │
│                                                          │
│ ┌──────────────────────────────────────────────────────┐ │
│ │ 192.168.1.10                                         │ │
│ │ 192.168.1.11                                         │ │
│ │ 192.168.1.12                                         │ │
│ └──────────────────────────────────────────────────────┘ │
│                                                          │
│ [Add] [Remove] [Import TXT] [Clear]                    │
│                                                          │
├──────────────────────────────────────────────────────────┤
│ Tasks                                                    │
│                                                          │
│ ☑ Login                                                  │
│ ☑ Screenshot Dashboard                                  │
│ ☑ Screenshot System Information                         │
│ ☑ Backup Configuration                                  │
│                                                          │
├──────────────────────────────────────────────────────────┤
│ Output Directory                                         │
│ [ C:\Maintenance\2026-09-28                         ]  │
│ [Browse]                                                 │
│                                                          │
├──────────────────────────────────────────────────────────┤
│ [ START MAINTENANCE ]          [ STOP ]                 │
├──────────────────────────────────────────────────────────┤
│ Progress                                                 │
│                                                          │
│ Switch 1/10                                             │
│ ███████████████░░░░░░░░░                               │
│                                                          │
│ Current IP: 192.168.1.10                               │
│ Status: Processing...                                  │
├──────────────────────────────────────────────────────────┤
│ Result                                                   │
│                                                          │
│ 192.168.1.10   ✓ Complete                              │
│ 192.168.1.11   ✓ Complete                              │
│ 192.168.1.12   ✗ Backup failed                         │
└──────────────────────────────────────────────────────────┘
```

The exact visual design can be improved, but keep it:

- Simple
- Professional
- Easy to understand during maintenance
- Usable on standard office monitors
- No unnecessary animations

---

# 6. Input Requirements

## 6.1 Switch IP Addresses

Support:

- One IP
- Multiple IPs
- One IP per line
- Paste a large list
- Import from `.txt`

Example:

```text
192.168.1.10
192.168.1.11
192.168.1.12
10.10.20.1
10.10.20.2
```

Validate that each entry is a valid IPv4 address.

Optionally remove duplicate IPs automatically.

## 6.2 Username and Password

Fields:

```text
Username
Password
```

Use one set of credentials for the selected batch.

Future-proof the design so per-switch credentials can be supported later.

---

# 7. Browser Automation Flow

For each switch:

## Step 1 - Start Browser

Launch an existing supported browser using Playwright.

Prefer a dedicated temporary automation context/profile so that:

- Existing user browser sessions are not disturbed.
- Existing tabs are not modified.
- Credentials/cookies are isolated.
- The tool can clean up its own session afterward.

Do not overwrite the user's normal browser profile.

## Step 2 - Open HTTPS

Navigate to:

```text
https://<SWITCH-IP>
```

Example:

```text
https://192.168.1.10
```

Cisco switches may use self-signed or otherwise untrusted HTTPS certificates.

The automation should support ignoring certificate validation **only for the automation browser context** so the user does not have to manually change Windows/browser security settings.

Do not globally disable certificate validation on the operating system.

## Step 3 - Detect Login Page

Wait for the page to load.

Detect login controls by:

- Input labels
- Input names
- DOM structure
- Page text
- Known Cisco Small Business login elements

Do not depend solely on one fragile CSS selector.

Add reasonable fallback selectors.

## Step 4 - Login

Fill:

```text
Username
Password
```

Click the login/submit button.

Wait for successful authentication.

Detect success by checking for one or more Cisco UI elements such as:

- Dashboard
- Navigation menu
- Cisco header
- Logged-in page structure

If login fails:

- Mark switch as FAILED
- Record reason
- Take no destructive action
- Continue with the next switch

---

# 8. Dashboard Screenshot

After successful login:

Open the Dashboard page.

Possible navigation:

```text
Dashboard
```

The automation should locate this menu item using text/DOM selectors.

Wait for the dashboard contents to become available.

Take a screenshot.

Preferred filename:

```text
01_Dashboard.png
```

Screenshot requirements:

- High enough quality for maintenance evidence
- Include relevant page content
- Keep browser/window size consistent
- Prefer full page screenshot where technically useful
- If full-page screenshots are unsuitable, capture the main application content area

Do not capture passwords or unrelated desktop applications.

---

# 9. System Information Screenshot

Navigate to the switch's System Information/System Summary page.

Potential locations may differ by firmware.

Common areas may include:

```text
Administration
    └── System Settings
```

or a System Summary/System Information page.

The automation must be designed to handle firmware variations.

Use multiple fallback strategies:

1. Text/accessible name
2. Navigation structure
3. Known Cisco page identifiers
4. URL/page patterns where available

Take screenshot:

```text
02_System_Information.png
```

The screenshot should show useful device information such as, when present:

- Model
- Hostname
- Serial number
- Firmware version
- Hardware version
- MAC address
- System uptime
- IP information
- Other useful system details

Do not make the workflow fail solely because one optional field is not present.

---

# 10. Configuration Backup

This is a major requirement.

The tool must automate the configuration backup through the switch Web UI.

For SG350, the UI commonly contains:

```text
Administration
    └── File Management
        └── File Operations
```

For SG300, the interface may use:

```text
Administration
    └── File Management
        └── Download/Backup Configuration
```

The exact labels and page structure may vary by firmware.

The implementation should:

- Locate the appropriate File Management section.
- Locate the backup/download configuration function.
- Select the appropriate source configuration.
- Trigger the configuration download.
- Save the downloaded file to the correct output directory.

Prefer to back up:

```text
Running Configuration
```

and/or provide selectable options for:

```text
Running Configuration
Startup Configuration
```

The implementation must clearly document which configuration is being backed up.

Do not make changes to switch configuration.

Do not click "Save" or "Apply" unless explicitly required by the backup workflow.

---

# 11. Output Folder Structure

Automatically create a main maintenance folder.

Example:

```text
Maintenance_2026-09-28_21-30/
```

Then create one directory per switch:

```text
Maintenance_2026-09-28_21-30/
│
├── 192.168.1.10/
│   ├── 01_Dashboard.png
│   ├── 02_System_Information.png
│   ├── 03_Configuration.cfg
│   └── result.json
│
├── 192.168.1.11/
│   ├── 01_Dashboard.png
│   ├── 02_System_Information.png
│   ├── 03_Configuration.cfg
│   └── result.json
│
└── Maintenance_Log.csv
```

Avoid illegal Windows filename characters.

If the downloaded filename is supplied by the switch, preserve it when useful but sanitize it.

---

# 12. Maintenance Log

Generate a CSV log:

```text
Maintenance_Log.csv
```

Suggested columns:

```text
Timestamp
IP Address
Login
Dashboard Screenshot
System Information Screenshot
Configuration Backup
Overall Status
Error Message
```

Example:

```text
2026-09-28 21:30:22,192.168.1.10,SUCCESS,SUCCESS,SUCCESS,SUCCESS,SUCCESS,
2026-09-28 21:32:08,192.168.1.11,SUCCESS,SUCCESS,SUCCESS,FAILED,FAILED,"Download timeout"
2026-09-28 21:34:11,192.168.1.12,FAILED,SKIPPED,SKIPPED,SKIPPED,FAILED,"Login failed"
```

Do not put the password in the log.

---

# 13. Error Handling

The tool must not stop the entire batch because one switch fails.

Example:

```text
10 switches total

1  ✓
2  ✓
3  ✗ login failed
4  ✓
5  ✓
6  ✗ timeout
7  ✓
...
```

Continue processing the remaining devices.

Possible errors:

- Switch offline
- Connection timeout
- HTTPS certificate error
- Login failed
- Page load timeout
- Unexpected firmware/UI structure
- Dashboard not found
- System Information page not found
- Backup menu not found
- Download failed
- File save failure

Show a useful error message.

Use sensible timeouts, for example:

- Connection timeout: configurable
- Page load timeout: configurable
- Element wait timeout: configurable
- Download timeout: configurable

Avoid infinite waits.

---

# 14. Retry Logic

Use limited retries for transient failures.

Example:

- Page load: retry once
- Dashboard navigation: retry once
- Configuration download: retry once

Do NOT endlessly retry incorrect credentials.

If authentication fails, mark the switch as failed and continue.

---

# 15. Stop Button

The GUI must provide:

```text
STOP
```

Behavior:

- Stop starting new switches.
- Allow the current browser operation to exit safely where possible.
- Close the automation browser context.
- Preserve already collected screenshots/backups.
- Record that the user stopped the operation.

Do not abruptly kill the entire process unless necessary.

---

# 16. Progress Display

Show:

```text
Processing: 4 / 15

Current IP:
192.168.1.13

Current step:
Downloading configuration...
```

Use a progress bar.

For each switch show states such as:

```text
WAITING
PROCESSING
SUCCESS
FAILED
SKIPPED
```

---

# 17. Safety Requirements

This tool is intended only for maintenance/backup tasks.

The automation must NOT:

- Change IP configuration
- Change VLAN configuration
- Reboot the switch
- Apply configuration changes
- Delete configuration
- Reset the switch
- Change passwords
- Modify user accounts
- Change firmware
- Save running configuration unless explicitly required by the backup workflow

Navigation should be read/download oriented.

Use `GET`/read-only navigation as much as the Web UI allows.

---

# 18. Firmware/UI Compatibility Strategy

Do not assume one exact firmware version.

Implement a selector strategy with fallbacks.

For example:

```text
find Dashboard by:
1. role/name
2. visible text
3. href/url pattern
4. known Cisco DOM structure
```

For System Information:

```text
try:
    System Information
    System Summary
    System Settings
    known Cisco system page
```

For backup:

```text
try:
    Administration > File Management > File Operations
    Administration > File Management > Download/Backup Configuration
```

The automation should log which path it used.

Example:

```text
Detected UI:
Cisco SG350

Dashboard:
Found by text selector

System Information:
Found via Administration > System Settings

Backup:
Found via Administration > File Management > File Operations
```

---

# 19. Device Type Detection

After login, try to determine:

- SG300
- SG350
- Other compatible Cisco Small Business switch

Possible detection sources:

- Page title
- Header text
- DOM text
- System information page
- Model information

Example:

```text
Detected Device:
Cisco SG350-28

Firmware:
2.5.x.x
```

If the model cannot be detected, continue where possible and label it:

```text
Unknown Cisco Small Business Switch
```

---

# 20. User Experience

The tool should feel like a professional internal IT utility.

Use:

- Clear status indicators
- Simple terminology
- Large Start button
- Visible progress
- Error details
- Ability to open output folder after completion

At the end show:

```text
Maintenance Complete

Total: 10
Success: 8
Failed: 2

Output:
C:\Maintenance\Maintenance_2026-09-28_21-30
```

Provide:

```text
[Open Output Folder]
```

---

# 21. Optional Useful Features

Implement only after the core workflow is stable.

Potential features:

### Site/Profile

Save a list of switches by site:

```text
Gunze
Phu My 1
Phu My 2
Office
Warehouse
```

Example:

```text
Gunze:
192.168.10.1
192.168.10.2
192.168.10.3
```

### Import TXT

Allow:

```text
File → Import IP List
```

### Export Results

CSV report already covers this.

### Device Naming

Use hostname if available:

```text
192.168.1.10_Gunze-SW01/
```

but always keep the IP in the folder name or metadata.

### Screenshot Timestamp

Optionally add timestamp metadata to logs without visually overlaying it onto the screenshot.

---

# 22. Portable Build

Final build should ideally produce:

```text
dist/
└── SwitchMaintenance.exe
```

Prefer a single executable.

If Playwright browser binaries make a single-file build impractical, use a portable folder distribution:

```text
SwitchMaintenance/
├── SwitchMaintenance.exe
└── browser/
```

But the first preference remains:

```text
SwitchMaintenance.exe
```

that uses an already-installed Edge/Chrome browser.

The user must be able to copy the application to another company PC without Administrator rights.

---

# 23. Project Structure

Suggested source layout:

```text
switch-maintenance-tool/
│
├── app.py
├── gui/
│   ├── main_window.py
│   └── widgets.py
│
├── automation/
│   ├── browser.py
│   ├── login.py
│   ├── dashboard.py
│   ├── system_info.py
│   ├── backup.py
│   └── selectors.py
│
├── models/
│   ├── switch.py
│   └── result.py
│
├── services/
│   ├── maintenance_service.py
│   ├── screenshot_service.py
│   ├── download_service.py
│   └── logging_service.py
│
├── utils/
│   ├── ip_validation.py
│   ├── file_utils.py
│   └── browser_detection.py
│
├── tests/
│
├── requirements.txt
├── README.md
├── BUILD.md
└── .gitignore
```

The implementation may use a different structure if there is a clear reason.

---

# 24. Development Method

Build this in stages.

## Phase 1

Create GUI:

- Credentials
- IP list
- Start/Stop
- Output folder
- Progress
- Log

No real automation yet.

## Phase 2

Implement browser automation:

- Detect Edge/Chrome
- Open HTTPS switch
- Handle certificate validation
- Login

Test with one switch.

## Phase 3

Implement Dashboard screenshot.

## Phase 4

Implement System Information screenshot.

## Phase 5

Implement configuration backup/download.

## Phase 6

Implement multiple-IP batch processing.

## Phase 7

Implement retries and robust error handling.

## Phase 8

Package as portable Windows `.exe`.

---

# 25. Testing Requirements

Create a test/debug mode for one switch.

The first successful test target should be:

```text
One SG350
↓
Login
↓
Dashboard screenshot
↓
System Information screenshot
↓
Configuration backup
```

Only after this works should batch mode be enabled.

Do not test destructive actions.

The developer should add logging useful for debugging selector failures.

Example debug log:

```text
[21:31:10] Navigating to https://192.168.1.10
[21:31:13] HTTPS certificate accepted in automation context
[21:31:15] Login page detected
[21:31:16] Login submitted
[21:31:19] Login successful
[21:31:21] Dashboard found
[21:31:22] Dashboard screenshot saved
[21:31:25] System Information page found
[21:31:26] System Information screenshot saved
[21:31:29] File Management page found
[21:31:31] Configuration download started
[21:31:35] Configuration saved
[21:31:36] Switch completed
```

Never log passwords or other sensitive credentials.

---

# 26. Important Implementation Principle

Do not blindly implement selectors based only on the reference screenshot.

The screenshot is only a visual reference.

The actual switch UI should be inspected during development using:

- DOM inspection
- Page HTML
- Accessibility names
- URLs
- Network/download behavior
- Browser developer tools if needed

Use resilient selectors.

If the UI varies between SG300 and SG350, create device-specific adapters rather than filling the code with fragile one-off conditionals.

Example architecture:

```text
CiscoSwitchAdapter
       │
       ├── SG300Adapter
       │
       └── SG350Adapter
```

Common interface:

```python
login()
open_dashboard()
capture_dashboard()
open_system_information()
capture_system_information()
backup_configuration()
logout()
```

---

# 27. Final Deliverables

The Claude Code implementation should produce:

1. Full source code
2. README with setup and usage instructions
3. Build instructions
4. Portable Windows executable build
5. Example IP list file
6. Example maintenance output
7. Error/debug logging
8. Test instructions for SG300/SG350

The README must clearly state:

```text
No Administrator privileges are required.
```

and explain any limitations.

---

# 28. Definition of Done

The project is considered complete when the user can:

```text
1. Copy SwitchMaintenance.exe to a company Windows PC
2. Double-click it as a normal user
3. Enter username/password
4. Paste 1 or more switch IPs
5. Click START
6. Tool opens the browser
7. Tool connects to HTTPS switch UI
8. Tool logs in
9. Tool captures Dashboard.png
10. Tool captures System_Information.png
11. Tool downloads configuration backup
12. Tool saves results in organized folders
13. Tool continues through all IPs
14. Tool produces Maintenance_Log.csv
15. Tool reports success/failure
16. Tool does not require Administrator permission
```

---

# 29. First Task for Claude Code

Before implementing the complete system:

1. Inspect the project environment.
2. Propose the exact technology stack.
3. Create the initial project structure.
4. Implement the GUI skeleton.
5. Implement a single-switch SG350 browser test.
6. Add detailed debug logging.
7. Test login + Dashboard navigation first.
8. Do NOT implement destructive operations.
9. Keep the code modular so SG300 and SG350 can have different adapters.
10. After each major stage, run a real test and fix issues before proceeding.

When browser/HTML details are unavailable, do not invent selectors. Build the fallback/adapter structure first and clearly identify which selectors need to be confirmed against a real switch.

# 30. Priority

Priority order:

```text
P0 = Must work
- No Admin
- HTTPS
- Login
- Dashboard screenshot
- System Information screenshot
- Configuration backup
- Multiple IPs
- Error handling
- Portable Windows executable

P1 = Important
- Browser detection
- SG300/SG350 compatibility
- Retry
- CSV logging
- Stop button
- Output folder management

P2 = Optional
- Site profiles
- Saved IP lists
- Advanced reporting
- Device naming
```

The implementation should prioritize **reliability and safety over visual complexity**.
