# Recovered ImgTool Delphi source

Open `ImgTool.dpr` in Delphi and target **Win32 VCL**. Required units are standard VCL units including `Vcl.Samples.Spin`, `Vcl.Imaging.jpeg`, `Vcl.Imaging.pngimage`, and `Vcl.Printers`.

## Evidence boundary

- `Main.dfm`, `About.dfm`, published field names/types, and published method names are `static_observed`.
- `ApplyGray`, `ApplyNegative`, operation ordinals, quarter rotation behavior, levels LUT structure, and bleach core arithmetic derive from static decompilation.
- `EstimateDeskewAngle` is an inferred replacement because the original closed helper was not fully recovered.
- Several UI interaction bodies are functional replicas, not asserted original source text.

## Static validation

From the repository root:

```powershell
python .	ools\static_check_recovered.py
```

The check validates RTTI field/type parity, RTTI method coverage, DFM event handlers, duplicate implementations, embedded DFM data, and known incomplete markers. A passing result is not a compiler result.

See `..\RECOVERY-REPORT.md` and `..\EVIDENCE-LEDGER.md` for the complete recovery status.
