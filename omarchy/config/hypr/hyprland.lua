-- Omarchy-Lite's Hyprland config (#46): on the vkms virtual display, rendered
-- by Mesa in software (#65), streamed by wayvnc. Hyprland 0.55+ reads hyprland.lua in place of hyprland.conf.

-- vkms's one output, Virtual-1 (#65); wayvnc streams the first output.
hl.monitor({
    output   = "",
    mode     = "1920x1080@60",
    position = "auto",
    scale    = 1,
})

-- The Console's layout (#131, decided in #122 Q10; from the #119 spike): the
-- HUD takes the left half and every other tiled window (the Workbench's
-- Chromium window) the right half, whichever maps first. With one side
-- missing, whatever is there fills the screen, one row each. It must stay
-- fast and error-free: a callback that errors or takes over 50 ms falls back
-- to a grid in map order (#119 F1).
local HUD_CLASS = "tw.uncharted.taipeipulse"

hl.layout.register("console", {
    recalculate = function(ctx)
        local hud, others = {}, {}
        for _, t in ipairs(ctx.targets) do
            if t.window and t.window.class == HUD_CLASS then
                table.insert(hud, t)
            else
                table.insert(others, t)
            end
        end
        if #hud == 0 or #others == 0 then
            for i, t in ipairs(ctx.targets) do t:place(ctx:row(i, #ctx.targets)) end
            return
        end
        local left = ctx:column(1, 2)  -- columns count from 1
        local right = ctx:column(2, 2)
        for i, t in ipairs(hud) do
            t:place({ x = left.x, y = left.y + (i - 1) * left.h / #hud, w = left.w, h = left.h / #hud })
        end
        for i, t in ipairs(others) do
            t:place({ x = right.x, y = right.y + (i - 1) * right.h / #others, w = right.w, h = right.h / #others })
        end
    end,
})

hl.config({
    general = {
        -- On every workspace. A Lua layout registers as "lua:<name>": plain
        -- "console" silently falls back to dwindle (#119 F1).
        layout      = "lua:console",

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

    -- Hyprland 0.57 opens a donation window on a fresh home (#119).
    ecosystem = {
        no_donation_nag = true,
        no_update_news  = true,
    },
})
