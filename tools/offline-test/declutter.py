"""Overlapping icons (Declutter.lua) in Lua 5.1: python -P tools/offline-test/declutter.py.

Which icons a pass hides or moves, against stubbed pin sets: townsfolk give way to the other icons (quests,
flight masters ...), never to each other.
"""
from pathlib import Path
import unittest

from lupa.lua51 import LuaRuntime


ROOT = Path(__file__).resolve().parents[2] / "OpenMap"
DECLUTTER = ROOT / "Map" / "Declutter.lua"

STUB = r"""
NOW, frames = 0, {}
GetTime = function() return NOW end
geterrorhandler = function() return error end
CreateFrame = function()
	local f = { scripts = {}, shown = true }
	function f:SetScript(k, fn) self.scripts[k] = fn end
	function f:Hide() self.shown = false end
	function f:Show() self.shown = true end
	frames[#frames + 1] = f
	return f
end
local visible = { IsVisible = function() return true end }
function visible:GetCenter() return 400, 300 end
function visible:GetWidth() return 800 end
function visible:GetHeight() return 600 end
function visible:GetEffectiveScale() return 1 end
-- a 14 px icon centred at x, y (screen px); SetPoint's offset moves it
function Pin(x, y)
	local p = { x = x, y = y, dx = 0, dy = 0, shown = true, anchor = {} }
	function p:GetCenter() return self.x + self.dx, self.y + self.dy end
	function p:GetEffectiveScale() return 1 end
	function p:GetWidth() return 14 end
	function p:GetHeight() return 14 end
	function p:GetAlpha() return 1 end
	function p:IsShown() return self.shown end
	function p:IsVisible() return self.shown end
	function p:Show() self.shown = true end
	function p:Hide() self.shown = false end
	function p:GetParent() return visible end
	function p:ClearAllPoints() end
	function p:SetPoint(_, _, _, dx, dy) self.dx, self.dy = dx, dy end
	return p
end
sets = {}
function Set(key, pins) sets[key] = { pins = pins, frame = visible } end
S = { PinSets = function() return sets end, Roots = function() return nil, visible end }
function S.AddPin(set, x, y) local p = Pin(x, y) set.pins[#set.pins + 1] = p return p end
function S.SetPinSetOn() end
mod = { defaults = {}, db = { declutter = "hide" } }
ns = { MapStitch = S, GetModule = function() return mod end }
function Pass()
	S.Declutter()
	NOW = NOW + 1                   -- (still past REST: the pass runs)
	ran = false
	for _, f in ipairs(frames) do if f.shown and f.scripts.OnUpdate then f.scripts.OnUpdate(f) ran = not f.shown end end
	assert(ran, 'a pass ran')
end
"""


class DeclutterTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute(STUB)
        core = (ROOT / "Core.lua").read_text(encoding="utf-8")
        self.lua.execute(core[core.index("local Safe = {}"):core.index("-- Events:")])
        self.lua.execute("local f = ...; f('OpenMap', ns)", self.lua.eval("loadstring")(DECLUTTER.read_text(encoding="utf-8")))

    def test_bad_geometry_cannot_run_away_in_either_grid_loop(self):
        # #780: stop a regression in Lua before it can allocate millions of grid cells.
        self.lua.execute("""
            debug.sethook(function() error('too much grid work') end, '', 100000)
            local huge, far = Pin(100, 100), Pin(1e30, 100)
            function huge:GetEffectiveScale() return 10000 end
            function S.ForeignPins(take) take(huge) take(far) end
            local wide, tall = Pin(200, 200), Pin(300, 300)
            function wide:GetWidth() return 1e9 end
            function tall:GetHeight() return 1e9 end
            local under, clear = Pin(104, 100), Pin(200, 200)
            Set("quests", { wide, Pin(100, 100) })
            Set("tf_vendor", { tall, under, clear })
            S.SetPinSetOn()
            assert(tall.shown and clear.shown and not under.shown, 'only a real icon can block another')
            S.ForeignPins, sets.quests = nil, nil
            mod.db.declutter = "move"
            Pass()
            assert(under.shown, 'fresh grid on the next pass')
            debug.sethook()
        """)

    def test_foreign_icon_and_frame_fallback_at_the_view_edge(self):
        self.lua.execute("""
            local p, t = Pin(500, 300), Pin(4, 100)
            p.icon = Pin(-2, 50)
            function p.icon:GetEffectiveScale() return 2 end
            function S.ForeignPins(take) take(p) end
            Set("tf_vendor", { t })
            Pass()
            assert(not t.shown, 'the scaled icon reaches inside the view')
            function p.icon:GetWidth() return 0 / 0 end
            p.x, p.y = 4, 100
            Pass()
            assert(not t.shown, 'use the parent when the icon has no usable size')
            function p:GetCenter() return nil, nil end
            Pass()
            assert(t.shown)
        """)

    def test_invalid_frame_values_are_ignored(self):
        self.lua.execute("""
            local p, t = Pin(100, 100), Pin(100, 100)
            Set("quests", { p }) Set("tf_vendor", { t })
            function issecretvalue(v) return v == 42 end
            for _, value in ipairs({ 0, -1, 0 / 0, math.huge }) do
                function p:GetEffectiveScale() return value end
                Pass()
                assert(t.shown)
            end
            function p:GetEffectiveScale() return 1 end
            function p:GetCenter() return 100, nil end
            Pass()
            assert(t.shown)
            function p:GetCenter() return 42, 100 end
            t.x = 43
            Pass()
            assert(t.shown, 'secret coordinates skipped')
        """)

    def test_grid_storage_follows_occupied_cells(self):
        self.lua.execute("""
            local _, view = S.Roots()
            local p = Pin(0, 0)
            function view:GetCenter() return p:GetCenter() end
            function S.ForeignPins(take) take(p) end
            collectgarbage("collect")
            local before = collectgarbage("count")
            -- One occupied cell per pass, at 2,500 different screen positions.
            for x = 1, 50 do
                for y = 1, 50 do
                    p.x, p.y = 48 * x + 24, 48 * y + 24
                    Pass()
                end
            end
            collectgarbage("collect")
            assert(collectgarbage("count") - before < 64, 'old positions still hold buckets')
        """)

    def test_many_townsfolk_do_not_use_up_the_grid_in_hide_mode(self):
        self.lua.execute("""
            local crowd, t = {}, Pin(500, 300)
            for i = 1, 500 do crowd[i] = Pin(110, 110) end
            Set("tf_vendor", crowd) Set("tf_rare", { t }) Set("quests", { Pin(500, 300) })
            Pass()
            assert(crowd[500].shown and not t.shown)
        """)

    def test_grid_budget_and_recovery(self):
        self.lua.execute("""
            local p, t = Pin(400, 300), Pin(400, 300)
            function p:GetWidth() return 230 end
            function p:GetHeight() return 230 end
            Set("tf_vendor", { t })
            local function many(take) for i = 1, 5000 do take(p) end end
            S.ForeignPins = many
            Pass()
            assert(t.shown, 'leave icons visible once the pass runs out of work')
            p.x = -500
            function S.ForeignPins(take) many(take) take(Pin(400, 300)) end
            Pass()
            assert(not t.shown, 'fresh budget, off-screen frames cost no cells')
        """)

    def test_a_failed_pass_releases_pins(self):
        self.lua.execute("""
            local p = Pin(100, 100)
            local refs = setmetatable({ p }, { __mode = "v" })
            function p:GetCenter() error('frame failed') end
            Set("quests", { Pin(200, 200), p })
            assert(not pcall(Pass))
            sets.quests, p = nil, nil
            collectgarbage("collect")
            assert(not refs[1], 'no reference left in the pool')
            local t = Pin(200, 200)
            Set("tf_vendor", { t })
            Pass()
            assert(t.shown, 'no box left over from the failed pass')
        """)

    def test_trainers_side_by_side_all_stay(self):
        # (Orgrimmar's Valley of Honor zoomed out a step: four trainers' icons touching, three were hidden)
        self.lua.execute("""
            a, b, c, d = Pin(100, 100), Pin(108, 100), Pin(116, 100), Pin(104, 106)
            Set("tf_prof_alchemy", { a }) Set("tf_prof_herbalism", { b }) Set("tf_profTrainer", { c, d })
            Pass()
            assert(a.shown and b.shown and c.shown and d.shown, 'no trainer hidden for another')
            assert(a.dx == 0 and b.dx == 0 and c.dx == 0 and d.dx == 0, "each on its own place")
        """)

    def test_townsfolk_still_give_way_to_a_quest(self):
        self.lua.execute("""
            q, t = Pin(100, 100), Pin(104, 100)
            Set("quests", { q }) Set("tf_prof_alchemy", { t })
            Pass()
            assert(q.shown and not t.shown, 'the trainer under the quest hidden')
            sets.quests = nil
            Pass()
            assert(t.shown, 'and back once the quest is gone')
        """)

    def test_a_new_townsfolk_icon_waits_for_the_pass(self):
        # (#690: townsfolk icons turned on came up for a split second, then the pass hid those under an icon)
        self.lua.execute("""
            q = Pin(100, 100)
            Set("quests", { q }) Set("tf_vendor", {})
            local under, free = S.AddPin(sets.tf_vendor, 104, 100), S.AddPin(sets.tf_vendor, 300, 300)
            assert(not under.shown and not free.shown, 'neither up before the pass')
            Pass()
            assert(not under.shown, 'the one under the quest never came up')
            assert(free.shown, 'the free one shown by the pass')
            local quest = S.AddPin(sets.quests, 200, 200)
            assert(quest.shown, 'only the townsfolk wait')
        """)

    def test_a_townsfolk_icon_put_aside_stays_so_out_of_view(self):
        # (it was shown again as it left the view, then up for REST as it came back: a flash on every zoom)
        self.lua.execute("""
            local hidden = { IsVisible = function() return false end }
            q, t = Pin(100, 100), Pin(104, 100)
            Set("quests", { q }) Set("tf_vendor", { t })
            Pass()
            assert(not t.shown)
            sets.tf_vendor.frame = hidden
            Pass()
            assert(not t.shown, 'still aside out of view')
            sets.quests = nil
            sets.tf_vendor.frame = { IsVisible = function() return true end }
            assert(not t.shown, 'not up before the pass')
            Pass()
            assert(t.shown, 'shown by the pass, room now')
        """)

    def test_off_shows_every_townsfolk_icon_at_once(self):
        self.lua.execute("""
            mod.db.declutter = "off"
            Set("tf_vendor", {})
            assert(S.AddPin(sets.tf_vendor, 100, 100).shown)
        """)

    def test_move_puts_townsfolk_beside_each_other_first(self):
        self.lua.execute("""
            mod.db.declutter = "move"
            a, b = Pin(100, 100), Pin(104, 100)
            Set("tf_innkeeper", { a }) Set("tf_vendor", { b })
            Pass()
            assert(a.shown and b.shown)
            assert(a.dx == 0 and (b.dx ~= 0 or b.dy ~= 0), 'the lesser one moved beside it')
            mod.db.declutter = "hide"
            Set("quests", { Pin(104, 100) })
            Pass()
            assert(b.dx == 0 and b.dy == 0 and not b.shown, 'check the original place after moving')
        """)


if __name__ == "__main__":
    unittest.main()
