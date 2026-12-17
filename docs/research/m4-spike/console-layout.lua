-- Spike (#119): the console layout. The HUD takes the left half and the
-- Workbench's Chromium window the right half, whichever maps first. Any other
-- tiled window is stacked under the right half's column.
local HUD_CLASS = "tw.uncharted.taipeipulse"

hl.layout.register("console", {
    recalculate = function(ctx)
        local hud, rest = {}, {}
        for _, t in ipairs(ctx.targets) do
            if t.window and t.window.class == HUD_CLASS then
                table.insert(hud, t)
            else
                table.insert(rest, t)
            end
        end
        if #hud == 0 or #rest == 0 then
            -- One side missing: whatever is there fills the screen, one row each.
            for i, t in ipairs(ctx.targets) do t:place(ctx:row(i, #ctx.targets)) end
            return
        end
        local left = ctx:column(1, 2)  -- columns count from 1
        local right = ctx:column(2, 2)
        for i, t in ipairs(hud) do
            t:place({ x = left.x, y = left.y + (i - 1) * left.h / #hud, w = left.w, h = left.h / #hud })
        end
        for i, t in ipairs(rest) do
            t:place({ x = right.x, y = right.y + (i - 1) * right.h / #rest, w = right.w, h = right.h / #rest })
        end
    end,
})

-- A Lua layout registers as "lua:<name>": plain "console" silently falls back to dwindle (#119 F1).
hl.config({ general = { layout = "lua:console" } })
hl.workspace_rule({ workspace = "1", layout = "lua:console" })
-- Hyprland 0.57.2 opens a donation window on a fresh home (#119).
hl.config({ ecosystem = { no_donation_nag = true, no_update_news = true } })
