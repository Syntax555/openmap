"""Map pin refreshes and codes in Lua 5.1 (Pins.lua): a code read back whole, notes with
spaces in them and all, and pins already on the map (the same place, whatever the note) not added again
(#522): python -P tools/offline-test/pins.py."""
from pathlib import Path
import re
import unittest

from lupa.lua51 import LuaRuntime


PINS = Path(__file__).resolve().parents[2] / "OpenMap" / "Map" / "Pins.lua"


def source(start, end):
    """Pins.lua from one line to the start of another (the file needs the whole map to load)"""
    text = PINS.read_text(encoding="utf-8")
    m = re.search(re.escape(start) + r".*?(?=" + re.escape(end) + ")", text, re.S)
    assert m, start + " in Pins.lua"
    return m.group(0)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            local function noop() end
            function CreateFrame() return { Hide = noop, SetScript = noop } end
            StaticPopupDialogs, C_Map = {}, { GetMapInfo = noop }
            reads, toggles, pins = 0, 0, {}
            group = { on = true, pins = {} }
            S = { PinSet = function() return group end, Rect = function(id) return id == 1429 end }
            function S.ClearPinSet(s) s.pins = {} end
            function S.SetPinSetOn(s, on) toggles = toggles + 1 s.on = on end
            function S.AddPin(s, u, v, look)
                local pin = { SetScript = noop, atlas = look.atlas }
                s.pins[#s.pins + 1] = pin
                return pin
            end
            mod = { defaults = {}, db = { pins = { list = pins, migrated = true } } }
            function mod.ToWorld(id, x, y) return x, y end
            function mod.WaypointPoint()
                reads = reads + 1
                if wp then return wp.map, wp.x, wp.y end
            end
            ns = { GetModule = function() return mod end, MapStitch = S,
                L = setmetatable({}, { __index = function(_, k) return k end }) }
            function Pin(x, map) return { map = map or 1429, x = x, y = .4, note = "" } end
            ui = { IsShown = function() return true end, SetText = function(self, s) self.label = s end,
                SetShown = noop, SetFormattedText = noop, SetColorTexture = noop }
        """)
        self.lua.execute(PINS.read_text(encoding="utf-8") + """
            mod:BuildMapPins()
            function OpenCards()
                list = { IsShown = ui.IsShown, head = ui, empty = ui, rows = {
                    { SetShown = ui.SetShown, text = ui, dot = ui } } }
                editor = { IsShown = ui.IsShown, pin = pins[1], follow = { SetText = ui.SetText } }
                ShowDrawing = function() end
                return editor.follow, RefreshList
            end
        """, "OpenMap", self.lua.globals().ns)

    def test_one_waypoint_per_refresh_including_list_and_editor(self):
        self.lua.execute("""
            for i = 1, 100 do pins[i] = Pin(i / 100) end
            local follow, refreshList = OpenCards()
            wp = Pin(.0101)
            mod.RefreshPins()
            assert(reads == 1 and toggles == 1)
            assert(group.pins[1].atlas == "Waypoint-MapPin-Tracked")
            assert(group.pins[2].atlas == "Waypoint-MapPin-Untracked")
            assert(follow.label == "Stop following" and ui.label:find("followed"))
            wp = pins[2]
            mod.RefreshPins()
            assert(reads == 2 and toggles == 2)
            assert(group.pins[2].atlas == "Waypoint-MapPin-Tracked")
            assert(follow.label == "Follow" and not ui.label:find("followed"))
            wp = nil
            mod.RefreshPins()
            assert(reads == 3 and group.pins[2].atlas == "Waypoint-MapPin-Untracked")
            wp = pins[1]
            refreshList()
            assert(reads == 4 and ui.label:find("followed"))
        """)

    def test_empty_pin_set_only_needs_real_visibility_changes(self):
        self.lua.execute("""
            pins[1] = Pin(.2, 999)
            mod.RefreshPins()
            assert(reads == 0 and toggles == 0)
            mod.SetPinsHidden(true)
            mod.RefreshPins()
            assert(reads == 0 and toggles == 1 and not group.on)
            mod.SetPinsHidden(false)
            assert(toggles == 2 and group.on)
            pins[2] = Pin(.3)
            mod.RefreshPins()
            assert(reads == 1 and toggles == 3)
            pins[2] = nil
            mod.RefreshPins()
            assert(reads == 1 and toggles == 4 and #group.pins == 0)
        """)


class CodeTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute("""
            function strtrim(s) return (s:gsub("^%s+", ""):gsub("%s+$", "")) end
            function strsplit(sep, s, n)
                local out, pos = {}, 1
                while true do
                    if n and #out == n - 1 then out[#out + 1] = s:sub(pos) break end
                    local a, b = s:find(sep, pos, true)
                    if not a then out[#out + 1] = s:sub(pos) break end
                    out[#out + 1] = s:sub(pos, a - 1)
                    pos = b + 1
                end
                return unpack(out)
            end
            tinsert = table.insert
            time = function() return 0 end
            printed = {}
            L = setmetatable({}, { __index = function(_, k) return k end })
            ns = { Print = function(_, fmt, ...) printed[#printed + 1] = fmt:format(...) end }
            S = { Rect = function(m) if m == 1429 or m == 1426 then return 0, 1, 0, 1 end end }
            db = { list = {}, nextId = 1 }
            function DB() return db end
            mod = { RefreshPins = function() end }
        """)
        consts = source("local CODE = ", "local NOTE_MAX")
        self.lua.execute(consts.replace("local ", "", 1) + " NOTE_MAX = 160 SHARE_MAX = 100 NEAR = 5e-4 "
                         "COLORS = { {}, {}, {}, {}, {} } "
                         "function Round(v) return math.floor(v * 1e4 + 0.5) / 1e4 end")
        clean = source("local function Clean(text)", "local function Same(")
        same = source("local function Same(", "-- the pin at a point")
        add = source("local function Add(", "local function Remove(")
        codes = source("local function Escape(note)", "-- pins someone shares")
        # (as globals, so the tests can call them)
        self.lua.execute("\n".join(s.replace("local function ", "function ") for s in (clean, same, add, codes)))

    def code(self, pins):
        self.lua.execute("db.list = {}")
        for m, x, y, note in pins:
            self.lua.globals().Add(m, x, y, note, 1)
        code = self.lua.globals().CodeOf(self.lua.eval("db.list"))
        self.lua.execute("db.list = {} db.nextId = 1")
        return code

    def test_notes_with_spaces_come_through_whole(self):
        code = self.code([(1429, 0.5, 0.5, "Copper vein by the farm"), (1429, 0.6, 0.6, "Iron, 50%; east"),
                          (1426, 0.1, 0.2, "")])
        pins = self.lua.globals().FromCode("  " + code + "  \r\n")
        self.assertEqual(len(pins), 3)
        self.assertEqual([pins[i].note for i in (1, 2, 3)], ["Copper vein by the farm", "Iron, 50%; east", ""])
        self.assertEqual((pins[3].map, pins[3].x, pins[3].y), (1426, 0.1, 0.2))

    def test_not_a_code(self):
        self.assertIsNone(self.lua.globals().FromCode("hello"))
        self.assertIsNone(self.lua.globals().FromCode("OMPINS1:   "))

    def test_pins_already_here_not_added_again(self):
        g = self.lua.globals()
        first = g.FromCode(self.code([(1429, 0.5, 0.5, "Copper vein"), (1429, 0.6, 0.6, "Iron")]))
        n, had = g.AddAll(first)
        self.assertEqual((n, had), (2, 0))
        # the same list shared again the next day: a note changed, one pin new
        again = g.FromCode(self.code([(1429, 0.5, 0.5, "Copper vein (rich)"), (1429, 0.6, 0.6, "Iron"),
                                      (1429, 0.7, 0.7, "Gold")]))
        self.lua.execute("db.list = {} db.nextId = 1")
        g.AddAll(first)
        n, had = g.AddAll(again)
        self.assertEqual((n, had), (1, 2))
        self.assertEqual(self.lua.eval("#db.list"), 3)
        self.assertEqual(self.lua.eval("db.list[1].note"), "Copper vein")   # (yours kept as it is)


if __name__ == "__main__":
    unittest.main()
