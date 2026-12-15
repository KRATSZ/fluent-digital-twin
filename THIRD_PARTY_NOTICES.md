# Third-party notices

This repository contains independent code and documentation. It is not affiliated with,
sponsored by, or endorsed by Tecan. FluentControl, Tecan, and related names are trademarks
of their respective owners. Tecan software, DLLs, extracted meshes, workspace files, method
templates, audit logs and other vendor data are not distributed here; users extract or
create their own local copies as described in the README and docs.

## pyTecanFluent

- Repository: <https://github.com/leylabmpi/pyTecanFluent>
- License: MIT
- Reference files included under `tests/fixtures/vendor_refs/` (database, sample GWL,
  and selected source files). See `tests/fixtures/vendor_refs/LICENSE.txt` and
  `tests/fixtures/vendor_refs/NOTICE.md` for attribution and the pinned commit.
- The bridge uses these references for GWL dialect/semantics compatibility. The carrier
  method, FluentControl API/UI driving and evidence logic are this project's own work.

## three.js

- Repository: <https://github.com/mrdoob/three.js>
- License: MIT
- Bundled in `web/vendor/three.module.js` (and the related `OrbitControls.js`) with its
  copyright/license header preserved. The web viewer uses revision 160.

## Python dependencies

Runtime and development dependencies are listed in `requirements.txt` and
`requirements-dev.txt`. They are installed separately through pip and keep their own
licenses; none are vendored in this repository (for example MuJoCo is Apache-2.0).

## No vendor data

No original Tecan installation files are part of this repository. Users run the extraction
tools against their own licensed FluentControl installation. If you redistribute derived
data, you are responsible for the terms that apply to that installation and its data.
