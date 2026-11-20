# Fixed recognition model

Local source: original Jev chat distribution, `_internal/rapidocr_onnxruntime/models/ch_PP-OCRv4_rec_infer.onnx`.
Copied without conversion. No identity samples are training data or embedded in the model.

- SHA-256: `48fc40f24f6d2a207a2b1091d3437eb3cc3eb6b676dc3ef9c37384005483683b`
- Size: 10,857,958 bytes.
- Detector: pinned rapidocr-onnxruntime 1.2.3 PP-OCRv3 detector.
- Recognizer: original chat bundle's PP-OCRv4 recognizer; dictionary read from ONNX metadata.
- Runtime never downloads a model; missing/hash-mismatched recognition model fails startup explicitly.
- CTC confidence uses the mean probability of emitted characters. The old package's extra-zero mean is not used.
- Recognition microbatch: 2; ONNX CPU threads: existing setting, default 2.

This model is not guaranteed to recognize every ethnic-group or personal-name character.
The matrix validates structure and marks unresolved results; it must not replace unknown characters by sample-specific strings.
