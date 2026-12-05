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

-- what quarto.doc.include_text("in-header", …) adds, in the document's header-includes
-- (a filter para.site runs after the site's own)
local included = {}
PARA_INCLUDES = {
  Meta = function(meta)
    if #included == 0 then
      return nil
    end
    local current = meta["header-includes"]
    local list = pandoc.List()
    if current ~= nil then
      list = pandoc.utils.type(current) == "List" and current or pandoc.List({ current })
    end
    for _, text in ipairs(included) do
      list:insert(pandoc.Blocks({ pandoc.RawBlock(FORMAT, text) }))
    end
    meta["header-includes"] = list
    return meta
  end,
}

quarto = {
  project = { directory = PARA.project_directory },
  doc = {
    input_file = PARA.input_file,
    -- the output's format: FORMAT in a pre-render or render filter (html, latex,
    -- revealjs, slidy, typst), else (a read filter, which every output shares) html
    is_format = function(name)
      if FORMAT == "latex" then
        return name == "latex" or name == "pdf"
      elseif FORMAT == "typst" then
        return name == "typst"
      elseif FORMAT == "revealjs" or FORMAT == "slidy" then
        return name == FORMAT or name == "html" or name == "html:js"
      end
      return name == "html" or name == "html:js"
    end,
    include_text = function(location, text)
      if location == "in-header" then
        table.insert(included, text)
      end
    end,
  },
  log = { output = log("output"), warning = log("warning"), error = log("error"), info = log("info"), debug = function() end, trace = function() end },
}
