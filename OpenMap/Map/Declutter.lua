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

-- Lines and areas have no say in which icons move.
local SKIP = { route = true, routes = true, questiepaths = true, sketch = true, sketchLive = true,
	friendzones = true, exploreCount = true }
local function Skip(key)
	return SKIP[key] or key:sub(1, 7) == "explore"
end
-- the townsfolk, by kind (Townsfolk.lua's keys); a kind not here: 43
local FOLK = { innkeeper = 57, classTrainer = 56, ammo = 55, repair = 54, banker = 53,
	auctioneer = 52, mailbox = 51, stable = 50, petTrainer = 49, profTrainer = 44, vendor = 42,
	spirit = 41, rare = 40 }

local function RankOf(key)
	local kind = key:sub(4)
	return FOLK[kind] or (kind:sub(1, 5) == "prof_" and 45) or 43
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
local Value = ns.Safe.Value
local function Box(f, limit)
	local x, y = f:GetCenter()
	x, y = Value(x), Value(y)
	if type(x) ~= "number" or type(y) ~= "number" then return end
	local w, h, s = Value(f:GetWidth()), Value(f:GetHeight()), Value(f:GetEffectiveScale())
	if type(w) ~= "number" or type(h) ~= "number" or type(s) ~= "number" or s <= 0 then return end
	x, y = x * s, y * s
	w, h = w * s + PAD, h * s + PAD
	limit = limit or MAX_ICON
	-- Positive bounds also exclude NaN and overflow from scaling.
	if not (math.abs(x) <= MAX_SCREEN and math.abs(y) <= MAX_SCREEN
		and w > PAD and w <= limit and h > PAD and h <= limit) then return end
	local hw, hh = w / 2, h / 2
	return x - hw, y - hh, x + hw, y + hh, s
end

-- Remember the offset in the pin's own units, as SetPoint does. Its scale can change between passes.
local function Shift(pin, dx, dy)
	if (pin.omDX or 0) == dx and (pin.omDY or 0) == dy then return end
	if not pin.anchor then return end
	pin:ClearAllPoints()
	pin:SetPoint("CENTER", pin.anchor, "TOPLEFT", dx, dy)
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
local list, nList, pool = {}, 0, {}     -- { pin, rank, order, scale, x0, y0, x1, y1 }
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
local function InBounds(x0, y0, x1, y1)
	return x1 > left and y1 > bottom and x0 < right and y0 < top
end
-- A pin may straddle an edge at its own place. Don't move its centre past the edge.
local function Inside(x, y)
	return x >= left + PAD / 2 and x <= right - PAD / 2 and y >= bottom + PAD / 2 and y <= top - PAD / 2
end
local function Cells(x0, y0, x1, y1)
	if remaining <= 0 or not InBounds(x0, y0, x1, y1) then return end
	local l, b = math.floor(math.max(x0, left) / CELL), math.floor(math.max(y0, bottom) / CELL)
	local r, t = math.floor(math.min(x1, right) / CELL), math.floor(math.min(y1, top) / CELL)
	remaining = remaining - (r - l + 1) * (t - b + 1)
	if remaining >= 0 then return l, b, r, t end
end
-- (folk: a townsfolk icon's place; only the other icons' boxes count, the townsfolk's own don't hide it)
local function Free(x0, y0, x1, y1, folk)
	local gx0, gy0, gx1, gy1 = Cells(x0, y0, x1, y1)
	-- A trial position beyond the clipped edge would take the icon out of sight.
	if not gx0 then return remaining <= 0 end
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
local function Add(pin, rank, order)
	local x0, y0, x1, y1, scale = Box(pin)
	if not x0 then Fade(pin, false) return end
	if pin.omDX then
		local dx, dy = pin.omDX * scale, pin.omDY * scale
		x0, y0, x1, y1 = x0 - dx, y0 - dy, x1 - dx, y1 - dy
	end
	-- Stitch keeps cells well beyond the view. Leave hidden pins there hidden until they come back.
	if not InBounds(x0, y0, x1, y1) then Shift(pin, 0, 0) return end
	nList = nList + 1
	local e = pool[nList]
	if not e then e = {} pool[nList] = e end
	e[1], e[2], e[3], e[4] = pin, rank, order, scale
	e[5], e[6], e[7], e[8] = x0, y0, x1, y1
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
-- An addon's own geometry methods can fail while it recycles a pin.
local function ForeignBox(f)
	local ok, x0, y0, x1, y1 = pcall(Box, f)
	if ok then return x0, y0, x1, y1 end
end
local function TakeForeign(pin)
	if remaining <= 0 or not pin:IsVisible() then return end
	local alpha = Value(pin:GetAlpha())
	if type(alpha) == "number" and alpha > 0.05 then
		-- (a HereBeDragons pin's icon, where it has one: Questie on Forever has the pin's own GetCenter
		-- answer nil, to keep its pins from the gamepad cursor)
		local icon = pin.icon
		local x0, y0, x1, y1
		if type(icon) == "table" and icon.GetCenter and icon.GetWidth and icon.GetHeight and icon.GetEffectiveScale then
			x0, y0, x1, y1 = ForeignBox(icon)
		end
		if not x0 then x0, y0, x1, y1 = ForeignBox(pin) end
		if x0 then Take(x0, y0, x1, y1) end
	end
end

local wasOn = false
local function Pass()
	if not S.PinSets then return end
	-- (the map closed: left as it is, laid out again when it opens, WorldMapFrame's OnShow below)
	local _, pinRoot = S.Roots()
	if not (pinRoot and pinRoot:IsVisible()) then return end
	local mode = mod.db and mod.db.declutter or "hide"
	if mode == "off" then
		-- Restore once when switched off. Later pans have nothing to undo.
		if not wasOn then return end
		for key, set in pairs(S.PinSets()) do
			if key:sub(1, 3) == "tf_" then
				for _, pin in ipairs(set.pins) do
					if pin.omClut then Fade(pin, false) end
					if pin.omDX then Shift(pin, 0, 0) end
				end
			end
		end
		wasOn = false
		return
	end
	wasOn = true
	left, bottom, right, top = Box(pinRoot, MAX_SCREEN)
	if not left then return false end
	-- Only townsfolk give way. Don't even enumerate other addons' pins if none need placing.
	local sets = S.PinSets()
	for key, set in pairs(sets) do
		if key:sub(1, 3) == "tf_" then
			local shown, rank = set.frame:IsVisible(), RankOf(key)
			for i, pin in ipairs(set.pins) do
				if shown and InView(pin) and (pin.omClut or pin:IsShown()) then
					Add(pin, rank, i)
				elseif pin.omDX then
					Shift(pin, 0, 0)
				end
			end
		end
	end
	if nList == 0 then return end
	remaining = MAX_WORK
	if S.ForeignPins then S.ForeignPins(TakeForeign) end
	-- Fixed icons all block townsfolk, regardless of the order in which they're added.
	for key, set in pairs(sets) do
		if key:sub(1, 3) ~= "tf_" and not Skip(key) and set.frame:IsVisible() then
			for _, pin in ipairs(set.pins) do
				if remaining <= 0 then break end
				if InView(pin) and pin:IsShown() then
					local x0, y0, x1, y1 = Box(pin)
					if x0 then Take(x0, y0, x1, y1) end
				end
			end
		end
	end
	if mode == "move" then table.sort(list, ByRank) end
	for n = 1, nList do
		local e = list[n]
		local pin, scale, x0, y0, x1, y1 = e[1], e[4], e[5], e[6], e[7], e[8]
		if mode ~= "move" then
			-- Townsfolk never hide each other. Only "move" needs their boxes in the grid.
			if pin.omDX then Shift(pin, 0, 0) end
			Fade(pin, not Free(x0, y0, x1, y1))
		else
			local w, h = x1 - x0, y1 - y0
			local placed
			for _, t in ipairs(TRY) do
				if remaining <= 0 then break end
				local dx, dy = t[1] * w, t[2] * h
				if Free(x0 + dx, y0 + dy, x1 + dx, y1 + dy) and remaining >= 0
					and (t == TRY[1] or Inside(x0 + w / 2 + dx, y0 + h / 2 + dy)) then
					local sx, sy = dx / scale, dy / scale
					if not ns.Safe.Finite(sx, sy) then break end
					Shift(pin, sx, sy)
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
local at, running = 0, false
local function Dirty()
	-- A newly added or discovered pin may already be hidden while waiting for this pass.
	wasOn = wasOn or not mod.db or mod.db.declutter ~= "off"
	at = GetTime()
	driver:Show()
end
local function Run(immediate)
	if running then Dirty() return end  -- (a pin's OnShow or OnHide can itself change a set)
	running, at = true, nil
	driver:Hide()
	local ok, result = pcall(Pass)
	Clear()   -- (release the pins and cells even if a frame failed partway through)
	running = false
	if not ok then geterrorhandler()(result)
	elseif immediate and result == false then Dirty() end   -- the map may open before it has a size
end
driver:SetScript("OnUpdate", function()
	if at and GetTime() - at >= REST then Run() end
end)
S.Declutter = Dirty

-- what moves or changes the icons: the zoom, the view, icons added or taken away, sets on or off
local function After(name, changed)
	local orig = S[name]
	if type(orig) ~= "function" then return end
	S[name] = function(...)
		local dirty = not changed or changed(...)
		local a, b, c, d = orig(...)
		if dirty then Dirty() end
		return a, b, c, d
	end
end
After("SetZoom")
After("Cull")
After("RefreshFound")
-- (a pooled one, faded or moved before: AddPin has put it back on its new place; a townsfolk one waits
-- for the pass, not shown till then: #690)
local keys = setmetatable({}, { __mode = "k" })
local function Key(set)
	if keys[set] then return keys[set] end
	for key, s in pairs(S.PinSets()) do
		if s == set then keys[set] = key return key end
	end
	return ""
end
do
	local orig = S.AddPin
	if type(orig) == "function" then
		S.AddPin = function(set, ...)
			local pin, b, c, d = orig(set, ...)
			if pin then
				local key = Key(set)
				pin.omClut = nil   -- Stitch shows even a recycled pin
				pin.omDX, pin.omDY, pin.omCell = nil, nil, pin:GetParent()
				Fade(pin, key:sub(1, 3) == "tf_" and (mod.db and mod.db.declutter or "hide") ~= "off")
				if not Skip(key) then Dirty() end
			end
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
-- RefreshGroup clears an empty set twice a second while solo.
After("ClearPinSet", function(set) return #set.pins > 0 and not Skip(Key(set)) end)
do
	local orig = S.SetPinSetOn
	if type(orig) == "function" then
		S.SetPinSetOn = function(set, ...)
			local on, shown = set.on, set.shownNow
			local a, b, c, d = orig(set, ...)
			-- Keep actual toggles immediate (#620). A refresh also repeats the same choice for every kind.
			if (at or on ~= set.on or shown ~= set.shownNow) and not Skip(Key(set)) then Run(true) end
			return a, b, c, d
		end
	end
end
After("SetIconScale")
if WorldMapFrame then WorldMapFrame:HookScript("OnShow", Dirty) end
