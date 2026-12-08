import os
import sys

# `python -m` puts the working directory first on the module path, where a file of the
# site's folder would be imported in place of an installed module: a site's folder is
# not where code comes from, unless the site says so (para.site.Config.exec). This is
# for what is imported from here on. It cannot help a folder that holds a `para.py` or
# a `para/`: Python imported that, not this package, before this line ran. Run para.site
# by its command (`parasite`), or with `python -P -m para`, in a folder you do not trust.
_cwd = os.path.realpath(os.getcwd())
sys.path[:] = [p for p in sys.path if p and os.path.realpath(p) != _cwd]

from .site import cli

cli()
