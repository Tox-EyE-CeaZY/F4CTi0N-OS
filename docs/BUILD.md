# Building, installing, updating

## CI (GitHub Actions)
| Workflow | Trigger | Output |
|----------|---------|--------|
| `build-image.yml` | push to main, daily 06:00 UTC, manual | `ghcr.io/<owner>/<repo>:stable` + dated tag. Installed systems update from this. |
| `release.yml` | manual (Actions → Release → version) | GitHub Release + both ISOs attached |
| `build-iso.yml` | release published / manual | `<repo>-interactive.iso`, `<repo>-autoinstall-ERASES-DISK.iso` |
| `tests.yml` | pull requests | pytest + shell syntax |

The GHCR package must be **public** (repo Settings → Packages → visibility) so installed machines can pull updates without credentials.

## Installing
1. Download the ISO from Releases. GitHub limits release files to 2 GiB and the ISO is ~6 GB, so it is published in parts (`…iso.part00`, `.part01`, …). Put all parts in one folder and join them:
   - Windows (cmd): `copy /b f4cti0n-os-interactive.iso.part00+f4cti0n-os-interactive.iso.part01+f4cti0n-os-interactive.iso.part02+f4cti0n-os-interactive.iso.part03 f4cti0n-os-interactive.iso`
   - Linux/macOS: `cat f4cti0n-os-interactive.iso.part* > f4cti0n-os-interactive.iso`
   - Verify with `sha256sum -c f4cti0n-os-interactive.iso.sha256`. (Signed-in GitHub users can also download the whole ISO as a workflow artifact from the Actions run.)
   Then write it to a USB stick (balenaEtcher, Rufus (DD mode) or `dd`).
2. Boot it. On a Mac: hold **Option (⌥)** at the chime and pick "EFI Boot". With a broken built-in keyboard, a USB keyboard works for this one step.
   - **interactive**: normal installer; needs a mouse or keyboard once.
   - **autoinstall**: no input at all. Erases the largest internal disk after a 30 s on-screen countdown (pull the stick to cancel), installs, reboots into F4CTi0N.
   - **Slow step is normal:** at "Deployment starting: /run/install/repo/container" the installer copies the whole system image off the USB stick. It can sit there for **20–40+ minutes** with the progress bar frozen (seen on the 2015 MacBook Pro). Don't power off or pull the stick; it finishes on its own. A USB 3 stick in a USB 3 port is fastest. The autoinstall ISO prints this warning on screen before the step starts.
3. First boot creates the `tv` user and lands on Home. If no remote/controller is found, pairing mode starts automatically: hold your Xbox controller's pair button near the machine.

## Updates
- OS: `faction-update-system.timer` → `bootc upgrade` every ~6 h (staged, applied at next reboot). Settings shows "Update ready". `faction-updater rollback` or pick the previous entry in the boot menu.
- Apps: `faction-update-apps.timer` (user) → Flatpak + add-ons from their declared update source. Deferred while something is playing.
- Manual: `faction-updater check`, `faction-updater status`.

## Local build (any Linux with podman)
```
sudo podman build -f image/Containerfile -t localhost/faction:dev .
# test in a VM: switch an existing Bazzite/Fedora Atomic install
sudo bootc switch --transport containers-storage localhost/faction:dev
```
