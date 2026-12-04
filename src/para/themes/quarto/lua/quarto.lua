-- The part of Quarto's Lua API (its `quarto` table) that a site's own Lua filters use,
-- run before each of them (para.site's [theme] lua-api), with PARA set: the source's
-- path and the site's folder.
local function log(level)
  return function(...)
    local parts = {}
    for i = 1, select("#", ...) do
      parts[#parts + 1] = tostring(select(i, ...))
    end
    io.stderr:write("[" .. level .. "] " .. table.concat(parts, " ") .. "\n")
  end
end

quarto = {
  project = { directory = PARA.project_directory },
  doc = {
    input_file = PARA.input_file,
    -- the output's format: FORMAT in a pre-render filter (html, latex, revealjs), else
    -- (a read filter, which every output shares) html
    is_format = function(name)
      local format = (FORMAT == "latex" or FORMAT == "revealjs") and FORMAT or "html"
      if format == "latex" then
        return name == "latex" or name == "pdf"
      elseif format == "revealjs" then
        return name == "revealjs" or name == "html" or name == "html:js"
      end
      return name == "html" or name == "html:js"
    end,
  },
  log = { output = log("output"), warning = log("warning"), error = log("error"), info = log("info"), debug = function() end, trace = function() end },
}
