# 0001: Omarchy-Lite on Unencrypted Arch GCE with Headless Lavapipe

Status: accepted

We boot a self-built, unencrypted x86_64 Arch Linux GCE image (`arch-base-xo`, built via an ephemeral Debian Spot builder) on an `e2-standard-4` Spot VM (`30 GB pd-standard`, IAP-only SSH, NTD 100 billing alert), and layer **Omarchy-Lite** (Hyprland + `colors.toml` theme engine + hooks + loopback `wayvnc`) over Mesa Lavapipe (`vulkan-swrast`) without a cloud GPU.

## Considered Options

- **Official Omarchy ISO:** Enforces interactive LUKS full-disk encryption over Btrfs, which blocks unattended GCE cloud boots.
- **GCP ARM (`t2a`/`c4a`):** Upstream Omarchy is x86_64-only and assumes x86_64 packages/binaries.
- **Cloud GPU (`L4`/`T4`):** Adds hardware GPU hourly costs that exceed the PoC's NTD 100 budget guardrail.

## Consequences

- Headless Hyprland disables blur and heavy animations to keep CPU usage bounded under software Vulkan.
- `expo/exact` retains `tiny-skia` as an explicit CPU fallback if `vello`/Lavapipe exhibits rendering artifacts.
