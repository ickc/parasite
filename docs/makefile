# para.site's documentation, built with para.site (pandoc, and para with its search extra)

.PHONY: docs serve clean
docs: pages/reference.md
	parasite

# every key, from para.site's own defaults and the default theme's
pages/reference.md: ../src/para/defaults.toml ../src/para/themes/bootblog4/theme.toml
	python -c 'import sys; src, theme = (open(p).read() for p in sys.argv[1:3]); open(sys.argv[3], "w").write("---\ntitle: Every key\ndescription: para.site\x27s defaults.toml, which a site\x27s parasite.toml is merged over.\n---\n\n<!-- written by docs/makefile from src/para/defaults.toml and src/para/themes/bootblog4/theme.toml: do not edit -->\n\nA site\x27s `parasite.toml` is merged over the theme\x27s `theme.toml`, merged over this file (see [parasite.toml](../configuration/)).\n\n```toml\n" + src + "```\n\nThe default theme\x27s, bootblog4\x27s:\n\n```toml\n" + theme + "```\n")' $^ $@

serve: docs
	python -m http.server --directory output 8000

clean:
	rm -rf output .para
