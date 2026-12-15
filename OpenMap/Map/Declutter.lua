--------------------------------------------------------------------------------
-- No icon over another. Once the view has been still for REST after a zoom or a pan, or icons
-- have come or gone, the icons in view are laid out from the most important down: one that would
-- touch an icon already kept is moved beside its place (a width over), or faded out (no alpha, no
-- mouse) when there's no room round it either, until a later pass has room for it.
-- A townsfolk icon is never hidden for another townsfolk one: where there's no room beside it, it stays on
-- its place over the other, as on the game's own map (trainers side by side in a city went one by one as the
-- map zoomed out, players' reports). Only the icons that aren't townsfolk hide it.
-- Only the townsfolk (vendors, trainers, mailboxes ...) give way: every other icon (dungeons, boats,
-- flight masters, quests, your own pins ...) stays as it is, and is only in their way; so are other
-- addons' icons on the map (Questie's), which aren't OpenMap's to move.
-- A townsfolk icon waits for a pass before it shows (a new one, one put aside before, one coming back into view):
-- shown at once, it was up for REST before the pass hid it, a flash on every zoom and every kind turned on (#690).
-- Cost: one pass over the icons in view, only after the view stops (not on every frame of a zoom).
--------------------------------------------------------------------------------

local _, ns = ...
local S = ns.MapStitch
local mod = ns:GetModule("worldmap")   -- (made by WorldMap.lua: this file loads after it, OpenMap.toc)
if not (S and mod) then return end

-- the menu's choice (Panel.lua): "hide" an icon that overlaps one more important, "move" it beside
-- its place first (hidden only when there's no room round it), or "off"
mod.defaults.declutter = "hide"

local REST = 0.12               -- seconds the view must be still before a pass
local PAD = 1                   -- screen px kept between two icons
local CELL = 48                 -- screen px: the grid the kept icons are looked up in
local MAX_ICON = 5 * CELL       -- padded screen px: at most 6 by 6 cells, even across a cell edge
local MAX_SCREEN = 65536        -- well beyond a screen's size or position in px
local MAX_WORK = 65536          -- cell visits and box comparisons per pass

-- sets laid out first (the higher the rank); NEVER: always kept; SKIP: lines and areas, not icons
local RANK = { waypoint = 100, ping = 100, group = 95, friends = 95, userpins = 90, notes = 90,
	quests = 80, questoffers = 75, dungeons = 70, flight = 65, boats = 60, zeppelins = 60 }
local FOREIGN = 85              -- other addons' icons: over OpenMap's quests' own
local NEVER = { waypoint = true, ping = true, group = true, friends = true, userpins = true, notes = true }
local SKIP = { route = true, routes = true, questiepaths = true, sketch = true, sketchLive = true,
	friendzones = true, exploreCount = true }
-- the townsfolk, by kind (Townsfolk.lua's keys); a kind not here: 43
local FOLK = { innkeeper = 57, classTrainer = 56, ammo = 55, repair = 54, banker = 53,
	auctioneer = 52, mailbox = 51, stable = 50, petTrainer = 49, profTrainer = 44, vendor = 42,
	spirit = 41, rare = 40 }

local function RankOf(key)
	if RANK[key] then return RANK[key] end
	if key:sub(1, 3) == "tf_" then
		local kind = key:sub(4)
		return FOLK[kind] or (kind:sub(1, 5) == "prof_" and 45) or 43
	end
	return 10
end

-- hidden / back (hidden, not see-through: a region at alpha 0 still costs its full size to draw)
local function Fade(pin, out)
	if out then
		if not pin.omClut then
			pin.omClut = true
			pin:Hide()
		end
	elseif pin.omClut then
		pin.omClut = nil
		pin:Show()
	end
end

-- A frame on the zoomed canvas can be enormous (#780). Only index icon-sized boxes.
-- Bound the centre too, since adding 1 to a very large coordinate can leave it unchanged.
local function Box(f, limit)
	local x, y = f:GetCenter()
	local w, h = f:GetWidth(), f:GetHeight()
	local s = f:GetEffectiveScale()
	if not ns.Safe.Finite(x, y, w, h, s) or s <= 0 or w <= 0 or h <= 0 then return end
	x, y = x * s, y * s
	w, h = w * s + PAD, h * s + PAD
	limit = limit or MAX_ICON
	if math.abs(x) > MAX_SCREEN or math.abs(y) > MAX_SCREEN or w > limit or h > limit then return end
	local hw, hh = w / 2, h / 2
	return x - hw, y - hh, x + hw, y + hh
end

-- an OpenMap icon moved off its place by (dx, dy) screen px (0, 0: back on it): two icons at one
-- NPC (an ammo vendor who repairs) side by side, not one hidden
local function Shift(pin, dx, dy)
	if (pin.omDX or 0) == dx and (pin.omDY or 0) == dy then return end
	if not pin.anchor then return end
	local s = pin:GetEffectiveScale()
	if not ns.Safe.Finite(s) or s <= 0 then return end
	pin:ClearAllPoints()
	pin:SetPoint("CENTER", pin.anchor, "TOPLEFT", dx / s, dy / s)
	pin.omDX, pin.omDY = dx, dy
end
-- where to try an icon, in its own widths from its place: on it, then round it
-- (out to two widths: a small icon beside a bigger one needs more than its own width)
local TRY = { { 0, 0 } }
for _, d in ipairs({ 1, 1.5, 2 }) do
	for _, t in ipairs({ { 1, 0 }, { -1, 0 }, { 0, 1 }, { 0, -1 }, { 0.75, 0.75 }, { -0.75, 0.75 }, { 0.75, -0.75 }, { -0.75, -0.75 } }) do
		TRY[#TRY + 1] = { t[1] * d, t[2] * d }
	end
end

-- (kept between passes and refilled, not made anew: a pass makes no garbage)
local grid, buckets, nUsed = {}, {}, 0  -- reuse the same buckets as the view moves
local boxes, nBoxes = {}, 0
local list, nList, pool = {}, 0, {}     -- the icons to lay out this pass ({ pin, rank, order, never }), pooled
local function Clear()
	for key, c in pairs(grid) do
		for j = #c, 1, -1 do c[j] = nil end
		grid[key] = nil
	end
	for i = 1, nList do pool[i][1], list[i] = nil, nil end
	nUsed, nBoxes, nList = 0, 0, 0
end
-- Clip only the grid search to the padded view. Moves still use the icon's full width.
-- Once the budget runs out, leave the remaining icons in place until the next pass.
local left, bottom, right, top, remaining
local function Cells(x0, y0, x1, y1)
	if remaining <= 0 or x1 < left or y1 < bottom or x0 > right or y0 > top then return end
	local l, b = math.floor(math.max(x0, left) / CELL), math.floor(math.max(y0, bottom) / CELL)
	local r, t = math.floor(math.min(x1, right) / CELL), math.floor(math.min(y1, top) / CELL)
	remaining = remaining - (r - l + 1) * (t - b + 1)
	if remaining >= 0 then return l, b, r, t end
end
-- (folk: a townsfolk icon's place; only the other icons' boxes count, the townsfolk's own don't hide it)
local function Free(x0, y0, x1, y1, folk)
	local gx0, gy0, gx1, gy1 = Cells(x0, y0, x1, y1)
	if not gx0 then return true end
	for gx = gx0, gx1 do
		for gy = gy0, gy1 do
			local c = grid[gx * 65536 + gy]
			if c then
				for _, i in ipairs(c) do
					remaining = remaining - 1
					if remaining < 0 then return true end
					local b = boxes[i]
					if not (folk and b[5]) and x0 < b[3] and x1 > b[1] and y0 < b[4] and y1 > b[2] then return false end
				end
			end
		end
	end
	return true
end
local function Take(x0, y0, x1, y1, folk)
	local gx0, gy0, gx1, gy1 = Cells(x0, y0, x1, y1)
	if not gx0 then return end
	nBoxes = nBoxes + 1
	local b = boxes[nBoxes]
	if not b then b = {} boxes[nBoxes] = b end
	b[1], b[2], b[3], b[4], b[5] = x0, y0, x1, y1, folk or false
	for gx = gx0, gx1 do
		for gy = gy0, gy1 do
			local key = gx * 65536 + gy
			local c = grid[key]
			if not c then
				nUsed = nUsed + 1
				c = buckets[nUsed] or {}
				buckets[nUsed], grid[key] = c, c
			end
			c[#c + 1] = nBoxes
		end
	end
end
local function Add(pin, rank, order, never)
	nList = nList + 1
	local e = pool[nList]
	if not e then e = {} pool[nList] = e end
	e[1], e[2], e[3], e[4] = pin, rank, order, never
	list[nList] = e
end
-- whether a pin is in view: its cell's own note (Stitch's culling keeps cell.here), else the frame's
local function InView(pin)
	local cell = pin.omCell
	if cell and cell.here ~= nil then return cell.here end   -- (Stitch shows a cell exactly when it is here)
	return pin:GetParent():IsVisible()
end
local function ByRank(a, b)
	if a[2] ~= b[2] then return a[2] > b[2] end
	return a[3] < b[3]
end
local function TakeForeign(pin)
	if remaining > 0 and pin:IsVisible() and (ns.Safe.Value(pin:GetAlpha()) or 0) > 0.05 then
		-- (a HereBeDragons pin's icon, where it has one: Questie on Forever has the pin's own GetCenter
		-- answer nil, to keep its pins from the gamepad cursor)
		local icon = pin.icon
		local x0, y0, x1, y1
		if type(icon) == "table" and icon.GetCenter and icon.GetWidth and icon.GetHeight and icon.GetEffectiveScale then
			x0, y0, x1, y1 = Box(icon)
		end
		if not x0 then x0, y0, x1, y1 = Box(pin) end
		if x0 then Take(x0, y0, x1, y1) end
	end
end

local function Pass()
	if not S.PinSets then return end
	-- (the map closed: left as it is, laid out again when it opens, WorldMapFrame's OnShow below)
	local _, pinRoot = S.Roots()
	if not (pinRoot and pinRoot:IsVisible()) then return end
	local mode = mod.db and mod.db.declutter or "hide"
	if mode == "off" then
		-- every icon back as it was, on its place
		for _, set in pairs(S.PinSets()) do
			for _, pin in ipairs(set.pins) do
				if pin.omClut then Fade(pin, false) end
				if pin.omDX then Shift(pin, 0, 0) end
			end
		end
		return
	end
	left, bottom, right, top = Box(pinRoot, MAX_SCREEN)
	if not left then return end
	remaining = MAX_WORK
	-- other addons' icons first, as they are
	if S.ForeignPins then S.ForeignPins(TakeForeign) end
	-- OpenMap's, each set's in view, by rank
	for key, set in pairs(S.PinSets()) do
		if not SKIP[key] and key:sub(1, 7) ~= "explore" then
			local shown = set.frame:IsVisible()
			-- (only the townsfolk give way: dungeons, boats, zeppelins, flight masters, quests and your
			-- own stay as they are, where they are, and are only in the townsfolk's way)
			local rank, never = RankOf(key), NEVER[key] or key:sub(1, 3) ~= "tf_"
			for i, pin in ipairs(set.pins) do
				-- (one hidden by an earlier pass is still a candidate: omClut)
				-- (in view first: a table lookup, where IsShown on each of thousands of townsfolk is a call)
				if shown and InView(pin) and (pin.omClut or pin:IsShown()) then
					Add(pin, rank, i, never)
				elseif pin.omDX or (never and pin.omClut) then
					-- (out of view: on its place; a townsfolk one put aside stays so till a pass has it in view)
					if never then Fade(pin, false) end
					Shift(pin, 0, 0)
				end
			end
		end
	end
	table.sort(list, ByRank)
	for n = 1, nList do
		local e = list[n]
		local pin = e[1]
		if pin.omDX and (e[4] or mode ~= "move") then Shift(pin, 0, 0) end
		local x0, y0, x1, y1 = Box(pin)
		if not x0 then
			Fade(pin, false)
		elseif e[4] then
			Fade(pin, false)
			Take(x0, y0, x1, y1)
		elseif mode ~= "move" then
			-- Townsfolk never hide each other. Only "move" needs their boxes in the grid.
			Fade(pin, not Free(x0, y0, x1, y1))
		else
			-- (its box on its own place: less the shift it has now)
			local ox, oy = pin.omDX or 0, pin.omDY or 0
			x0, y0, x1, y1 = x0 - ox, y0 - oy, x1 - ox, y1 - oy
			local w, h = x1 - x0, y1 - y0
			local placed
			for _, t in ipairs(TRY) do
				if remaining <= 0 then break end
				local dx, dy = t[1] * w, t[2] * h
				if Free(x0 + dx, y0 + dy, x1 + dx, y1 + dy) and remaining >= 0 then
					Shift(pin, dx, dy)
					Fade(pin, false)
					Take(x0 + dx, y0 + dy, x1 + dx, y1 + dy, true)
					placed = true
					break
				end
			end
			-- (no room clear of every icon: on its place over the other townsfolk, if only they're there)
			if not placed and Free(x0, y0, x1, y1, true) then
				Shift(pin, 0, 0)
				Fade(pin, false)
				Take(x0, y0, x1, y1, true)
			elseif not placed then
				Shift(pin, 0, 0)
				Fade(pin, true)
			end
		end
	end
end

-- a pass once things are still
local driver = CreateFrame("Frame")
driver:Hide()
local at = 0
local function Dirty()
	at = GetTime()
	driver:Show()
end
local function Run()
	driver:Hide()
	local ok, err = pcall(Pass)
	Clear()   -- (release the pins and cells even if a frame failed partway through)
	if not ok then geterrorhandler()(err) end
end
driver:SetScript("OnUpdate", function()
	if GetTime() - at >= REST then Run() end
end)
S.Declutter = Dirty

-- what moves or changes the icons: the zoom, the view, icons added or taken away, sets on or off
local function After(name, pinFn)
	local orig = S[name]
	if type(orig) ~= "function" then return end
	S[name] = function(...)
		local a, b, c, d = orig(...)
		if pinFn and a then pinFn(a) end
		Dirty()
		return a, b, c, d
	end
end
After("SetZoom")
After("Cull")
-- (a pooled one, faded or moved before: AddPin has put it back on its new place; a townsfolk one waits
-- for the pass, not shown till then: #690)
local folkSet = setmetatable({}, { __mode = "k" })   -- set -> whether it's a townsfolk kind's
local function IsFolk(set)
	local folk = folkSet[set]
	if folk == nil then
		folk = false
		for key, s in pairs(S.PinSets()) do
			if s == set then folk = key:sub(1, 3) == "tf_" and not NEVER[key] break end
		end
		folkSet[set] = folk
	end
	return folk
end
do
	local orig = S.AddPin
	if type(orig) == "function" then
		S.AddPin = function(set, ...)
			local pin, b, c, d = orig(set, ...)
			if pin then
				pin.omDX, pin.omDY, pin.omCell = nil, nil, pin:GetParent()
				Fade(pin, IsFolk(set) and (mod.db and mod.db.declutter or "hide") ~= "off")
			end
			Dirty()
			return pin, b, c, d
		end
	end
end
do  -- (a pin moved into another cell: its new cell; MovePin returns nothing, so the pin is its 2nd argument)
	local orig = S.MovePin
	if type(orig) == "function" then
		S.MovePin = function(set, pin, ...)
			local u, v = pin and pin.u, pin and pin.v
			orig(set, pin, ...)
			-- (your group's dots are put again every half second: a pass only when one moved)
			if pin and (pin.u ~= u or pin.v ~= v) then
				pin.omCell = pin:GetParent()
				Dirty()
			end
		end
	end
end
After("RemovePin")
After("ClearPinSet")
do
	local orig = S.SetPinSetOn
	if type(orig) == "function" then
		S.SetPinSetOn = function(...)
			local a, b, c, d = orig(...)
			Run()
			return a, b, c, d
		end
	end
end
After("SetIconScale")
if WorldMapFrame then WorldMapFrame:HookScript("OnShow", Dirty) end
