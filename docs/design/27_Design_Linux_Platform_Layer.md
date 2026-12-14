# 27 · Design: the local Linux platform layer

*Dec 13 2026, design partner. Status: **approved by the owner Dec 13 2026** (with the Linux CHECKS and actions); development and tests on **Ubuntu LTS only** (others best effort). Decisions from `23_Direction_Decisions.md` ("Linux targets"): Linux collectors are needed; "this is all to be used locally, it is a generic universal control plane"; targets both desktops and headless servers; Ubuntu/Debian and Fedora first; systemd; GNOME and KDE; NVIDIA and AMD. Inventory of today's macOS dependencies: the design partner's read-only survey (Dec 13), summarised in §2.*

**Base:** after plan 29 (build order in 23: 19 → 20 → 29 → **27** → 28 → model servers → plugins). Layout `src/lucytop/`; new subpackage `platform/`.

## 1. Intent

LucyTop should run on the owner's Linux machines, laptops and desktops as well as headless boxes (GPU servers among them), with the same panes, the same collector and store, the same Lucy, Luke and Lazy, and the same safety rules. A Linux machine should feel as known and as controllable as the Mac. It is also the first step toward Stage 6 (other machines), where a remote host is one more platform.

## 2. Where things stand

- **Already OS-neutral or dual:** the store, collector loop, summary, readers, Claude Code access, tmux orchestration, Lucy panes, drafts, settings, MCP plumbing, Docker views and jobs, accounts, toolchains/projects, `core/measure`, signals (`os.kill`), the installer (brew/apt/dnf/pacman/zypper lines, the micromamba toolchain, Swift skipped), the XDG data folder, the systemd user unit with per-user refusal, Linux audio and camera sensors (`/proc/asound`, `/sys/class/video4linux`), the `ss` fallback for sockets.
- **macOS-only (≈60 places):** `jobs/metrics.py` (~16 functions: hardware, network, firewall, interfaces, CPU and core ticks via Mach, memory, GPU, storage and volumes with 9-column `df`, workloads via `launchctl`, system jobs, exit log, apps via the Swift helper, power, process argv), `jobs/storage.py` (activity, health, bundle sizes, the `/System/Volumes/Data` summary), `jobs/connections.py` (~20 commands: `system_profiler`, `networksetup`, `ipconfig`, `scutil`, `hidutil`, `lsof`, `nettop`; the Wi-Fi, VPN and Copy actions), the UI parsers (`ui/services.py` launchd plists and `log show`, `ui/system_log.py` `log stream`, `ui/network.py` BSD `ifconfig` blocks, `ui/explorer.py` sources, `cli.py` report sections), Lazy (`CHECKS` with 14 absolute macOS paths, `inspect_local`, `machine.py`, `lazy_route.yaml` careful list, a hard `/bin/zsh` dependency), and macOS wording in the runbook and prompts.
- **Today on Linux:** most collectors fail softly and show "Unavailable"; `df` parsing breaks.

## 3. Goals, non-goals, anti-goals

**Goals**
1. Every collector job, panel, detail view, action and Lazy check works on Ubuntu/Debian and Fedora, desktop and headless.
2. **No change on macOS**: same rows, same keys, same output (proved by golden tests before any Linux code lands).
3. Desktop extras (Wi-Fi, Bluetooth, apps, front app, cameras and microphones, battery, displays) appear when found and are simply absent on servers.
4. GPU visibility for NVIDIA and AMD (Intel basic) ready for the Models·GPU work.
5. The knowledge library's Linux indexer sources (design 26 §4.3).
6. A container test harness that runs the full suite on Ubuntu and Fedora with recorded command output.

**Non-goals (now)**
- Remote hosts (Stage 6), Windows, BSD, non-systemd inits (OpenRC/runit: the tmux collector window still works), Arch and others beyond best effort.
- Root-only data by default (nftables rules, SMART): shown as "needs root" with the command printed; never run with sudo.

**Anti-goals**
- `if sys.platform` scattered through jobs and panes.
- A Linux path that weakens a security list: every action and check keeps the confirmation guard, the fixed argv, masking and the allowlist discipline.
- Running anything with sudo, ever.
- Touching the owner's real machine in tests.

## 4. Approaches (owner, Dec 13: A)

| | Approach | Outcome |
|---|---|---|
| **A** | **A platform layer: one adapter per OS returning structured data; jobs and panes render it** | **chosen**: clean, testable with fixtures, and a remote host in Stage 6 is one more adapter |
| B | Branch inside each job (`if mac … else …`) | rejected: doubles every parser in place |
| C | Commands per OS in config | rejected: parsers are code and security lists must stay in code |

## 5. Design

### 5.1 The platform package

```
src/lucytop/platform/
  __init__.py      current() -> Platform   (darwin | linux, chosen once per process; LUCYTOP_PLATFORM for tests)
  base.py          the Platform protocol and its record types
  darwin/          today's macOS commands and parsers, moved here unchanged
  linux/           the Linux adapter, split by area (system, net, storage, services, logs, apps, devices, gpu, actions)
  checks.py        Lazy's CHECKS per OS (security list)
  fixtures.py      run-from-recording support for tests
```

- **Record types** (plain dataclasses, the contract between adapters and jobs): `Host` (name, model, OS name and version, kernel, CPU, memory, GPUs, displays), `CpuTicks`, `Memory` (total, used, cached, swap, pressure), `Interface` (name, kind: wired/wireless/vpn/virtual/loopback, mac, addresses, up, speed, role), `Route`, `Dns`, `Socket` (proto, local, remote, state, pid, process, bytes in/out when known), `Proc` (pid, ppid, user, cpu, mem, start, command, argv, cwd), `Mount`/`Disk` (device, mountpoint, fs, size, used, removable, health), `DiskIO`, `Service` (id, scope user/system, state, pid, exit status, description, file), `LogLine`, `App` (name, id, version, running pids, front), `Device` (bluetooth, usb, thunderbolt, audio, camera, input; in-use by pid when known), `Battery`, `Wifi` (radio, ssid, signal), `Vpn` (name, kind, state), `Gpu` (vendor, name, util, memory used/total, temperature, processes), `Firewall` (state, summary, needs_root).
- **The protocol:** one method per record family (`host()`, `cpu_ticks()`, `memory()`, `interfaces()`, `routes()`, `dns()`, `sockets(listening_only)`, `processes()`, `mounts()`, `disk_io()`, `services(scope)`, `exit_events(since)`, `log_stream()`, `log_roots()`, `apps()`, `devices(kind)`, `battery()`, `wifi()`, `vpns()`, `gpus()`, `firewall()`), each bounded in time, returning `[]`/`None` when not available, never raising into a job.
- **Actions** are adapter methods too, each with the existing confirmation guard and live re-check in the caller: `wifi_power(on)`, `vpn(name, up)`, `tailscale(up)`, `copy(text)`, `stop(pid, force)`. The set is a security list in code (`platform/actions.py` names per OS).
- **Jobs and panes stop parsing commands.** `jobs/metrics.py`, `jobs/storage.py`, `jobs/connections.py`, `jobs/apps.py` and the `ui/` detail views call `platform.current()` and render rows exactly as today. Row labels stay stable across OSes where the meaning is the same, so history, summary sections and the mind see the same identities.

### 5.2 Linux sources

| Family | Linux source (no root) | Desktop only |
|---|---|---|
| host | `/etc/os-release`, `uname`, `/sys/class/dmi/id/*` (readable fields), `/proc/cpuinfo`, `/sys/class/drm` | displays |
| cpu, memory | `/proc/stat`, `/proc/meminfo`, `/proc/pressure/*` | |
| network | `ip -j addr/route/link`, `/sys/class/net/*`, `resolvectl status` or `/etc/resolv.conf`, `nmcli -t` when present | Wi-Fi via `nmcli`/`iw` |
| sockets, traffic | `ss -Htanup` (`-i` for byte counters), `/proc/<pid>/fd` for own processes | |
| processes | `/proc/<pid>/{stat,status,cmdline,cwd}`, `ps` as fallback; `comm` is 15 chars, so identity uses argv[0] | |
| storage | `findmnt -J`, `lsblk -J`, `os.statvfs`, `/proc/diskstats`, `/sys/block/*/device` (SMART needs root: shown as such) | removable media |
| services | `systemctl --user` and `systemctl` (system, read-only) `list-units --output=json`, `systemctl show`, unit files for descriptions | |
| logs | `journalctl -o json` (bounded, `--since`), `journalctl -f` for live, `/var/log` readable files, `~/.local/state` | |
| apps | `/proc` matched to `.desktop` files (XDG `applications/`), flatpak and snap metadata | front app on X11 (`xprop`) and GNOME/KDE where exposed; otherwise absent |
| devices | `bluetoothctl` (read), `/sys/bus/usb`, `boltctl`, `/proc/asound` or PipeWire `pw-dump`, `/sys/class/video4linux`, `/proc/bus/input/devices` | yes |
| power | `/sys/class/power_supply/*`, `upower -d` | battery |
| GPU | NVIDIA `nvidia-smi --query-gpu … --format=csv` and `--query-compute-apps`; AMD `rocm-smi --json` or `/sys/class/drm/card*/device/{gpu_busy_percent,mem_info_vram_*}`; Intel `/sys/class/drm` basic | |
| firewall | `ufw status` / `firewall-cmd --state` when readable; nftables rules need root: "needs root — run: sudo nft list ruleset" | |
| VPN | `nmcli con show --active` (vpn, wireguard), `wg show` when readable, `tun*`/`wg*` interfaces, `tailscale status --json` | |
| Copy | `wl-copy` (Wayland), `xclip`/`xsel` (X11) | yes |

Each command is a fixed argv with a timeout, through one runner (`platform/run.py`) that records output in fixture mode.

### 5.3 Security lists per OS

- **Lazy's `CHECKS`** moves to `platform/checks.py` as `CHECKS = {"darwin": (...), "linux": (...)}` with absolute paths resolved once at start (`/usr/bin/ip`, `/usr/sbin/ip` …) and only from system directories. Proposed Linux set (read-only): `ip -br addr`, `ip route show default`, `ip route`, `ip -d link`, `resolvectl status`, `cat /etc/resolv.conf`, `ss -Htlnp`, `ps -axo pid,ppid,user,%cpu,%mem,etime,command`, `systemctl --user list-units --no-pager`, `systemctl list-units --type=service --no-pager`, `df -h -l`, `free -b`, `cat /etc/os-release`, `uname -a`, `ls`, `docker` (read-only subcommands as today); `port:N` → `ss -Htanp sport = :N or dport = :N`; `pid:N` → `ps -p N -o …`. `tests/structure/security.json` gains the Linux list; **the owner approves it** (§8).
- **Router `careful` list** gains `systemctl`, `nmcli`, `ip`, `iptables`, `nft`, `mount`, `umount`, `loginctl`, `apt`, `dnf`, `snap`, `flatpak`.
- **Redaction** gains `wl-paste`, `xclip -o`, `xsel -o`, `secret-tool`, `kwallet-query`.
- **Actions** on Linux: Wi-Fi `nmcli radio wifi on|off`; VPN `nmcli connection up|down <name>`; Tailscale `tailscale up|down` (when the user is the Tailscale operator; otherwise the row says "needs `sudo tailscale set --operator=$USER` once" and offers nothing); stop/kill unchanged (`os.kill` after a live re-check of the process, matching by argv[0], not the truncated `comm`). All behind the existing y/n confirmation and MCP guard.
- **Never sudo.** Anything needing root is displayed with the exact command for the owner to run.

### 5.4 Shells, tools and install

- **zsh stays required for Lazy** (its relay and `terminal.zsh` are zsh). The installer adds `zsh` to its tools step like `tmux`: on PATH, else Homebrew-on-Linux when user-writable, else the user-space toolchain (conda-forge has `zsh`), else the `sudo apt/dnf install zsh` line printed. Other panes don't need zsh; `/bin/zsh` literals become the resolved path.
- `install.yaml` gains the optional desktop helpers per distro, printed as one line (never run): `network-manager`, `iw`, `bluez`, `upower`, `pipewire-bin`, `wl-clipboard`/`xclip`, `smartmontools`, `nvidia-utils`/`rocm-smi`.
- `--check` reports which families are available on this machine ("Wi-Fi: no wireless device", "GPU: nvidia-smi found").

### 5.5 Desktop or server: found, not configured

The adapter probes once at start and on demand (`capabilities() -> set[str]`: `wifi`, `bluetooth`, `battery`, `displays`, `audio`, `camera`, `front_app`, `clipboard`, `gpu.nvidia`, `gpu.amd`, `networkmanager`, `systemd_user`, `journal`). Panels and rows for a missing capability are not shown (no "Unavailable" clutter on a server); `--check`, the Rail's Machine panel and the summary's identity section list what was found.

### 5.6 The knowledge library on Linux

Design 26 §4.3's Linux column becomes the `linux` indexer sources: `man` (system and `/usr/local`), `/usr/share/doc`, `dpkg -L`/`rpm -qd` package docs (read-only queries), `.desktop` files for apps, `/etc` (readable files only, masked) and `~/.config` for settings, the desktop's `recently-used.xbel` plus the journal, shell history and git for usage. The never-read list gains Linux paths (`~/.local/share/keyrings`, `~/.pki`, `~/.mozilla`, `~/.config/google-chrome`, `~/.config/chromium`, `~/.thunderbird`, `/etc/shadow` and other unreadables are simply refused).

### 5.7 Testing

- **Golden tests first (no behaviour change on macOS):** before moving any macOS parser, capture today's rows for every job and view from the existing fixtures; after the move, the same fixtures must produce identical rows.
- **Fixture recording:** `lucytop.py --capture-fixtures DIR` (owner-run, read-only) runs every adapter command once on a real machine, **masks** the output (secrets, MAC addresses, hostnames, IPs replaced by stable placeholders) and writes it as fixture files; the owner reviews them before they go into `tests/fixtures/linux/<distro>-<kind>/`. The runner in fixture mode reads them instead of running commands.
- **Containers:** `tests/linux/Dockerfile.ubuntu`, `Dockerfile.fedora` (Python 3.11+, tmux, zsh, procps, iproute2; no network at test time) and `./scripts/linux-tests.sh` (`docker build` + `docker run --network none` the full suite with `LUCYTOP_PLATFORM=linux` and the fixture sets). Run on demand from the Mac (Docker is already there) and before every Linux merge; recorded in Services & Tasks later.
- **Real desktop check** once per release on a VM or spare machine, recorded as a checklist in the runbook.

### 5.8 Wording

The runbook, `lucytop_claude.md`, `lucy_control_claude.md`, Lazy's prompts and `config/README.md` stop assuming macOS: OS-specific recipes are tagged `[macOS]`/`[Linux]`, and the summary core states the OS so Lucy and Lazy choose the right commands.

## 6. Build order (for the plan)

1. `platform/` skeleton, record types, runner with fixture mode, **macOS adapter extracted with golden tests** (no behaviour change).
2. Linux core: host, CPU, memory, processes, sockets, storage, services, logs (server-complete).
3. Linux network and VPN, Tailscale, firewall (read).
4. Linux desktop: Wi-Fi, Bluetooth, USB, audio/camera, input, battery, displays, apps and front app, clipboard.
5. Actions per OS behind the guard; Lazy `CHECKS`, `inspect_local`, `machine.py`, router and redaction lists.
6. GPU (NVIDIA, AMD, Intel basic).
7. Installer: zsh, desktop helper lines, `--check` capabilities.
8. Knowledge indexers' Linux sources and never-read additions.
9. Container harness, fixture capture, wording, docs.

## 6a. Settled after the builder check (design partner's calls)

1. **Records with extras; what the owner sees stays identical.** Every record type carries `extras: list[tuple[str, str]]` (ordered label/value pairs) for OS-specific facts (macOS: Identifier, Part number, Metal, OS loader, Firmware, Serial; Linux: kernel flags, distro variant…). Jobs render the record fields and then its extras, so macOS rows come out the same. Raw-text jobs (`interface_details`, `firewall`, `exit_log`) become structured on both OSes; the panes render records instead of parsing BSD text. **The "no change on macOS" proof compares what the owner and the AIs see** (panel rows, detail views, summary sections, MCP `snapshot` text), not the store's internal shape. A changed stored shape starts a fresh history baseline once, through the existing key-scheme marker (no flood of change rows).
2. **Fixture mode covers every source, not only commands.** The runner (`platform/run.py`) wraps commands, file reads (`/proc`, `/sys`, `/etc`), `os.statvfs`, and the ctypes calls (Mach ticks, process argv) as named probes. A recording stores each probe's result, so a fixture set replays a whole machine.
3. **Capabilities hide rows on both OSes.** A row family whose capability is missing is not shown on macOS either (a Mac without a battery loses its "Unavailable" battery row: an intended, small change). The golden comparison excludes capability-gated rows, and `ui.panels` entries gain an optional `needs:` capability key.
4. **Golden fixtures for macOS come from a real capture.** Step 1 adds `--capture-fixtures` first and runs it on a Mac (masked, reviewed by the owner) before any parser moves. Hand-written fixtures are used only for unit-level parser tests.
5. **Linux fixtures without a real machine are provisional.** Families that containers can't exercise (systemd user manager, journald, NetworkManager, BlueZ, upower, PipeWire, GPUs) are built against fixtures written from documentation and marked `provisional`. Development and fixture captures use the local Ubuntu LTS VM (Lima, `lucytop-ubuntu`). A correction pass on a real Linux machine comes later (owner, Dec 13); it does not block the next stages.

## 7. Constraints

- Discover, don't hard-code: tools and paths are probed; distro differences are handled by what exists, not by distro name (the name is only for messages and install lines).
- Never freeze: every adapter call bounded (`platform.call_timeout`), on the existing pools.
- Never sudo; never touch the owner's machines in tests; fixtures are masked and owner-reviewed.
- Security lists in code, per OS; owner approves additions.
- Settings in config (`platform.*`: timeouts, capability probes on/off).

## 8. Calls for the owner

1. **Approve design 27** as written.
2. **Approve the Linux `CHECKS` set** in §5.3 (a security-list addition) and the Linux actions (Wi-Fi, VPN, Tailscale, Copy).
3. **Fixture capture:** when a Linux machine is available, the owner runs `--capture-fixtures` on it (Ubuntu or Fedora, desktop and server if possible) and reviews the masked output before it is committed. Which Linux machines do you have, or should we start from container-only fixtures and a VM?
