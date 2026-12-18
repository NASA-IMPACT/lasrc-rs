# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html)
with an additional version indicator for modifications of this fork.

## [Unreleased]

**Algorithm version:** 3.5.1.0

### Added <!-- New features -->

-

### Changed <!-- Changes in existing functionality -->

-

### Deprecated <!-- Soon-to-be removed features -->

-

### Removed <!-- Now removed features -->

-

### Fixed <!-- Any bug fixes -->

-

### Security <!-- In case of vulnerabilities -->

-

## [0.1.3]

Release Date: December 18, 2026

**Algorithm version:** 3.5.1.0 (unchanged)

### Changed

- Release builds use fat LTO and one codegen unit
- The `linux-64` Conda package targets x86-64-v3 (AVX2 and FMA). Conda refuses to install it on
  older CPUs. Pixi workspaces must declare `archspec = "x86_64_v3"` for `linux-64` (see `README.md`)

## [0.1.2]

Release Date: December 1, 2026

**Algorithm version:** 3.5.1.0 (unchanged)

Validation: Landsat 8 scene `LC08_L1TP_184033_20260103_20260107_02_T1` compared with C LaSRC
v3.5.1.0. `toa_band9`, `bt_band10` and `bt_band11` match on every pixel; every surface reflectance
pixel changed by this release matches C.

### Added

- Landsat output writes the brightness temperature bands, `bt_band10` and `bt_band11`, which were
  computed but not written
- `lasrc.BT_FILL_VALUE`, the brightness temperature fill value

### Changed

- Landsat cirrus band output is named `toa_band9`, matching C LaSRC; it holds TOA reflectance
  corrected for solar zenith

### Fixed

- Landsat brightness temperature matches C LaSRC v3.5.1.0: thermal scale factor `1/0.00341802`,
  Level-1 QA fill, clamping to 150-350 K, and C's float/double arithmetic
- Surface reflectance encoding matches C LaSRC's `convert_output`: saturated values encode to
  65454 and exact 0.0 is fill

## [0.1.1]

Release Date: November 24, 2026

**Algorithm version:** 3.5.1.0 (unchanged)

First release published to the stable Conda channel. The code is the same as `v0.1.0`, which was
not published.

## [v3.5.1.0]

Release Date: March, 2025

**Algorithm version:** 3.5.1.0

This release of the LaSRC code has been modified by the NASA-IMPACT team as part of
maintenance for the HLS project based off of the USGS's version `v3.5.1`.
We are indicating this change by appending a "maintainer version" to the version tag
(`[major].[minor].[patch].[maintainer]`). This is done to prevent potential confusion
with releases from the upstream.

### Fixed

- Support Sentinel-2C and -2D by updating hard coded platform values
- Include `PROC_ALL_BANDS` definition
- Mask a pixel if _any_ band has invalid data
  [#17](https://github.com/NASA-IMPACT/espa-surface-reflectance/pull/17)

[Unreleased]: https://github.com/NASA-IMPACT/lasrc-rs/commits/main
[0.1.3]: https://github.com/NASA-IMPACT/lasrc-rs/releases/tag/v0.1.3
[0.1.2]: https://github.com/NASA-IMPACT/lasrc-rs/releases/tag/v0.1.2
[0.1.1]: https://github.com/NASA-IMPACT/lasrc-rs/releases/tag/v0.1.1
[v3.5.1.0]: https://github.com/NASA-IMPACT/espa-surface-reflectance/tree/v3.5.1.0
