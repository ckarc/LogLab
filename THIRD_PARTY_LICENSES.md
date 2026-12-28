# Third-Party Licenses

Every third-party component that ships in LabLog is recorded here, with its
license (CONSTITUTION.md, Technology Constraints, Licensing). Only licenses
compatible with the AGPL-3.0 are permitted; CI enforces this with the
**License check** job.

## Shipped components

The Station Agent's crates, compiled into its single executable:

| Component        | Used for                                  | License                          |
| ---------------- | ----------------------------------------- | -------------------------------- |
| ureq, ureq-proto | Sending the radio's state to the Engine   | MIT OR Apache-2.0                |
| http, httparse   | ureq dependencies (HTTP types and parser) | MIT OR Apache-2.0                |
| base64, log, percent-encoding, utf8-zero | ureq dependencies | MIT OR Apache-2.0           |
| bytes            | http dependency                           | MIT                              |
| itoa             | http and serde_json dependency            | MIT OR Apache-2.0                |
| serde, serde_core, serde_json | Writing the Agent's reports as JSON | MIT OR Apache-2.0           |
| memchr           | serde_json dependency                     | Unlicense OR MIT                 |
| zmij             | serde_json dependency (number formatting) | MIT                              |
| ctrlc            | Stopping Hamlib when the Agent is stopped | MIT OR Apache-2.0                |
| toml             | Reading rig definition files              | MIT OR Apache-2.0                |
| toml_parser, toml_datetime, serde_spanned | toml dependencies | MIT OR Apache-2.0                |
| winnow           | toml dependency (parsing)                 | MIT                              |
| serialport       | A radio's COM port, for the CI-V driver   | MPL-2.0                          |
| socket2          | Hearing FlexRadio radios beside SmartSDR (shared UDP port) | MIT OR Apache-2.0 |
| unescaper        | serialport dependency                     | MIT OR GPL-3.0-only (used under MIT) |
| scopeguard       | serialport dependency (Linux and macOS)   | MIT OR Apache-2.0                |
| core-foundation, core-foundation-sys, io-kit-sys, mach2 | serialport dependencies (macOS) | MIT OR Apache-2.0; mach2 BSD-2-Clause OR MIT OR Apache-2.0 |
| cpal             | Sound devices, for a radio's audio (Windows build only) | Apache-2.0           |
| usbip-audio      | The Agent's own sound card, "LabLog Radio": a USB audio device served over USB/IP (research; github.com/network-audio/usbip-audio at a pinned commit) | MIT |
| dasp_sample      | cpal dependency (sample formats)          | MIT OR Apache-2.0                |
| windows, windows-core, windows-collections, windows-future, windows-numerics, windows-result, windows-strings, windows-threading | cpal dependencies (Windows audio system); windows also for the tray's Yes/No box | MIT OR Apache-2.0 |
| windows-implement, windows-interface | Build time only (windows dependencies) | MIT OR Apache-2.0  |
| native-windows-gui | The tray: icon by the clock, menu, notices (Windows build only) | MIT              |
| winapi, lazy_static, bitflags 1 | native-windows-gui dependencies (Windows build only) | MIT OR Apache-2.0 |
| winapi-i686-pc-windows-gnu, winapi-x86_64-pc-windows-gnu | winapi dependencies, for GNU Windows targets only (not in the shipped MSVC build) | MIT OR Apache-2.0 |
| winapi-build     | Build time only (native-windows-gui dependency) | MIT                            |
| nix, libc, bitflags, cfg-if | ctrlc dependencies (Linux and macOS) | MIT (nix); MIT OR Apache-2.0 |
| windows-sys, windows-link | ctrlc and usbip-audio dependencies (Windows) | MIT OR Apache-2.0      |
| dispatch2, block2, objc2, objc2-encode | ctrlc dependencies (macOS) | MIT                    |
| serde_derive, syn, proc-macro2, quote | Build time only (serde's derive) | MIT OR Apache-2.0  |
| cfg_aliases      | Build time only (nix dependency)          | MIT                              |
| unicode-ident    | Build time only (syn dependency)          | (MIT OR Apache-2.0) AND Unicode-3.0 |
| autocfg          | Build time only (num-traits dependency)   | MIT OR Apache-2.0                |

The Agent can also run Hamlib's `rigctld` (https://hamlib.github.io; the
library is LGPL-2.1-or-later, its programs GPL-2.0-or-later) to reach a
radio. Hamlib is installed separately and runs as its own program, which the
Agent talks to over Hamlib's documented network protocol; none of its code is
in LabLog, and LabLog does not ship it.

The Agent's own sound card needs the usbip-win2 driver
(https://github.com/vadimgrn/usbip-win2, BSD-2-Clause) on the Windows
computer: it plugs the card in. It is installed separately; LabLog's
research build does not ship it.

The Engine's runtime dependencies:

| Component         | Used for                           | License       |
| ----------------- | ---------------------------------- | ------------- |
| psycopg           | Engine PostgreSQL driver           | LGPL-3.0-only |
| typing_extensions | psycopg dependency (Python < 3.13) | PSF-2.0       |
| tzdata            | psycopg dependency (Windows only)  | Apache-2.0    |
| FastAPI           | Engine HTTP API                    | MIT           |
| Starlette         | FastAPI dependency (web framework) | BSD-3-Clause  |
| Pydantic, pydantic-core | API input validation (Principle XII) | MIT  |
| annotated-types   | Pydantic dependency                | MIT           |
| typing-inspection | Pydantic dependency                | MIT           |
| annotated-doc     | FastAPI dependency                 | MIT           |
| opentelemetry-api | FastAPI dependency (unused hooks)  | Apache-2.0    |
| AnyIO             | Starlette dependency               | MIT           |
| idna              | AnyIO dependency                   | BSD-3-Clause  |
| Uvicorn           | Engine HTTP server                 | BSD-3-Clause  |
| Click             | Uvicorn dependency                 | BSD-3-Clause  |
| h11               | Uvicorn dependency (HTTP/1.1)      | MIT           |
| cryptography      | Reading LoTW certificates, signing QSOs | Apache-2.0 OR BSD-3-Clause |
| cffi              | cryptography dependency            | MIT           |
| pycparser         | cffi dependency                    | BSD-3-Clause  |

psycopg is used unmodified as a separate library, as the LGPL-3.0 permits.
It loads the system's PostgreSQL client library, libpq (PostgreSQL License,
a permissive BSD-style license), which LabLog does not ship.

## Shipped data

| Component | Used for | License |
| --------- | -------- | ------- |
| Natural Earth 1:10m admin-1 states and provinces, admin-2 counties, lakes ([naturalearthdata.com](https://www.naturalearthdata.com), commit `ca96624` of github.com/nvkelso/natural-earth-vector) | The shapes of the section map (`engine/src/loglab_engine/web/maps/arrl-sections.json`) | Public domain |
| Natural Earth 1:50m admin-0 countries (same source and commit) | The countries of the world, beam heading and zone maps (`engine/src/loglab_engine/web/maps/world.json`, built by `engine/tools/build_world_map.py`) | Public domain |
| [HB9HIL/hamradio-zones-geojson](https://github.com/HB9HIL/hamradio-zones-geojson), commit `091b813` | The shapes of the CQ zone and ITU zone maps (`engine/src/loglab_engine/web/maps/cq-zones.json` and `itu-zones.json`, built by `engine/tools/build_zone_maps.py`; the license is kept in `engine/tools/hb9hil-zones/LICENSE`) | MIT |
| [@ham2k/lib-arrl-data](https://github.com/ham2k/ham-js-libs) 1.2.0 | The ARRL and RAC section list, and which county is in which section (`engine/tools/ham2k/`, with its license) | MIT |

| [TrustedQSL](https://sourceforge.net/p/trustedqsl/tqsl/) configuration 11.34 (`src/config.xml`) | Which LoTW mode each ADIF mode is sent as, band and DXCC entity names, US states and counties and Canadian provinces with their zones (`engine/src/loglab_engine/lotw/tqsl-tables.json`, built by `engine/tools/build_lotw_tables.py`; the license is kept in `engine/tools/trustedqsl/LICENSE.txt`) | TrustedQSL license (BSD-style) |
| [Amateur Radio Country Files](https://www.country-files.com) CTY-3641, 2026-12-24 (`cty_wt.dat`), by Jim Reisert, AD1C | The country and the CQ and ITU zones of each callsign prefix (`engine/src/loglab_engine/reference/countries.json`, built by `engine/tools/build_country_file.py`; the license is kept in `engine/tools/country-files/LICENSE`) | MIT |

TrustedQSL is Copyright (C) 2001-2015 American Radio Relay League, Inc.,
portions (C) 2003-2026 The TrustedQSL Developers, under a BSD-style license
whose notice and disclaimer travel with the data in
`engine/tools/trustedqsl/LICENSE.txt`. Its conditions are to keep the notice
and disclaimer, not to name a product after ARRL's marks ("Logbook of the
World", "LoTW"), and not to claim ARRL's endorsement. LabLog is not named
after them and claims no endorsement. How LabLog builds and signs LoTW
upload files was learned from TrustedQSL's published source (Principle XVI);
no TrustedQSL code is copied.

Natural Earth's terms place its data in the public domain, with no
conditions. The ham2k section table is MIT-licensed; its copyright and
permission notice ship with it in `engine/tools/ham2k/LICENSE.md` and are
repeated here: Copyright ©2023 Sebastian Delmont. Permission is hereby
granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the "Software"), to deal in the Software
without restriction, including without limitation the rights to use, copy,
modify, merge, publish, distribute, sublicense, and/or sell copies of the
Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions: The above copyright notice and this
permission notice (including the next paragraph) shall be included in all
copies or substantial portions of the Software. THE SOFTWARE IS PROVIDED "AS
IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT
LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN
ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

The CQ and ITU zone shapes are MIT-licensed under the same terms as above;
their notice ships in `engine/tools/hb9hil-zones/LICENSE` and in each map
file's `source`: Copyright (c) 2024 HB9HIL.

## Development and CI tooling (not shipped)

These tools build, check, and test LabLog but are not distributed with it.
They are listed for transparency and are held to the same license policy.

| Component      | Used for                    | License                    |
| -------------- | --------------------------- | -------------------------- |
| uv, uv_build   | Engine environment, build   | MIT OR Apache-2.0          |
| mypy           | Engine strict type check    | MIT                        |
| Ruff           | Engine lint and format      | MIT                        |
| pytest         | Engine tests                | MIT                        |
| Hypothesis     | Engine property-based tests | MPL-2.0                    |
| httpx2, httpcore2, truststore | Engine API tests (test client) | BSD-3-Clause, MIT |
| PostgreSQL 16  | CI test database (service container) | PostgreSQL License |
| Rust toolchain | Agent build, Clippy, rustfmt | MIT OR Apache-2.0         |
| cargo-deny     | Agent license check         | MIT OR Apache-2.0          |
| Shapely, NumPy | Rebuilding the section map (`engine/tools/build_section_map.py`, run by hand) | BSD-3-Clause |
