# Security notes

Appwright can remove software, so it is written defensively.

**Commands.** Every external command is an argument list; there is no `shell=True`, `os.system`, `eval` or `exec` anywhere (a test enforces this). Package, Flatpak and Snap names are checked against strict patterns *before* they reach a command line, so a malicious `.desktop` file cannot inject options or commands. The command runner refuses plain strings.

**Privilege.** Only the final remove command runs as root, through `pkexec` (or directly if you already are root). Appwright itself never runs as root and never stores your password.

**Files.** System `.desktop` files are never modified; edits are written atomically to `~/.local/share/applications`, read back, and rolled back if invalid. Values containing line breaks or control characters are rejected (prevents injecting extra keys). Anything Appwright deletes from your home goes to its own Trash with a manifest; restore refuses to overwrite files, to go outside your home, or to follow a tampered manifest. Nothing outside your home folder is ever moved or deleted by Appwright itself.

**Right-click item.** When you turn it on, Appwright writes a personal copy of a program's menu entry into your own menu folder (`~/.local/share/applications`) with one extra action that runs `appwright select <id>`. The id is checked against a strict pattern, system files are never touched, and copies made only for this are marked and deleted when you turn the option off.

**Never executed.** Adding a program never runs it. To find an AppImage's icon, Appwright only *reads* it with `unsquashfs` (when installed): it lists the files, copies out at most a small `.desktop` file and a PNG/SVG of up to 5 MB from the top level, checks the picture by its content, and ignores links and odd names. No `--appimage-*` calls, no extraction of anything else.

**Protected packages.** Removal is refused when the simulated result includes a desktop environment, display/login manager, network stack, init/boot/kernel, package manager, essential/required packages, Appwright itself, or more than 60 packages.

**Network.** The app makes no network connections.

Report vulnerabilities privately to the maintainers before publishing details.
