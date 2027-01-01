# Third-party notices

`jjjardev-stack` core is MIT licensed and uses only the Python standard library.
Optional extras are not installed by default and carry their own licenses:

- `dense` extra: `fastembed` (MIT) and its transitive `onnxruntime` dependencies
  (MIT). Verify transitive license terms before enabling in a distribution.
- `documents` extra: `pypdf` (BSD-3-Clause) and `python-docx` (MIT) with their
  transitive dependencies (including `lxml`, BSD-3-Clause).
- `dev` extra: `pytest` (MIT) and `ruff` (MIT).

The optional EPUB code path remains import-gated. Users who install an EPUB
parser independently are responsible for that package's license; it is not a
declared extra of this project. No AGPL dependency is declared or required by
the shipped extras.
