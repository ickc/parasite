import os
import sys

# `python -m` puts the working directory first on the module path, where a file of the
# site's folder would be imported in place of an installed module: a site's folder is
# not where code comes from, unless the site says so (para.site.Config.exec)
_cwd = os.path.realpath(os.getcwd())
sys.path[:] = [p for p in sys.path if p and os.path.realpath(p) != _cwd]

from .site import cli

cli()
