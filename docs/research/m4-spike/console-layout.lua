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
        local left = ctx:column(1, 2)
        local right = ctx:column(2, 2)
        for i, t in ipairs(hud) do
            t:place({ x = left.x, y = left.y + (i - 1) * left.h / #hud, w = left.w, h = left.h / #hud })
        end
        for i, t in ipairs(rest) do
            t:place({ x = right.x, y = right.y + (i - 1) * right.h / #rest, w = right.w, h = right.h / #rest })
        end
    end,
})

hl.config({ general = { layout = "console" } })
