# Offline region name snapshot

Source project: modood/Administrative-divisions-of-China, dist/pca-code.json.
Source revision: dc3a1d7acd85ca1b0979543e9259604142c52e8e (2023-09-13).
Source Git blob: 59c90cffe5dfc277af9a4ab4765a7cbfc8afab3f.
Original source bytes SHA256: 83b7536f853ad16beb4d37b92890a3fd7bb9d33d4f37e7c8885fb948749a9bc4.
Vendored JSON is reformatted one province per line; its byte hash differs.
License: WTFPL v2, see LICENSE-regions.txt.

Pinned source URL:
`https://github.com/modood/Administrative-divisions-of-China/blob/dc3a1d7acd85ca1b0979543e9259604142c52e8e/dist/pca-code.json`

This is the project's 2023 statistical division snapshot, not a current authoritative
administrative registry. Used only to recognize explicit names in OCR text. No codes
or missing parent names are inferred into the public response. Synthetic grouping
nodes are excluded; entries are classified by code length, not JSON nesting depth.
31 mainland province-level entries; unsupported/new/historical spellings may remain
unresolved. Township and village extraction is primarily conservative text rules,
not full national township/village lookup. Runtime uses local files, no network.
