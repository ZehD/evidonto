"""evidonto: evidence-backed domain ontologies.

The package turns source documents into a reviewed OWL/RDFS ontology and SHACL rules, keeping
a link from every element back to the evidence that justifies it.

The public entry points are the command line (``evidonto --help``) and the
:class:`~evidonto.workspace.Workspace` class for programmatic use.
"""

from evidonto._version import __version__
from evidonto.workspace import Workspace

__all__ = ["Workspace", "__version__"]
