-- Omarchy-Lite's Hyprland config (#46): on the vkms virtual display, rendered
-- by Mesa in software (#65), streamed by wayvnc. Hyprland 0.55+ reads hyprland.lua in place of hyprland.conf.

-- vkms's one output, Virtual-1 (#65); wayvnc streams the first output.
hl.monitor({
    output   = "",
    mode     = "1920x1080@60",
    position = "auto",
    scale    = 1,
})

hl.config({
    general = {
        gaps_in     = 5,
        gaps_out    = 10,
        border_size = 2,

        -- Fixed, not themed (#35): Tokyo Night's accent and muted colors.
        -- Theming them means vendoring more of Omarchy; see omarchy/README.md.
        col = {
            active_border   = "rgb(7aa2f7)",
            inactive_border = "rgb(414868)",
        },
    },

    -- Software rendering: no blur, shadows or animations, to keep the CPU free
    -- (docs/research/omarchy-headless-wayland.md).
    decoration = {
        rounding = 0,
        shadow   = { enabled = false },
        blur     = { enabled = false },
    },

    animations = {
        enabled = false,
    },

    misc = {
        disable_hyprland_logo   = true,
        disable_splash_rendering = true,
    },
})
