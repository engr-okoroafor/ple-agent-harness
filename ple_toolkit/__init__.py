"""Engineering toolkit the harness uploads into each task container.

Pure Python (3.8+), standard library only; numpy is used where present but is
never required. The agent imports it from scripts it runs in the container:

    import sys; sys.path.insert(0, "/tmp")
    from ple_toolkit import units, electrical, structural, thermo, controls, econ
    from ple_toolkit.units import Q
    Q(480, "V").to("kV")

and runs its command-line helpers:

    python3 -m ple_toolkit.docs <file>       # text of a pdf/docx/xlsx/dxf/ifc/eml/csv
    python3 -m ple_toolkit.inventory <dir>   # project folder survey
    python3 -m ple_toolkit.validate <file>   # deliverable format checks
"""

__version__ = "1.0.0"
