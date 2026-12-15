"""Flight masters' learned state (Map/Flights.lua), against a stubbed client; run with
python -P tools/offline-test/flights.py. Needs lupa.

Pass --diagnose to simulate one character whose locked flight points are marked learned."""
from pathlib import Path
import sys
import unittest

from lupa.lua51 import LuaRuntime

ROOT = Path(__file__).resolve().parents[2] / "OpenMap"
FLIGHTS = (ROOT / "Map/Flights.lua").read_text(encoding="utf-8")

STUB = r"""
local function Frame()
	local f = { shown = true }
	function f:SetShown(on) self.shown = on and true or false end
	function f:IsShown() return self.shown end
	function f:Show() self.shown = true end
	function f:Hide() self.shown = false end
	function f:CreateTexture()
		local t = Frame()
		function t:SetDesaturated(on) self.desaturated = on end
		for _, k in ipairs({ "SetPoint", "ClearAllPoints", "SetSize", "SetVertexColor", "SetAlpha" }) do t[k] = function() end end
		return t
	end
	function f:SetScript(event, fn) self[event] = fn end
	for _, k in ipairs({ "SetSize", "SetPoint", "ClearAllPoints" }) do f[k] = function() end end
	return f
end
S = {}
function S.IsBuilt() return true end
local pinSets = {}
function S.PinSet(key)
	local set = { pins = {} }
	pinSets[key] = set
	return set
end
function S.AddPin(set, u, v, look) local p = Frame() p.Icon = p:CreateTexture() set.pins[#set.pins + 1] = p return p end
function S.FromYards(c, x, y) return 0.5, 0.5 end
function S.Look() end
setmetatable(S, { __index = function() return function() end end })
mod = { defaults = {}, db = { flight = true, foundOnly = false }, char = { flightsKnownV = 2 } }
ns = { MapStitch = S, MapFlights = {
	nodes = { [1] = { "Crossroads, The Barrens", 1, 0, 0, 3 }, [2] = { "Orgrimmar, Durotar", 1, 0, 0, 3 } },
	paths = {} },
	L = setmetatable({}, { __index = function(_, k) return k end }), Safe = { Call = function(f, ...) return f(...) end } }
function ns:GetModule() return mod end
function ns.RegisterEvent(_, e, fn) events[e] = fn end
function ns:Print() end
events = {}
-- the game's world-map list has one discovered and one undiscovered node
taxi = { { nodeID = 1, isUndiscovered = true, name = "Crossroads, The Barrens" }, { nodeID = 2, isUndiscovered = false, name = "Orgrimmar, Durotar" } }
C_TaxiMap = { GetTaxiNodesForMap = function() return taxi end }
local taxiRows = {}
function NumTaxiNodes() return #taxiRows end
function TaxiNodeName(i) return ns.MapFlights.nodes[taxiRows[i].id][1] end
function TaxiNodeGetType(i) return taxiRows[i].kind end
function OpenTaxiMap(...)
	taxiRows = { ... }
	events.TAXIMAP_OPENED()
end
C_Timer = { After = function() end }
function UnitFactionGroup() return "Horde" end
function UnitClass() return "Warrior", "WARRIOR" end
function hooksecurefunc() end
GameTooltip = {}
function GameTooltip:SetOwner() self.lines = {} end
function GameTooltip:AddLine(text) self.lines[#self.lines + 1] = text end
function GameTooltip:Show() end
GameTooltip_Hide = function() end
function FlightPinState(id)
	for _, pin in ipairs(pinSets.flight.pins) do
		if pin.node == id then
			pin.OnEnter(pin)
			return pin:IsShown(), pin.Icon.desaturated, GameTooltip.lines[2]
		end
	end
end
bit = { band = function(a, b) local r, p = 0, 1 while a > 0 and b > 0 do if a % 2 == 1 and b % 2 == 1 then r = r + p end a, b, p = math.floor(a / 2), math.floor(b / 2), p * 2 end return r end }
tinsert, wipe = table.insert, function(t) for k in pairs(t) do t[k] = nil end return t end
"""


def load_flights(client="Forever"):
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute(STUB)
    lua.globals().ns.Client = client
    lua.execute("local f = assert(loadstring(...)) f('OpenMap', ns)", FLIGHTS)
    lua.execute("mod:SetupFlights() mod:BuildFlights()")
    return lua


class FlightTests(unittest.TestCase):
    def setUp(self):
        self.lua = load_flights()
        self.pin_state = self.lua.globals().FlightPinState

    def test_world_map_flags_before_a_taxi_scan(self):
        self.assertEqual(self.pin_state(1), (True, True, "Not learned"))
        self.assertEqual(self.pin_state(2), (True, False, "Learned"))

    def test_learning_flights_requests_one_overlap_check(self):
        self.lua.execute("""
            local checks = 0
            S.Declutter = function() checks = checks + 1 end
            mod.db.foundOnly, mod.db.declutter = true, "hide"
            OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "DISTANT" })
            assert(checks == 1 and FlightPinState(1) and not FlightPinState(2))
            mod.db.declutter = "off"
            events.TAXI_NODE_STATUS_CHANGED()
            assert(checks == 1)
        """)

    def test_taxi_map_marks_this_characters_pins_and_found_only_filters_them(self):
        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "DISTANT" })')
        self.assertEqual(self.pin_state(1), (True, False, "Learned"))
        self.assertEqual(self.pin_state(2), (True, True, "Not learned"))

        self.lua.execute("mod.db.foundOnly = true mod.RefreshFlightsFound()")
        self.assertEqual(self.pin_state(1), (True, False, "Learned"))
        self.assertEqual(self.pin_state(2), (False, True, "Not learned"))

    def test_taxi_map_keeps_learned_points_absent_from_later_scans(self):
        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" })')
        self.lua.execute('OpenTaxiMap({ id = 2, kind = "REACHABLE" })')
        self.lua.execute("OpenTaxiMap()")
        self.assertEqual(self.pin_state(1), (True, False, "Learned"))
        self.assertEqual(self.pin_state(2), (True, False, "Learned"))

    def test_taxi_map_records_an_uncached_unreachable_point(self):
        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" })')
        saved = 'mod.char.flightsKnown["Orgrimmar, Durotar"]'
        self.assertIsNone(self.lua.eval(saved))

        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "UNREACHABLE" })')
        self.assertIs(self.lua.eval(saved), True)
        self.assertEqual(self.pin_state(2), (True, False, "Learned"))

    def test_taxi_map_prefers_a_learned_row_when_names_match(self):
        reachable = '{ id = 1, kind = "REACHABLE" }'
        distant = '{ id = 2, kind = "DISTANT" }'
        for first, second in ((reachable, distant), (distant, reachable)):
            with self.subTest(first=first, second=second):
                lua = load_flights()
                lua.execute("""
                    ns.MapFlights.nodes[2][1] = taxi[1].name
                    taxi[2].name = taxi[1].name
                """)
                lua.execute(f"OpenTaxiMap({first}, {second})")
                self.assertIs(lua.eval('mod.char.flightsKnown["Crossroads, The Barrens"]'), True)

    def test_taxi_map_clears_a_saved_point_reported_as_distant(self):
        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "REACHABLE" })')
        self.assertEqual(self.pin_state(2), (True, False, "Learned"))
        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "UNREACHABLE" })')
        self.assertEqual(self.pin_state(2), (True, False, "Learned"))
        self.lua.execute('mod.db.foundOnly = true OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "DISTANT" })')
        self.assertIsNone(self.lua.eval('mod.char.flightsKnown["Orgrimmar, Durotar"]'))
        self.assertEqual(self.pin_state(1), (True, False, "Learned"))
        self.assertEqual(self.pin_state(2), (False, True, "Not learned"))

        self.lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "REACHABLE" })')
        self.assertEqual(self.pin_state(2), (True, False, "Learned"))

    def test_retail_keeps_a_saved_point_reported_as_distant(self):
        lua = load_flights("Retail")
        lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "REACHABLE" })')
        lua.execute('OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "DISTANT" })')
        self.assertEqual(lua.globals().FlightPinState(2), (True, False, "Learned"))


def diagnose():
    lua = load_flights()
    lua.execute("""
        mod.db.foundOnly = true
        taxi[1].isUndiscovered = false
        taxi[3] = { nodeID = 99, isUndiscovered = true }
        mod.RefreshFlightsFound()
    """)
    cases = [
        ("Before opening the taxi map", ""),
        ("Taxi map gives no rows", "OpenTaxiMap()"),
        (
            "Taxi map reports Orgrimmar as DISTANT",
            'OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "DISTANT" })',
        ),
        (
            "Taxi map reports Orgrimmar as UNREACHABLE",
            'OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "UNREACHABLE" })',
        ),
        (
            "Later taxi map reports Orgrimmar as DISTANT",
            'OpenTaxiMap({ id = 1, kind = "CURRENT" }, { id = 2, kind = "DISTANT" })',
        ),
    ]
    for label, update in cases:
        lua.execute(update)
        print(label)
        print(f"  {lua.eval('mod.FlightStatus()')}")
        shown, _, state = lua.globals().FlightPinState(2)
        print(f"  Orgrimmar is {'shown' if shown else 'hidden'} and says {state}.")


if __name__ == "__main__":
    if sys.argv[1:] == ["--diagnose"]:
        diagnose()
    else:
        unittest.main()
